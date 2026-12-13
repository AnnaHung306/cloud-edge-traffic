"""Twelve native city runs, grouped by three real intersection sizes (36 cells)."""

import argparse
import json
import time
from pathlib import Path

from experiments.archive_source import archive
from experiments.peak_storage import atomic_json
from experiments.research_native import request

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/advance-matrix"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def cases():
    # Keep the protocol independent of earlier research result folders.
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
        "lane_recovery": "legal_detour",
        "safety_profile": "merge_safe",
        "receiving_policy": "physical",
        "coverage_mix": True,
    }
    groups = (
        (
            "offpeak",
            {"seed": 71, "vehicles": 48, "demand_seconds": 900, "demand_profile": "offpeak"},
        ),
        (
            "commute",
            {"seed": 71, "vehicles": 480, "demand_seconds": 900, "demand_profile": "commute_day"},
        ),
        (
            "random",
            {
                "seed": 74,
                "vehicles": 720,
                "demand_seconds": 900,
                "demand_profile": "commute_day",
                "incident_mode": "random",
                "incident_seed": 91573,
                "breakdown_rate": 0.0001,
            },
        ),
        (
            "surge",
            {"seed": 74, "vehicles": 1440, "demand_seconds": 600, "demand_profile": "spillback"},
        ),
    )
    return [
        {
            "case_id": f"{group}-{mode}",
            "scenario": group,
            "config": {
                **base,
                **options,
                "mode": mode,
                "reservation_policy": "advance" if mode == "reservation" else "legacy",
            },
        }
        for group, options in groups
        for mode in ("reservation", "local", "fixed")
    ]


def validate(row, source):
    folder = ROOT / "results" / row["run_id"]
    summary = read(folder / "summary.json")
    if summary["implementation_hash"] != source:
        from experiments.advance_source_amendment import verify_retained_case

        verify_retained_case(row, summary, source)
    for key in (
        "colliding_vehicle_events",
        "body_overlap_events",
        "teleports",
        "acceleration_violations",
        "unauthorized_entries",
        "cloud_failures",
        "region_failures",
        "control_failures",
    ):
        assert summary.get(key, 0) == 0, (row["case_id"], key, summary.get(key))
    for key in ("all_road_body_overlaps", "braking_limit_violations"):
        assert summary["physical_metrics"][key] == 0, (row["case_id"], key)
    assert summary["signal_lights"] == (0 if row["config"]["mode"] == "reservation" else 24)
    assert (
        sum(summary[k] for k in ("completed", "unfinished", "not_inserted")) == summary["vehicles"]
    )
    assert all(summary["junction_size_metrics"][str(p)]["observed_passes"] > 0 for p in (1, 2, 3))
    assert "could not finish continuous lane change" not in (folder / "sumo.log").read_text(
        encoding="utf-8"
    )
    row.update(status="complete", summary=summary)


def execute(row, source=None):
    if not row.get("run_id"):
        assert request("/api/live")["status"] != "running"
        accepted = request("/api/run", row["config"])
        row.update(run_id=accepted["run_id"], effective_config=accepted["config"], status="running")
        print("START", row["case_id"], row["run_id"], flush=True)
    folder = ROOT / "results" / row["run_id"]
    archived = False
    missed_polls = 0
    next_progress = 300
    while not (folder / "summary.json").exists():
        try:
            state = request("/api/live")
            missed_polls = 0
        except (TimeoutError, ConnectionError) as exc:
            missed_polls += 1
            # Read-only observation can reconnect to the accepted native run.
            # Never retry POST /api/run or suppress native control failures.
            record = {
                "run_id": row["run_id"],
                "path": "/api/live",
                "time_unix": time.time(),
                "error": repr(exc),
                "consecutive": missed_polls,
            }
            with (OUT / "observer-retries.ndjson").open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(record) + "\n")
            print("OBSERVER reconnect", row["run_id"], missed_polls, repr(exc), flush=True)
            if missed_polls >= 3:
                raise
            time.sleep(2)
            continue
        assert state["run_id"] == row["run_id"], "Active run changed"
        frame = state.get("frame") or {}
        if frame.get("time", 0) >= next_progress:
            print(
                "PROGRESS",
                row["case_id"],
                {k: frame.get(k) for k in ("time", "arrived", "active", "pending")},
                flush=True,
            )
            next_progress = (int(frame["time"] // 300) + 1) * 300
        if state["status"] == "failed":
            raise RuntimeError(state["error"])
        if not archived and (folder / "config.json").exists():
            try:
                config = read(folder / "config.json")
            except json.JSONDecodeError:
                time.sleep(0.2)
                continue
            if source:
                assert config["implementation_hash"] == source
            archive(row["run_id"])
            archived = True
        time.sleep(2)
    summary = read(folder / "summary.json")
    validate(row, source or summary["implementation_hash"])
    print(
        "DONE",
        row["case_id"],
        summary["completed"],
        summary["unfinished"],
        summary["not_inserted"],
        "stop",
        summary["flow_metrics"]["completed_mean_physical_stop_seconds"],
        flush=True,
    )
    return summary["implementation_hash"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pilot", choices=("commute", "offpeak", "random", "surge"))
    parser.add_argument("--policy", default="advance", choices=("advance", "convoy"))
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True)
    if args.pilot:
        row = next(r for r in cases() if r["case_id"] == args.pilot + "-reservation")
        row["config"]["reservation_policy"] = args.policy
        row["case_id"] += "-pilot-" + args.policy
        try:
            execute(row)
        finally:
            atomic_json(OUT / (row["case_id"] + ".json"), row)
        return
    path = OUT / "study.json"
    data = (
        read(path)
        if path.exists()
        else {"protocol": "advance-matrix-v1", "status": "running", "cases": cases()}
    )
    assert data["protocol"] == "advance-matrix-v1"
    if data.get("error"):
        data.setdefault("previous_interruptions", []).append(
            {"error": data.pop("error"), "resumed_at_unix": time.time()}
        )
    data["status"] = "running"
    atomic_json(path, data)
    for row in data["cases"]:
        if row.get("status") == "complete":
            continue
        # Record accepted ID before the wait, so interruption never creates a replacement run.
        if not row.get("run_id"):
            assert request("/api/live")["status"] != "running"
            accepted = request("/api/run", row["config"])
            row.update(
                run_id=accepted["run_id"], effective_config=accepted["config"], status="running"
            )
            atomic_json(path, data)
        try:
            source = execute(row, data.get("source_hash"))
            data.setdefault("source_hash", source)
            group = [
                r
                for r in data["cases"]
                if r["scenario"] == row["scenario"] and r.get("status") == "complete"
            ]
            for other in group:
                for file in ("od-requests.json", "demand.rou.xml"):
                    assert (ROOT / "results" / row["run_id"] / file).read_bytes() == (
                        ROOT / "results" / other["run_id"] / file
                    ).read_bytes()
            atomic_json(path, data)
        except Exception as exc:
            data.update(status="interrupted", error=repr(exc))
            atomic_json(path, data)
            raise
    data["status"] = "complete"
    atomic_json(path, data)
    print("All twelve paired native runs complete", flush=True)


if __name__ == "__main__":
    main()
