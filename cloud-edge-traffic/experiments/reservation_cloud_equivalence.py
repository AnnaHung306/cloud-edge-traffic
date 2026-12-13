"""Replay every successful archived city request against the optimized planner."""

import hashlib
import json
import statistics
import time
import zipfile
from pathlib import Path

import services.cloud.city as city_module
from experiments.peak_storage import atomic_json
from simulation.runner import IMPLEMENTATION_HASH, SOURCE_HASHES

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/reservation-improvement"
OLD = "63bd6ee5689ef28a5f33e8a07d1cb07748cb7c9981ad7beebe3aacf9a3665e76"


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def main():
    study = json.loads((OUT / "study.json").read_text(encoding="utf-8"))
    with zipfile.ZipFile(ROOT / "results/source" / (OLD + ".zip")) as archive:
        hashes = json.loads(archive.read("source-manifest.json"))
        changed = [
            name.replace("\\", "/")
            for name, digest in hashes.items()
            if SOURCE_HASHES[name] != digest
        ]
        assert changed == ["services/cloud/city.py"], changed
        namespace = {}
        # Differential benchmark executes our pinned local archived implementation.
        exec(compile(archive.read("services/cloud/city.py"), "archived_city.py", "exec"), namespace)  # noqa: S102
    records = []
    for row in study["cases"]:
        if row.get("status") != "complete" or row["summary"]["implementation_hash"] != OLD:
            continue
        assert row["summary"]["implementation_hash"] == OLD
        assert row["summary"]["cloud_failures"] == 0
        planner = city_module.CityPlanner()
        digest = hashlib.sha256()
        counts = {"plan": 0, "report": 0}
        for line in (ROOT / "results" / row["run_id"] / "coordination.ndjson").open(
            encoding="utf-8"
        ):
            event = json.loads(line)
            if event.get("event") != "cloud_exchange":
                continue
            endpoint = event["endpoint"]
            actual = (planner.initialise if endpoint == "plan" else planner.update)(
                event["request"]
            )
            payload = canonical(actual)
            assert payload == canonical(event["response"]), (
                row["case_id"],
                endpoint,
                event["request"].get("simulation_time"),
                "Planner output changed; completed traffic runs cannot be reused",
            )
            digest.update(payload)
            counts[endpoint] += 1
        assert counts["plan"] == 1 and counts["report"] > 0
        records.append(
            {
                "case_id": row["case_id"],
                "run_id": row["run_id"],
                "requests_verified": counts,
                "response_sequence_sha256": digest.hexdigest(),
            }
        )
        print("Exact full-trace city responses " + row["case_id"] + " " + str(counts), flush=True)
    assert len(records) == 17
    path = ROOT / "results/20261208-095550-local-224300/coordination.ndjson"
    with path.open(encoding="utf-8") as stream:
        initial = json.loads(next(stream))["request"]
    with path.open("rb") as stream:
        stream.seek(max(0, path.stat().st_size - 6_000_000))
        for line in reversed(stream.read().splitlines()):
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("event") == "cloud_exchange" and event.get("endpoint") == "report":
                telemetry = event["request"]
                break
    timings = {}
    outputs = []
    real_search = city_module.shortest
    for name, cls, owner in (
        ("before", namespace["CityPlanner"], namespace),
        ("after", city_module.CityPlanner, vars(city_module)),
    ):
        duration, calls = [], []
        for _ in range(5):
            planner = cls()
            planner.initialise(initial)
            counter = [0]

            def counted(*args, _counter=counter, **kwargs):
                _counter[0] += 1
                return real_search(*args, **kwargs)

            owner["shortest"] = counted
            try:
                start = time.perf_counter()
                output = planner.update(telemetry)
                duration.append(time.perf_counter() - start)
            finally:
                owner["shortest"] = real_search
            calls.append(counter[0])
            outputs.append(canonical(output))
        timings[name] = {
            "seconds": duration,
            "median_seconds": statistics.median(duration),
            "shortest_path_calls": calls,
        }
    assert all(output == outputs[0] for output in outputs)
    result = {
        "status": "passed",
        "before_source": OLD,
        "after_source": IMPLEMENTATION_HASH,
        "changed_files": changed,
        "vehicle_control_and_safety_files_identical": True,
        "full_trace_runs": records,
        "full_trace_run_count": len(records),
        "deadline_seconds_unchanged": 1,
        "benchmark": {
            "vehicles": len(telemetry["vehicles"]),
            "simulation_time": telemetry["simulation_time"],
            "output_equal": True,
            "timings": timings,
        },
        "scope": "Canonical complete response payload equality for all successful archived requests, in original order. Only unused shortest-path calls were removed; CPU/runtime across old/new sources is diagnostic rather than a controlled hardware comparison.",
    }
    atomic_json(OUT / "cloud-equivalence.json", result)
    print(json.dumps(result["benchmark"]), flush=True)


if __name__ == "__main__":
    main()
