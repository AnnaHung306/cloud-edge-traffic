"""Exercise normal run API before the paired demand study; keep diagnostic evidence."""

import json
import time
from pathlib import Path

from experiments.research_native import request

ROOT = Path(__file__).resolve().parents[1]


def main():
    results = []
    for mode, location in (
        ("fixed", "edge"),
        ("local", "edge"),
        ("reservation", "edge"),
        ("reservation", "cloud"),
    ):
        config = {
            "network": "city24",
            "mode": mode,
            "coordination": "local",
            "vehicles": 36,
            "seed": 71,
            "demand_seconds": 180,
            "max_seconds": 1500,
            "demand_profile": "commute_day",
            "scheduling": "demand_aware",
            "control_location": location,
            "incident_mode": "off",
            "incident_seed": 777,
            "pace": 0,
        }
        accepted = request("/api/run", config)
        print(mode + " " + accepted["run_id"], flush=True)
        while True:
            state = request("/api/live")
            if state["status"] == "failed":
                raise RuntimeError(state["error"])
            if state["status"] == "completed":
                break
            time.sleep(0.5)
        summary = json.loads(
            (ROOT / "results" / accepted["run_id"] / "summary.json").read_text(encoding="utf-8")
        )
        assert summary["completed"] == 36
        assert (
            summary["colliding_vehicle_events"]
            == summary["acceleration_violations"]
            == summary["unauthorized_entries"]
            == 0
        )
        assert summary["physical_metrics"]["all_road_body_overlaps"] == 0
        results.append(summary)
        print(
            f"OK {mode}: physical_stop={summary['flow_metrics']['completed_mean_physical_stop_seconds']}",
            flush=True,
        )
    folder = ROOT / "results/peak"
    folder.mkdir(exist_ok=True)
    (folder / "smoke-current.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
