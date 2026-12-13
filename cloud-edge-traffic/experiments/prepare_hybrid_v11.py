"""Keep failed candidate evidence and retain only audited unchanged signal code."""

import shutil

from experiments.advance_matrix import read
from experiments.hybrid_matrix import OUT, cases, validate
from experiments.peak_storage import atomic_json
from experiments.research_native import request
from simulation.runner import IMPLEMENTATION_HASH


def main():
    assert request("/api/live")["status"] != "running"
    old = read(OUT / "study.json")
    assert old["protocol"] == "hybrid-matrix-v10"
    dest = OUT / "diagnostics" / "prototype-v10"
    dest.mkdir(exist_ok=False)
    for name in ("study.json", "unit-tests.json", "unit-tests.log", "local-container-source.json"):
        shutil.copy2(OUT / name, dest / name)
    shutil.copytree(OUT / "browser", dest / "browser")
    rows = cases()
    retained = []
    for index, row in enumerate(rows):
        previous = next(r for r in old["cases"] if r["case_id"] == row["case_id"])
        if previous.get("status") == "complete" and row["config"]["mode"] in ("local", "fixed"):
            assert previous["config"] == row["config"]
            validate(previous, IMPLEMENTATION_HASH)
            rows[index] = previous
            retained.append(
                {
                    "case_id": row["case_id"],
                    "run_id": previous["run_id"],
                    **previous["source_equivalence"],
                }
            )
    atomic_json(
        OUT / "source-path-equivalence.json",
        {"status": "passed", "source_hash": IMPLEMENTATION_HASH, "cases": retained},
    )
    atomic_json(
        OUT / "study.json",
        {
            "protocol": "hybrid-matrix-v11",
            "source_hash": IMPLEMENTATION_HASH,
            "status": "running",
            "cases": rows,
            "community_reference": {"vehicles": 96, "duration_seconds": 900, "seed": 74},
            "source_path_equivalence": retained,
        },
    )
    print(
        "Reservation-only changes audited; retained signal cases",
        len(retained),
        IMPLEMENTATION_HASH,
    )


if __name__ == "__main__":
    main()
