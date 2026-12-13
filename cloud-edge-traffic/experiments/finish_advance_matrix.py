"""Adopt exact protocol preflights, then finish all paired controls without duplication."""

import time

from experiments.advance_matrix import OUT, cases, read, validate
from experiments.advance_matrix import main as execute_matrix
from experiments.peak_storage import atomic_json
from experiments.research_native import request
from simulation.runner import IMPLEMENTATION_HASH


def main():
    study = OUT / "study.json"
    if not study.exists():
        # The two runs were declared before measurement and use identical formal configs.
        rows = cases()
        adopted = []
        for scenario in ("random", "surge"):
            target = OUT / (scenario + "-reservation-pilot-advance.json")
            while not target.exists() or read(target).get("status") != "complete":
                state = request("/api/live")
                assert state["status"] != "failed", state.get("error")
                time.sleep(2)
            pilot = read(target)
            row = next(r for r in rows if r["case_id"] == scenario + "-reservation")
            assert row["config"] == pilot["config"], "Preflight must equal the declared protocol"
            validate(pilot, IMPLEMENTATION_HASH)
            for key in ("run_id", "effective_config", "status", "summary"):
                row[key] = pilot[key]
            adopted.append(
                {"case_id": row["case_id"], "run_id": row["run_id"], "config_identical": True}
            )
        atomic_json(
            study,
            {
                "protocol": "advance-matrix-v1",
                "status": "running",
                "source_hash": IMPLEMENTATION_HASH,
                "cases": rows,
                "adopted_exact_protocol_preflights": adopted,
            },
        )
        print("Adopted two source-identical, config-identical native runs", flush=True)
    execute_matrix()
    from experiments.advance_analysis import main as analyse
    from experiments.advance_figures import main as figures

    analyse()
    figures()


if __name__ == "__main__":
    main()
