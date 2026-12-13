"""Run real scenarios through the normal application API and retain all evidence."""

import argparse
import json
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8080"


def request(path, value=None):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(value).encode() if value is not None else None,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.load(r)


def execute(config):
    response = request("/api/run", config)
    rid = response["run_id"]
    print("Started " + rid, flush=True)
    while True:
        state = request("/api/live")
        if state["status"] != "running":
            if state["status"] != "completed":
                raise RuntimeError(state["error"])
            break
        time.sleep(1)
    summary = json.loads((ROOT / "results" / rid / "summary.json").read_text(encoding="utf-8"))
    print(
        json.dumps(
            {
                k: summary.get(k)
                for k in (
                    "run_id",
                    "completed",
                    "unfinished",
                    "colliding_vehicle_events",
                    "teleports",
                    "acceleration_violations",
                    "turn_counts",
                    "incident_summary",
                )
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
    return summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--vehicles", type=int, default=500)
    parser.add_argument("--mode", default="cloud")
    parser.add_argument("--incident", default="random", choices=("off", "rare", "random"))
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--demand-seconds", type=int, default=300)
    parser.add_argument("--max-seconds", type=int, default=1800)
    args = parser.parse_args()
    execute(
        {
            "mode": args.mode,
            "vehicles": args.vehicles,
            "seed": args.seed,
            "demand_seconds": args.demand_seconds,
            "max_seconds": args.max_seconds,
            "pace": 0,
            "outage": False,
            "incident_mode": args.incident,
        }
    )


if __name__ == "__main__":
    main()
