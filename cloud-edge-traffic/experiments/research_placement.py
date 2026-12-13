"""Add the same-version, zero-delay container placement control after the native suite."""

import hashlib
import json
import time

from research_native import OUT, ROOT, request


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def main():
    path = OUT / "native.json"
    data = read(path)
    assert data["status"] == "complete"
    if any(r["group"] == "q2-worker-configured" for r in data["runs"]):
        raise SystemExit("Placement control already exists")
    reference = next(
        r
        for r in data["runs"]
        if r["group"] == "q1"
        and r["config"]["seed"] == 57
        and r["config"]["coordination"] == "global"
    )
    config = {
        **reference["config"],
        "planner_location": "container",
        "cloud_delay_model": "configured",
        "cloud_delay_seconds": 0,
    }
    accepted = request("/api/run", config)
    rid = accepted["run_id"]
    row = {"group": "q2-worker-configured", "run_id": rid, "config": accepted["config"]}
    data["runs"].append(row)
    data["status"] = "running"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Started zero-delay placement control " + rid, flush=True)
    deadline = time.monotonic() + 1200
    while True:
        state = request("/api/live")
        if state["status"] == "failed":
            raise RuntimeError(state["error"])
        if state["status"] == "completed":
            break
        assert time.monotonic() < deadline
        time.sleep(1)
    folder = ROOT / "results" / rid
    summary = read(folder / "summary.json")
    assert (
        summary["completed"] == 160 and summary["physical_metrics"]["all_road_body_overlaps"] == 0
    )
    assert summary["implementation_hash"] == reference["summary"]["implementation_hash"]
    demand_hash = hashlib.sha256((folder / "od-requests.json").read_bytes()).hexdigest()
    assert demand_hash == reference["demand_sha256"]
    other = ROOT / "results" / reference["run_id"]
    initial_equal = (
        read(folder / "initial-plan.json")["assignments"]
        == read(other / "initial-plan.json")["assignments"]
    )
    arrivals = lambda p: {
        r["vehicle_id"]: r["actual_arrival"] for r in read(p / "journeys.json")["trips"]
    }
    arrivals_equal = arrivals(folder) == arrivals(other)
    row.update(
        summary=summary,
        demand_sha256=demand_hash,
        placement_checks={
            "same_initial_assignments": initial_equal,
            "same_actual_arrivals": arrivals_equal,
        },
    )
    data["status"] = "complete"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "run_id": rid,
                "mean_wait": summary["mean_wait_seconds"],
                "loop_wall": summary["wall_seconds"],
                "initial_equal": initial_equal,
                "arrivals_equal": arrivals_equal,
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
