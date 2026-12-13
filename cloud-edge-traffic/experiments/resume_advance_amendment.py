"""Preserve prior evidence; rerun the incident cases changed by the fixes."""

import time

from experiments.advance_matrix import OUT, ROOT, cases, read, validate
from experiments.advance_source_amendment import prove_sources
from experiments.peak_storage import atomic_json
from experiments.research_native import request


def main():
    proof = prove_sources()
    while request("/api/live")["status"] == "running":
        time.sleep(2)
    data = read(OUT / "study.json")
    assert data["source_hash"] in proof["baseline_sources"]
    transport_excluded = []
    fresh = {r["case_id"]: r for r in cases()}
    for index, row in enumerate(data["cases"]):
        if row.get("run_id") and row.get("status") != "complete":
            path = ROOT / "results" / row["run_id"] / "summary.json"
            assert path.exists()
            summary = read(path)
            if any(
                summary.get(k, 0) for k in ("cloud_failures", "region_failures", "control_failures")
            ):
                assert all(
                    summary[k] == 0
                    for k in (
                        "colliding_vehicle_events",
                        "body_overlap_events",
                        "teleports",
                        "acceleration_violations",
                        "unauthorized_entries",
                    )
                )
                transport_excluded.append(
                    {
                        **row,
                        "summary": summary,
                        "reason": "Predeclared zero-transport-failure criterion: unexpected API timeout; original data retained, same config rerun.",
                    }
                )
                data["cases"][index] = fresh[row["case_id"]]
                continue
            validate(row, summary["implementation_hash"])
    target = OUT / ("diagnostics/study-before-amendment-" + data["source_hash"][:12] + ".json")
    assert not target.exists()
    atomic_json(target, data)
    fresh = {r["case_id"]: r for r in cases()}
    superseded, retained = list(data.get("superseded_incident_runs", [])), []
    for index, row in enumerate(data["cases"]):
        if row["scenario"] == "random":
            superseded.append(
                {
                    **row,
                    "reason": "Incident handling corrected: shared route ownership and lane-specific blockage. All incident controls rerun.",
                }
            )
            data["cases"][index] = fresh[row["case_id"]]
        elif row.get("status") == "complete":
            validate(row, proof["updated_source"])
            retained.append(
                {"case_id": row["case_id"], "run_id": row["run_id"], **row["source_equivalence"]}
            )
    data.update(
        status="running",
        source_hash=proof["updated_source"],
        source_amendment=proof,
        superseded_incident_runs=superseded,
        superseded_transport_runs=[*data.get("superseded_transport_runs", []), *transport_excluded],
    )
    atomic_json(OUT / "source-equivalent-cases.json", {"status": "passed", "cases": retained})
    atomic_json(OUT / "study.json", data)
    print(
        "Prepared corrected study: retained equivalent native evidence; three incident controls reset",
        flush=True,
    )


if __name__ == "__main__":
    main()
