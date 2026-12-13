"""Real control cases through the application's normal API."""

import argparse
import json
from pathlib import Path

from run_realism import execute

ROOT = Path(__file__).resolve().parents[1]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("case", choices=["probes", "load", "outage"])
    a = p.parse_args()
    base = {
        "mode": "reservation",
        "seed": 42,
        "demand_seconds": 60,
        "max_seconds": 1200,
        "pace": 0,
        "outage": False,
        "incident_mode": "off",
        "flow_case": "mixed",
    }
    if a.case == "probes":
        cases = [{**base, "vehicles": 6, "flow_case": f} for f in ("parallel_right", "crossing")]
    elif a.case == "load":
        cases = [{**base, "vehicles": 1000, "seed": 43, "demand_seconds": 600, "max_seconds": 2400}]
    else:
        cases = [
            {
                **base,
                "vehicles": 80,
                "seed": 44,
                "demand_seconds": 120,
                "max_seconds": 1800,
                "outage": True,
            }
        ]
    results = []
    for config in cases:
        summary = execute(config)
        assert (
            summary["signal_lights"] == 0
            and summary["unauthorized_entries"] == 0
            and summary["body_overlap_events"] == 0
        )
        assert (
            summary["completed"] + summary["unfinished"] + summary["not_inserted"]
            == config["vehicles"]
        )
        assert (
            summary["colliding_vehicle_events"] == 0
            and summary["teleports"] == 0
            and summary["acceleration_violations"] == 0
        )
        results.append(summary)
    (ROOT / "results" / f"autonomous-{a.case}.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
