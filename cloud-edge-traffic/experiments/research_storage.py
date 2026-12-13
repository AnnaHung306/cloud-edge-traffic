"""Replay identical real telemetry; isolate transaction overhead from planner work."""

import json
import statistics
import tempfile
import time
from pathlib import Path

from services.cloud.app import CloudState

ROOT = Path(__file__).resolve().parents[1]


def main():
    source = ROOT / "results/20261206-235317-reservation-365600/coordination.ndjson"
    exchanges = [
        json.loads(line)
        for line in source.read_text(encoding="utf-8").splitlines()
        if '"event":"cloud_exchange"' in line
    ]
    initial = next(x["request"] for x in exchanges if x["endpoint"] == "plan")
    reports = sorted(
        (
            x["request"]
            for x in exchanges
            if x["endpoint"] == "report" and len(x["request"]["junctions"]) == 24
        ),
        key=lambda x: len(x["vehicles"]),
        reverse=True,
    )[:5]
    scratch = ROOT / "work/storage-check"
    scratch.mkdir(exist_ok=True)
    result = {"source_run": initial["run_id"], "repeats": 3, "reports_per_repeat": 5, "methods": {}}
    for mode in ("legacy_transactions", "batched_transaction"):
        times = []
        for _ in range(3):
            # Same filesystem as the live host DB, fresh independent DB each repeat.
            with tempfile.TemporaryDirectory(dir=scratch) as folder:
                state = CloudState(str(Path(folder) / "cloud.db"), "test")
                state.city.initialise(initial)
                for body in reports:
                    started = time.perf_counter()
                    if mode == "batched_transaction":
                        state.city_report(body)
                    else:
                        plan = state.city.update(body)
                        for report in body["junctions"].values():
                            state.traffic_report({**report, "control": "reservation"})
                            state.heartbeat(
                                {
                                    "intersection_id": report["intersection_id"],
                                    "status": "city24-telemetry",
                                }
                            )
                        state.record_event(
                            {"event_type": "city_global_plan", "version": plan["version"]}
                        )
                    times.append((time.perf_counter() - started) * 1000)
        result["methods"][mode] = {
            "samples_ms": times,
            "mean_ms": statistics.mean(times),
            "max_ms": max(times),
        }
        print(mode, result["methods"][mode]["mean_ms"], flush=True)
    scratch.rmdir()
    (ROOT / "results/research/storage.json").write_text(
        json.dumps(result, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
