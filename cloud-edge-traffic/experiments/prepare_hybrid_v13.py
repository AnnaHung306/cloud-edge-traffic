"""Freeze all-fresh paired runs after a shared physical admission correction."""

from experiments.hybrid_matrix import OUT, cases
from experiments.peak_storage import atomic_json
from experiments.research_native import request
from simulation.runner import IMPLEMENTATION_HASH


def main():
    assert request("/api/live")["status"] != "running"
    assert (OUT / "diagnostics/prototype-v12/study.json").exists()
    atomic_json(
        OUT / "source-path-equivalence.json",
        {
            "status": "passed",
            "source_hash": IMPLEMENTATION_HASH,
            "cases": [],
            "basis": "All twelve runs are fresh; no previous code path aliases.",
        },
    )
    atomic_json(
        OUT / "study.json",
        {
            "protocol": "hybrid-matrix-v13",
            "source_hash": IMPLEMENTATION_HASH,
            "status": "running",
            "cases": cases(),
            "community_reference": {"vehicles": 96, "duration_seconds": 900, "seed": 74},
            "source_path_equivalence": [],
        },
    )
    print("Frozen twelve fresh cases", IMPLEMENTATION_HASH)


if __name__ == "__main__":
    main()
