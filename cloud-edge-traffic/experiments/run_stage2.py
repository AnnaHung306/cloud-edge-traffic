"""Drive the normal research API; save a reproducible local acceptance matrix."""

import argparse
import json
import time
import urllib.request
from pathlib import Path


def request(base, path, value=None):
    req = urllib.request.Request(
        base + path,
        data=json.dumps(value).encode() if value is not None else None,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=20) as response:
        return json.load(response)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--vehicles", type=int, default=1000)
    parser.add_argument("--large", type=int, default=3000)
    parser.add_argument("--seeds", type=int, nargs="+", default=[42])
    args = parser.parse_args()
    cases = []
    for seed in args.seeds:
        cases.extend(
            {
                "mode": mode,
                "vehicles": args.vehicles,
                "seed": seed,
                "demand_seconds": 600,
                "max_seconds": 1800,
                "outage": False,
            }
            for mode in ("fixed", "local", "cloud")
        )
    cases.extend(
        [
            {
                "mode": "cloud",
                "vehicles": args.large,
                "seed": 42,
                "demand_seconds": 600,
                "max_seconds": 2400,
                "outage": False,
            },
            {
                "mode": "cloud",
                "vehicles": args.vehicles,
                "seed": 42,
                "demand_seconds": 600,
                "max_seconds": 1800,
                "outage": True,
            },
        ]
    )
    results = []
    for case in cases:
        # Keep policy comparisons paired; probabilistic breakdowns use a separate experiment.
        case["incident_mode"] = "off"
        started = request(args.url, "/api/run", case)
        print("START " + json.dumps(started), flush=True)
        last = -1
        while True:
            state = request(args.url, "/api/live")
            if state["status"] == "failed":
                raise RuntimeError(state["error"])
            frame = state.get("frame") or {}
            bucket = int(frame.get("time", 0)) // 100
            if bucket != last:
                print(
                    json.dumps(
                        {
                            "run": started["run_id"],
                            "time": frame.get("time"),
                            "active": frame.get("active"),
                            "arrived": frame.get("arrived"),
                        }
                    ),
                    flush=True,
                )
                last = bucket
            if state["status"] == "completed":
                break
            time.sleep(1)
        all_runs = request(args.url, "/api/runs")["items"]
        summary = next(r for r in all_runs if r["run_id"] == started["run_id"])
        assert (
            summary["completed"] + summary["unfinished"] + summary["not_inserted"]
            == case["vehicles"]
        )
        assert summary["colliding_vehicle_events"] == 0 and summary["teleports"] == 0
        assert len(summary["peak_rss_mb"]) >= 5
        if case["outage"]:
            assert summary["decision_sources"].get("edge-safe-degraded", 0) > 0
            assert summary["decision_sources"].get("city-cloud-pressure", 0) > 0
        print("DONE " + json.dumps(summary), flush=True)
        results.append(summary)
        target = Path(__file__).resolve().parents[1] / "results" / "stage2-matrix.json"
        target.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
