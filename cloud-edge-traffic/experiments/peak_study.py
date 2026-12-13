"""Resumable paired study through the normal SUMO product API, without remote deploy."""

import argparse
import hashlib
import json
import time
import urllib.error
import xml.etree.ElementTree as ET
from pathlib import Path

from experiments.peak_sources import verify_source
from experiments.peak_storage import atomic_json
from experiments.research_native import request

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/peak"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def cases():
    base = {
        "network": "city24",
        "coordination": "global",
        "origin": "W1",
        "destination": "E2",
        "traffic_pattern": "mixed",
        "planner_location": "host",
        "control_location": "edge",
        "cloud_delay_seconds": 0,
        "cloud_delay_model": "configured",
        "scheduling": "demand_aware",
        "pace": 0,
        "incident_mode": "off",
        "incident_seed": 777,
        "max_incidents": 3,
        "outage": False,
        "max_seconds": 3600,
    }
    result = []

    def add(group, **config):
        result.append(
            {
                "case_id": f"{len(result) + 1:02}-{group}",
                "group": group,
                "config": {**base, **config},
            }
        )

    for seed in (71, 72, 73):
        modes = ("fixed", "local", "reservation")
        offset = seed - 71
        for mode in modes[offset:] + modes[:offset]:
            add(
                "commute",
                mode=mode,
                seed=seed,
                vehicles=480,
                demand_seconds=900,
                demand_profile="commute_day",
            )
    for seed in (71, 72, 73):
        for scheduling in ("demand_aware", "always") if seed % 2 else ("always", "demand_aware"):
            add(
                "eco",
                mode="reservation",
                seed=seed,
                vehicles=48,
                demand_seconds=900,
                demand_profile="offpeak",
                scheduling=scheduling,
            )
    for mode in ("fixed", "local"):
        add(
            "offpeak-signals",
            mode=mode,
            seed=71,
            vehicles=48,
            demand_seconds=900,
            demand_profile="offpeak",
        )
    for n in (240, 720, 1440):
        add(
            "capacity",
            mode="reservation",
            seed=74,
            vehicles=n,
            demand_seconds=600,
            demand_profile="spillback",
        )
    for mode in ("fixed", "local"):
        add(
            "capacity-signals",
            mode=mode,
            seed=74,
            vehicles=1440,
            demand_seconds=600,
            demand_profile="spillback",
        )
    for mode in ("fixed", "local", "reservation"):
        add(
            "placement",
            mode=mode,
            seed=71,
            vehicles=480,
            demand_seconds=900,
            demand_profile="commute_day",
            control_location="cloud",
        )
    add(
        "container",
        mode="reservation",
        seed=71,
        vehicles=480,
        demand_seconds=900,
        demand_profile="commute_day",
        control_location="cloud",
        planner_location="container",
    )
    for scheduling in ("demand_aware", "always"):
        add(
            "cloud-eco",
            mode="reservation",
            seed=71,
            vehicles=48,
            demand_seconds=900,
            demand_profile="offpeak",
            scheduling=scheduling,
            control_location="cloud",
        )
    for coordination in ("local", "regional"):
        add(
            "spillback-coordination",
            mode="reservation",
            seed=74,
            vehicles=1440,
            demand_seconds=600,
            demand_profile="spillback",
            coordination=coordination,
        )
    add(
        "random-incident",
        mode="reservation",
        seed=74,
        vehicles=720,
        demand_seconds=900,
        demand_profile="commute_day",
        incident_mode="random",
        incident_seed=91573,
        breakdown_rate=0.0001,
    )
    return result


def geometry(folder):
    root = ET.parse(folder / "network.net.xml").getroot()
    return hashlib.sha256(
        json.dumps(
            {
                "lanes": [dict(l.attrib) for e in root.findall("edge") for l in e.findall("lane")],
                "links": [
                    {k: c.get(k) for k in ("from", "to", "fromLane", "toLane", "via")}
                    for c in root.findall("connection")
                ],
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()


def save(data):
    atomic_json(OUT / "study.json", data)


def check_dispatch_counts(summary):
    assert summary["control_location"] in ("edge", "cloud")
    assert summary["control_requests"] > 0 and summary["control_failures"] == 0
    if summary["control_location"] == "edge":
        assert summary["region_requests"] >= summary["control_requests"]
        assert summary["region_failures"] == 0
    else:
        assert summary["cloud_requests"] >= summary["control_requests"]
        # Counter omits a category when that endpoint family was never called.
        assert summary.get("region_requests", 0) == 0
        assert summary.get("region_failures", 0) == 0


def validate(row):
    folder = ROOT / "results" / row["run_id"]
    s = read(folder / "summary.json")
    for key in (
        "colliding_vehicle_events",
        "teleports",
        "acceleration_violations",
        "unauthorized_entries",
    ):
        assert s[key] == 0, (row["run_id"], key, s[key])
    assert s["physical_metrics"]["all_road_body_overlaps"] == 0
    assert s["physical_metrics"]["braking_limit_violations"] == 0
    check_dispatch_counts(s)
    assert s["completed"] + s["unfinished"] + s["not_inserted"] == s["vehicles"]
    assert s["signal_lights"] == (0 if s["mode"] == "reservation" else 24)
    assert "could not finish continuous lane change" not in (folder / "sumo.log").read_text(
        encoding="utf-8"
    ), "A continuous lane change was truncated"
    row.update(
        status="complete",
        summary=s,
        demand_sha256=hashlib.sha256((folder / "od-requests.json").read_bytes()).hexdigest(),
        geometry_sha256=geometry(folder),
        calculation_fingerprint=verify_source(row),
    )
    row.pop("error", None)


def checked_validate(row, data):
    try:
        validate(row)
        completed = [r for r in data["cases"] if r.get("status") == "complete"]
        assert len({r["geometry_sha256"] for r in completed}) == 1, (
            "Geometry changed between controllers"
        )
        assert len({r["calculation_fingerprint"] for r in completed}) == 1, (
            "Calculation code changed within paired study"
        )
        assert len({r["summary"]["implementation_hash"] for r in completed}) == 1, (
            "Formal v5 study source changed"
        )
        for other in completed:
            keys = ("seed", "vehicles", "demand_seconds", "demand_profile")
            if all(other["config"][k] == row["config"][k] for k in keys):
                assert other["demand_sha256"] == row["demand_sha256"], "Paired OD/departures differ"
    except Exception as error:
        row.update(status="failed_validation", error=repr(error))
        data["status"] = "interrupted"
        save(data)
        raise
    save(data)


def main():
    global OUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", default="results/peak", help="Dedicated study folder under results"
    )
    args = parser.parse_args()
    OUT = (ROOT / args.output).resolve()
    results = (ROOT / "results").resolve()
    if not OUT.is_relative_to(results) or OUT == results:
        parser.error("--output must be a dedicated subfolder of this project's results directory")
    OUT.mkdir(parents=True, exist_ok=True)
    protocol = cases()
    target = OUT / "study.json"
    data = (
        read(target)
        if target.exists()
        else {"status": "running", "protocol": "peak31-v5", "cases": protocol}
    )
    assert data["protocol"] == "peak31-v5"
    assert [r["config"] for r in data["cases"]] == [r["config"] for r in protocol]
    data["status"] = "running"
    save(data)
    priority = [
        "29-spillback-coordination",
        "30-spillback-coordination",
        "22-capacity-signals",
        "21-capacity-signals",
        "31-random-incident",
    ]
    order = priority + [r["case_id"] for r in data["cases"] if r["case_id"] not in priority]
    data["execution_order"] = order
    for index, case_id in enumerate(order):
        row = next(r for r in data["cases"] if r["case_id"] == case_id)
        if row.get("status") == "complete":
            checked_validate(row, data)
            continue
        if row.get("run_id") and (ROOT / "results" / row["run_id"] / "summary.json").exists():
            checked_validate(row, data)
            continue
        state = request("/api/live")
        if state["status"] == "running":
            assert row.get("run_id") == state["run_id"], "Another run is active; do not interfere"
        else:
            if row.get("run_id"):
                raise RuntimeError(
                    "Recorded run stopped without a summary; inspect its diagnostic before restarting"
                )
            accepted = request("/api/run", row["config"])
            row.update(
                run_id=accepted["run_id"], status="running", effective_config=accepted["config"]
            )
            save(data)
        print(f"[{index + 1}/{len(protocol)}] {row['case_id']} {row['run_id']}", flush=True)
        deadline = time.monotonic() + 3600
        while True:
            try:
                state = request("/api/live")
            except (urllib.error.URLError, TimeoutError, OSError):
                assert time.monotonic() < deadline, (
                    "API observation deadline exceeded; inspect the recorded run"
                )
                time.sleep(2)
                continue
            assert state["run_id"] == row["run_id"], "Active run changed"
            if state["status"] == "failed":
                row["error"] = state["error"]
                data["status"] = "interrupted"
                save(data)
                raise RuntimeError(state["error"])
            if state["status"] == "completed":
                break
            assert time.monotonic() < deadline, (
                "Run deadline exceeded; inspect the same run, do not restart blindly"
            )
            time.sleep(1)
        checked_validate(row, data)
        s = row["summary"]
        f = s["flow_metrics"]
        print(
            f"DONE {s['completed']}/{s['vehicles']} stop={f['completed_mean_physical_stop_seconds']} spillback={f['spillback_seconds']} CPU={f['all_control_services_cpu_seconds']} wall={s['wall_seconds']}",
            flush=True,
        )
    data["status"] = "complete"
    save(data)
    print("All 31 paired peak/offpeak/capacity/placement cases saved", flush=True)


if __name__ == "__main__":
    main()
