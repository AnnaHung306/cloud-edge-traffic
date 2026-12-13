"""Registered low-load supplements after the unchanged31-case main study."""

import json
import time
import urllib.error
from pathlib import Path

from experiments.peak_audit import audit_one
from experiments.peak_storage import atomic_json
from experiments.research_native import request

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "results/peak/capacity-boundary.json"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def main():
    study = read(ROOT / "results/peak/study.json")
    assert study["status"] == "complete"
    primary = [r for r in study["cases"] if r["group"] == "capacity"]
    reference = min(primary, key=lambda r: r["config"]["vehicles"])
    registration = read(ROOT / "results/peak/development/capacity-boundary-plan.json")
    if TARGET.exists():
        data = read(TARGET)
        assert data["main_reference"] == reference["run_id"], (
            "Preserve the previous supplement before starting a new main study"
        )
    else:
        needed = reference["summary"]["completed"] < reference["config"]["vehicles"]
        data = {
            "protocol": "capacity-boundary-v1",
            "status": "running" if needed else "not_needed",
            "registration": registration,
            "main_reference": reference["run_id"],
            "cases": [],
        }
        if needed:
            for n in registration["first_supplement_loads"]:
                data["cases"].append(
                    {
                        "case_id": f"B{len(data['cases']) + 1:02}-capacity-boundary",
                        "group": "capacity-boundary",
                        "config": {**reference["config"], "vehicles": n},
                    }
                )
        atomic_json(TARGET, data)
    if data["status"] in ("complete", "not_needed"):
        return
    index = 0
    row = None
    try:
        while index < len(data["cases"]):
            row = data["cases"][index]
            if row.get("status") != "complete":
                folder = ROOT / "results" / row.get("run_id", "not_started")
                if not (folder / "summary.json").exists():
                    live = request("/api/live")
                    if live["status"] == "running":
                        assert row.get("run_id") == live["run_id"], "Another run is active"
                    else:
                        assert not row.get("run_id"), "Inspect the preserved stopped supplement"
                        accepted = request("/api/run", row["config"])
                        row.update(run_id=accepted["run_id"], status="running")
                        atomic_json(TARGET, data)
                    print(f"Boundary {row['config']['vehicles']} {row['run_id']}", flush=True)
                    deadline = time.monotonic() + 3600
                    while True:
                        try:
                            live = request("/api/live")
                        except (urllib.error.URLError, TimeoutError, OSError):
                            assert time.monotonic() < deadline, (
                                "Inspect the same accepted supplement"
                            )
                            time.sleep(2)
                            continue
                        assert live["run_id"] == row["run_id"]
                        if live["status"] == "failed":
                            raise RuntimeError(live["error"])
                        if live["status"] == "completed":
                            break
                        assert time.monotonic() < deadline, (
                            "Observe the same supplement before resuming"
                        )
                        time.sleep(1)
                row["audit"] = audit_one(row)
                assert (
                    row["summary"]["implementation_hash"]
                    == reference["summary"]["implementation_hash"]
                )
                assert row["geometry_sha256"] == reference["geometry_sha256"]
                atomic_json(TARGET, data)
                print(
                    f"Boundary done {row['summary']['completed']}/{row['config']['vehicles']}",
                    flush=True,
                )
            index += 1
            if (
                index == 2
                and len(data["cases"]) == 2
                and not any(
                    r["summary"]["completed"] == r["config"]["vehicles"] for r in data["cases"]
                )
            ):
                for n in registration["if_neither_completes_add"]:
                    data["cases"].append(
                        {
                            "case_id": f"B{len(data['cases']) + 1:02}-capacity-boundary",
                            "group": "capacity-boundary",
                            "config": {**reference["config"], "vehicles": n},
                        }
                    )
                atomic_json(TARGET, data)
        tested = primary + data["cases"]
        done = [
            r["config"]["vehicles"]
            for r in tested
            if r["summary"]["completed"] == r["config"]["vehicles"]
        ]
        incomplete = [
            r["config"]["vehicles"]
            for r in tested
            if r["summary"]["completed"] < r["config"]["vehicles"]
        ]
        data.update(
            status="complete",
            highest_tested_fully_completed=max(done) if done else None,
            lowest_tested_with_residual=min(incomplete) if incomplete else None,
            source_hash=reference["summary"]["implementation_hash"],
            interpretation="Observed demand steps under one seed and fixed horizon; not a universal city capacity",
        )
        atomic_json(TARGET, data)
    except Exception as error:
        if row is not None:
            row.update(status="failed_validation", error=repr(error))
        data.update(status="interrupted", error=repr(error))
        atomic_json(TARGET, data)
        raise


if __name__ == "__main__":
    main()
