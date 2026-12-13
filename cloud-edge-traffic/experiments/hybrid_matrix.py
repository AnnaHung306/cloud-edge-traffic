"""Frozen paired inputs for adaptive signal-free control and arterial-only surges."""

import argparse

import experiments.advance_matrix as engine
from experiments.peak_storage import atomic_json
from simulation.runner import IMPLEMENTATION_HASH

OUT = engine.ROOT / "results/hybrid-matrix"
BASE_VALIDATE = engine.validate


def validate(row, source):
    summary = engine.read(engine.ROOT / "results" / row["run_id"] / "summary.json")
    recorded = summary["implementation_hash"]
    if recorded != source:
        from experiments.hybrid_sources import prove_display_only, prove_unchanged_signal_path

        row["source_equivalence"] = (
            prove_unchanged_signal_path(recorded, row["config"]["mode"])
            if row["config"]["mode"] in ("fixed", "local")
            else prove_display_only(recorded)
        )
    BASE_VALIDATE(row, recorded)
    assert summary.get("approach_alignment_metrics", {}).get("late_approaches", 0) == 0


def cases():
    rows = engine.cases()
    for row in rows:
        row["config"].update(
            seed=74, demand_plan="arterial_city", coverage_mix=False, approach_alignment=True
        )
        if row["config"]["mode"] == "reservation":
            row["config"]["reservation_policy"] = "hybrid"
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--case")
    parser.add_argument("--legacy-funnel", action="store_true")
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True)
    engine.OUT = OUT
    engine.validate = validate
    if args.legacy_funnel:
        path = OUT / "legacy-funnel-hybrid.json"
        row = (
            engine.read(path)
            if path.exists()
            else next(r for r in engine.cases() if r["case_id"] == "surge-reservation")
        )
        row["config"].update(reservation_policy="hybrid", demand_plan="legacy_mix")
        row["case_id"] = "legacy-funnel-hybrid"
        if not row.get("run_id"):
            reply = engine.request("/api/run", row["config"])
            row.update(run_id=reply["run_id"], effective_config=reply["config"], status="running")
            atomic_json(path, row)
        try:
            engine.execute(row, IMPLEMENTATION_HASH)
        finally:
            atomic_json(path, row)
        return
    path = OUT / "study.json"
    data = (
        engine.read(path)
        if path.exists()
        else {
            "protocol": "hybrid-matrix-v13",
            "source_hash": IMPLEMENTATION_HASH,
            "status": "running",
            "cases": cases(),
            "community_reference": {"vehicles": 96, "duration_seconds": 900, "seed": 74},
        }
    )
    if data["source_hash"] != IMPLEMENTATION_HASH:
        from experiments.hybrid_sources import prove_display_only

        data["display_source_correction"] = prove_display_only(data["source_hash"])
        atomic_json(OUT / "display-source-correction.json", data["display_source_correction"])
        data["source_hash"] = IMPLEMENTATION_HASH
        for existing in data["cases"]:
            if existing.get("status") == "complete":
                validate(existing, IMPLEMENTATION_HASH)
    desired = cases()
    assert [r["config"] for r in data["cases"]] == [r["config"] for r in desired]
    for row in data["cases"]:
        if args.case and row["case_id"] != args.case:
            continue
        if row.get("status") == "complete":
            continue
        if not row.get("run_id"):
            reply = engine.request("/api/run", row["config"])
            row.update(run_id=reply["run_id"], effective_config=reply["config"], status="running")
            atomic_json(path, data)
        try:
            engine.execute(row, IMPLEMENTATION_HASH)
        finally:
            atomic_json(path, data)
    if all(r.get("status") == "complete" for r in data["cases"]):
        data["status"] = "complete"
        atomic_json(path, data)
        import experiments.advance_analysis as analysis

        analysis.OUT = OUT
        analysis.main()


if __name__ == "__main__":
    main()
