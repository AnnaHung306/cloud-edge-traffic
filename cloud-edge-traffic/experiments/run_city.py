"""Controlled city experiments through the same normal application API."""

import argparse
import json
from pathlib import Path

from run_realism import execute

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=["paired", "cohort", "load", "outage", "legacy"])
    case = parser.parse_args().case
    base = {
        "network": "city24",
        "coordination": "global",
        "origin": "W1",
        "destination": "E2",
        "traffic_pattern": "mixed",
        "mode": "reservation",
        "vehicles": 80,
        "seed": 57,
        "demand_seconds": 180,
        "max_seconds": 2400,
        "pace": 0,
        "outage": False,
        "incident_mode": "off",
    }
    if case == "paired":
        configs = [{**base, "coordination": mode} for mode in ("global", "local", "regional")]
    elif case == "cohort":
        configs = [
            {**base, "vehicles": 12, "traffic_pattern": "cohort", "seed": 58, "coordination": mode}
            for mode in ("local", "global")
        ]
    elif case == "load":
        configs = [
            {**base, "vehicles": 1000, "seed": 60, "demand_seconds": 900, "max_seconds": 5400}
        ]
    elif case == "outage":
        configs = [{**base, "vehicles": 64, "seed": 61, "outage": True}]
    else:
        configs = [
            {
                **base,
                "network": "four",
                "vehicles": 6,
                "seed": 62,
                "flow_case": "parallel_right",
                "demand_seconds": 60,
            }
        ]
    summaries = []
    for config in configs:
        summary = execute(config)
        for name in (
            "colliding_vehicle_events",
            "body_overlap_events",
            "teleports",
            "acceleration_violations",
            "unauthorized_entries",
        ):
            assert summary[name] == 0, (name, summary[name])
        assert (
            summary["completed"] + summary["unfinished"] + summary["not_inserted"]
            == config["vehicles"]
        )
        if case != "load":
            assert summary["completed"] == config["vehicles"], (
                "Functional case did not fully finish"
            )
        if config["network"] == "city24":
            assert summary["junctions"] == 24
            assert summary["physical_metrics"]["all_road_body_overlaps"] == 0
            assert summary["physical_metrics"]["braking_limit_violations"] == 0
            assert summary["api_requests"] == summary["cloud_requests"] + summary["region_requests"]
            if config["outage"]:
                assert summary["cloud_state_restores"] == 1
        summaries.append(summary)
    (ROOT / "results" / f"city-{case}.json").write_text(
        json.dumps(summaries, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
