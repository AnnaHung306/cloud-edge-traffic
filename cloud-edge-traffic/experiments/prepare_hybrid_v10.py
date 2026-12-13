"""Preserve V9 diagnostics, then start fresh paired measurements of the V10 code."""

import shutil

from experiments.advance_matrix import read
from experiments.hybrid_matrix import OUT, cases
from experiments.peak_storage import atomic_json
from experiments.research_native import request
from simulation.runner import IMPLEMENTATION_HASH


def main():
    assert request("/api/live")["status"] != "running"
    old = read(OUT / "study.json")
    assert old["protocol"] == "hybrid-matrix-v9"
    diagnostic = OUT / "diagnostics"
    shutil.copy2(OUT / "study.json", diagnostic / "prototype-v9-study.json")
    for name in ("unit-tests.json", "unit-tests.log", "local-container-source.json"):
        shutil.copy2(OUT / name, diagnostic / ("prototype-v9-" + name))
    shutil.copytree(OUT / "browser", diagnostic / "browser-v9")
    atomic_json(
        diagnostic / "v9-owned-stop-root-cause.json",
        {
            "status": "reproduced-and-corrected",
            "original_source_hash": old["source_hash"],
            "affected_example": "20261209-110959-local-968300",
            "vehicle_id": "v000248",
            "observed_before_fix": {
                "time": 440.0,
                "edge": "M15x16_J15",
                "lane": "M15x16_J15_0",
                "native_stop_position": 79.60000000000001,
                "native_stop_duration": 1000000,
                "controller_gate": None,
                "controller_upstream_gate": None,
                "alignment_owner": "v000354",
            },
            "observed_after_fix": {
                "retained_through_lane_change_at": 441.0,
                "released_at": 460.5,
                "native_stops_after_release": [],
            },
            "cause": "Filtered candidates were incorrectly used as the native-stop lifecycle presence set.",
            "trace": "../../diagnostic-owned-stops-v9/stop-trace.ndjson",
            "formal_scope": "V9 records retained as development data; all formal cells rerun on V10.",
        },
    )
    atomic_json(
        OUT / "study.json",
        {
            "protocol": "hybrid-matrix-v10",
            "source_hash": IMPLEMENTATION_HASH,
            "status": "running",
            "cases": cases(),
            "community_reference": {"vehicles": 96, "duration_seconds": 900, "seed": 74},
        },
    )
    print("V9 diagnostics preserved; V10 starts with fresh native cases", IMPLEMENTATION_HASH)


if __name__ == "__main__":
    main()
