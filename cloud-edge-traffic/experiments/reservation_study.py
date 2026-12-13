"""Paired reservation bottleneck study through the normal native product API."""

import hashlib
import json
import time
import urllib.error
from datetime import UTC, datetime
from pathlib import Path

from experiments.archive_source import archive
from experiments.peak_storage import atomic_json
from experiments.peak_study import geometry
from experiments.research_native import request

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/reservation-improvement"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def live_state():
    """Retry only an idempotent observer read; never repeat a run-creation POST."""
    try:
        return request("/api/live")
    except urllib.error.HTTPError:
        raise
    except (OSError, TimeoutError) as exc:
        OUT.mkdir(exist_ok=True)
        with (OUT / "polling-interruptions.ndjson").open("a", encoding="utf-8") as record:
            record.write(
                json.dumps(
                    {
                        "utc": datetime.now(UTC).isoformat(),
                        "operation": "GET /api/live",
                        "error": repr(exc),
                        "action": "Keep the recorded native run and retry the observer read",
                    }
                )
                + "\n"
            )
        print("Observer read interrupted; retaining native run and retrying", flush=True)
        return None


def cases():
    old = read(ROOT / "results/peak/study.json")["cases"]
    result = []

    def add(name, source, **options):
        result.append(
            {
                "case_id": name,
                "config": {
                    **source["config"],
                    "lane_recovery": "legal_detour",
                    "safety_profile": "merge_safe",
                    **options,
                },
            }
        )

    for seed in (71, 72, 73):
        source = next(
            r
            for r in old
            if r["group"] == "commute"
            and r["config"]["seed"] == seed
            and r["config"]["mode"] == "reservation"
        )
        add(
            f"commute-{seed}-improved",
            source,
            reservation_policy="convoy",
            receiving_policy="physical",
        )
        for mode in ("fixed", "local") if seed % 2 else ("local", "fixed"):
            add(
                f"commute-{seed}-{mode}",
                source,
                mode=mode,
                reservation_policy="legacy",
                receiving_policy="quota",
            )
    seed71 = next(r for r in old if r["case_id"] == "03-commute")
    add(
        "ablation-legacy",
        seed71,
        reservation_policy="legacy",
        receiving_policy="quota",
        lane_recovery="off",
        safety_profile="v5",
    )
    add(
        "ablation-cruise",
        seed71,
        reservation_policy="cruise",
        receiving_policy="quota",
        lane_recovery="off",
    )
    add("ablation-following-quota", seed71, reservation_policy="convoy", receiving_policy="quota")
    heavy = next(r for r in old if r["case_id"] == "20-capacity")
    for mode in ("reservation", "fixed", "local"):
        add(
            f"heavy-{mode}",
            heavy,
            mode=mode,
            reservation_policy="convoy" if mode == "reservation" else "legacy",
            receiving_policy="physical",
        )
    add(
        "heavy-no-coordination",
        heavy,
        coordination="local",
        reservation_policy="convoy",
        receiving_policy="physical",
    )
    incident = next(r for r in old if r["group"] == "random-incident")
    add("random-incidents", incident, reservation_policy="convoy", receiving_policy="physical")
    eco = next(r for r in old if r["case_id"] == "10-eco")
    add("offpeak", eco, reservation_policy="convoy", receiving_policy="physical")
    priority = {
        "random-incidents": 0,
        "commute-72-improved": 1,
        "commute-71-improved": 2,
        "commute-73-improved": 3,
        "commute-71-fixed": 4,
        "commute-73-fixed": 5,
        "heavy-reservation": 6,
        "heavy-no-coordination": 20,
        "heavy-fixed": 21,
        "heavy-local": 22,
    }
    result.sort(key=lambda row: priority.get(row["case_id"], 10))
    return result


def validate(row, data):
    folder = ROOT / "results" / row["run_id"]
    summary = read(folder / "summary.json")
    if not row["config"].get("outage"):
        for name in ("control_failures", "region_failures", "cloud_failures"):
            assert summary.get(name, 0) == 0, (
                row["case_id"],
                "unexpected transport interruption",
                name,
                summary.get(name),
            )
    for name in (
        "colliding_vehicle_events",
        "body_overlap_events",
        "teleports",
        "acceleration_violations",
        "unauthorized_entries",
    ):
        assert summary[name] == 0, (row["case_id"], name, summary[name])
    for name in ("all_road_body_overlaps", "braking_limit_violations"):
        assert summary["physical_metrics"][name] == 0, (row["case_id"], name)
    assert "could not finish continuous lane change" not in (folder / "sumo.log").read_text(
        encoding="utf-8"
    )
    assert (
        sum(summary[k] for k in ("completed", "unfinished", "not_inserted")) == summary["vehicles"]
    )
    assert summary["signal_lights"] == (0 if summary["mode"] == "reservation" else 24)
    flow = [json.loads(line) for line in (folder / "flow-series.ndjson").open(encoding="utf-8")]
    pending_seconds = sum(r["due_not_inserted"] * 0.5 for r in flow)
    original = read(ROOT / "results/peak/study.json")["cases"]
    keys = ("seed", "vehicles", "demand_profile", "coordination", "demand_seconds")
    match = next(r for r in original if all(r["config"][k] == row["config"][k] for k in keys))
    before = ROOT / "results" / match["run_id"]
    for name in ("od-requests.json", "demand.rou.xml"):
        assert (folder / name).read_bytes() == (before / name).read_bytes(), (row["case_id"], name)
    source = summary["implementation_hash"]
    if data.get("source_amendment"):
        assert source == data["source_hash"], "New runs must use the optimized frozen source"
        equivalence = read(OUT / "cloud-equivalence.json")
        assert equivalence["status"] == "passed" and equivalence["after_source"] == source
    else:
        assert source == data.setdefault("source_hash", source), "Source changed within formal study"
    geom = geometry(folder)
    assert geom == data.setdefault("geometry_sha256", geom), "Lane geometry changed"
    if summary["reservation_policy"] == "legacy" and row["case_id"] == "ablation-legacy":
        baseline = next(r for r in original if r["case_id"] == "03-commute")
        a = read(folder / "journeys.json")["trips"]
        b = read(ROOT / "results" / baseline["run_id"] / "journeys.json")["trips"]
        assert [(r["vehicle_id"], r["actual_arrival"]) for r in a] == [
            (r["vehicle_id"], r["actual_arrival"]) for r in b
        ], "Legacy replay drifted"
        row["legacy_arrivals_match_original"] = True
    archive(row["run_id"])
    row.update(
        status="complete",
        summary=summary,
        external_pending_vehicle_seconds=pending_seconds,
        demand_sha256=hashlib.sha256((folder / "od-requests.json").read_bytes()).hexdigest(),
        routes_sha256=hashlib.sha256((folder / "demand.rou.xml").read_bytes()).hexdigest(),
        paired_original_run=match["run_id"],
        safety_audit="passed",
    )


def main():
    OUT.mkdir(exist_ok=True)
    path = OUT / "study.json"
    if path.exists():
        data = read(path)
    else:
        data = {
            "protocol": "reservation-bottleneck-v9",
            "status": "running",
            "registered_utc": datetime.now(UTC).isoformat(),
            "cases": cases(),
            "primary": "Count all requested trips, city-exterior waiting and cutoff residuals. Primary controllers share acceleration, continuous lane changes, body checks, proactive local taper guidance and legal detours; exact legacy replay retains original v5 driving.",
            "holdout_seeds": [],
            "development_validation_seeds": [71, 72, 73],
            "tuning_seeds": [71, 72],
        }
        atomic_json(path, data)
    assert data["protocol"] == "reservation-bottleneck-v9"
    for index, row in enumerate(data["cases"]):
        if row.get("status") == "complete":
            continue
        if not row.get("run_id"):
            state = live_state()
            while state is None:
                time.sleep(2)
                state = live_state()
            assert state["status"] != "running", "Do not interrupt another run"
            accepted = request("/api/run", row["config"])
            row.update(
                run_id=accepted["run_id"], effective_config=accepted["config"], status="running"
            )
            atomic_json(path, data)
            while True:
                # A newly created file can still be in the middle of its first write.
                # Readiness means the complete JSON and source manifest are present.
                try:
                    prepared = read(ROOT / "results" / row["run_id"] / "config.json")
                    assert prepared["source_sha256"] and prepared["implementation_hash"]
                    break
                except (FileNotFoundError, json.JSONDecodeError):
                    pass
                state = live_state()
                if state is None:
                    time.sleep(2)
                    continue
                assert state["status"] != "failed", state.get("error")
                time.sleep(0.2)
            archive(row["run_id"])
        print(f"[{index + 1}/{len(data['cases'])}] {row['case_id']} {row['run_id']}", flush=True)
        while not (ROOT / "results" / row["run_id"] / "summary.json").exists():
            state = live_state()
            if state is None:
                time.sleep(2)
                continue
            assert state["run_id"] == row["run_id"], "Active run changed"
            if state["status"] == "failed":
                row["error"] = state["error"]
                data["status"] = "interrupted"
                atomic_json(path, data)
                raise RuntimeError(state["error"])
            time.sleep(2)
        try:
            validate(row, data)
        except Exception as exc:
            row.update(status="failed_validation", error=repr(exc))
            data["status"] = "interrupted"
            atomic_json(path, data)
            raise
        atomic_json(path, data)
        s = row["summary"]
        print(
            f"Complete {s['completed']}/{s['vehicles']} stop={s['flow_metrics']['completed_mean_physical_stop_seconds']} external={row['external_pending_vehicle_seconds']} residual={s['unfinished'] + s['not_inserted']}",
            flush=True,
        )
    data["status"] = "complete"
    atomic_json(path, data)
    print("All paired native cases complete", flush=True)


if __name__ == "__main__":
    main()
