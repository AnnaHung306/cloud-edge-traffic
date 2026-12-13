"""Paired policy and causal-delay experiments through the normal product API."""

import hashlib
import json
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/research"
BASE = "http://127.0.0.1:8080"


def request(path, value=None):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(value).encode() if value is not None else None,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15) as response:
        return json.load(response)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    base = {
        "network": "city24",
        "mode": "reservation",
        "origin": "W1",
        "destination": "E2",
        "traffic_pattern": "mixed",
        "vehicles": 160,
        "demand_seconds": 180,
        "max_seconds": 5400,
        "pace": 0,
        "incident_mode": "off",
        "incident_seed": 777,
        "outage": False,
        "planner_location": "host",
        "cloud_delay_seconds": 0,
        "cloud_delay_model": "configured",
    }
    configs = []
    modes = ["local", "regional", "global"]
    for index, seed in enumerate((57, 58, 59)):
        for mode in modes[index:] + modes[:index]:
            configs.append(("q1", {**base, "seed": seed, "coordination": mode}))
    for delay in (2, 20):
        configs.append(
            (
                "q2-delay",
                {**base, "seed": 57, "coordination": "global", "cloud_delay_seconds": delay},
            )
        )
    configs.append(
        (
            "q2-worker-measured",
            {
                **base,
                "seed": 57,
                "coordination": "global",
                "planner_location": "container",
                "cloud_delay_model": "measured",
            },
        )
    )
    results = {
        "status": "running",
        "protocol": "paired-3-seeds-160-trips-v1",
        "runs": [],
        "errors": [],
    }
    demands = {}
    for index, (group, config) in enumerate(configs):
        assert request("/api/live")["status"] != "running"
        accepted = request("/api/run", config)
        rid = accepted["run_id"]
        row = {"group": group, "run_id": rid, "config": accepted["config"]}
        results["runs"].append(row)
        path = OUT / "native.json"
        path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        print(
            f"[{index + 1}/{len(configs)}] {group} seed={config['seed']} {config['coordination']} delay={config['cloud_delay_seconds']} {rid}",
            flush=True,
        )
        deadline = time.monotonic() + 1200
        while True:
            state = request("/api/live")
            if state["status"] == "failed":
                results["errors"].append({"run_id": rid, "error": state["error"]})
                path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
                raise RuntimeError(state["error"])
            if state["status"] == "completed":
                break
            assert time.monotonic() < deadline, "native experiment timed out"
            time.sleep(1)
        folder = ROOT / "results" / rid
        summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
        for key in (
            "colliding_vehicle_events",
            "body_overlap_events",
            "teleports",
            "acceleration_violations",
            "unauthorized_entries",
        ):
            assert summary[key] == 0, (rid, key, summary[key])
        assert summary["physical_metrics"]["all_road_body_overlaps"] == 0
        assert summary["physical_metrics"]["braking_limit_violations"] == 0
        assert summary["completed"] + summary["unfinished"] + summary["not_inserted"] == 160
        demand_hash = hashlib.sha256((folder / "od-requests.json").read_bytes()).hexdigest()
        if config["seed"] in demands:
            assert demand_hash == demands[config["seed"]], "Paired demand differs"
        demands[config["seed"]] = demand_hash
        row.update(summary=summary, demand_sha256=demand_hash)
        path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        print(
            f"Finished {rid}: {summary['completed']}/160, wait={summary['mean_wait_seconds']}, spread95={summary['arrival_metrics']['arrival_spread_p95_seconds']}, expired={summary.get('expired_cloud_plans', 0)}",
            flush=True,
        )
    results["status"] = "complete"
    (OUT / "native.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("All 12 native experiments saved", flush=True)


if __name__ == "__main__":
    main()
