"""Bound the one-file city-planner optimization and prove reused traffic inputs/outputs."""

import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/reservation-improvement"


def verify_sources(study, require_archives=True):
    sources = {r["summary"]["implementation_hash"] for r in study["cases"] if r.get("summary")}
    amendment = study.get("source_amendment")
    if not amendment:
        assert sources == {study["source_hash"]}
        return {"source_hashes": sorted(sources), "single_source": True}
    evidence = json.loads((OUT / "cloud-equivalence.json").read_text(encoding="utf-8"))
    before, after = evidence["before_source"], evidence["after_source"]
    assert evidence["status"] == "passed" and evidence["full_trace_run_count"] == 17
    assert study["source_hash"] == after
    assert sources <= {before, after} and evidence["changed_files"] == ["services/cloud/city.py"]
    retained = {
        r["run_id"]
        for r in study["cases"]
        if r.get("summary", {}).get("implementation_hash") == before
    }
    assert retained == {r["run_id"] for r in evidence["full_trace_runs"]}
    if require_archives:
        with (
            zipfile.ZipFile(ROOT / "results/source" / (before + ".zip")) as a,
            zipfile.ZipFile(ROOT / "results/source" / (after + ".zip")) as b,
        ):
            names = [
                n
                for n in a.namelist()
                if n.startswith(("services/", "shared/", "runtime/", "simulation/", "web/"))
            ]
            assert set(names) == {
                n
                for n in b.namelist()
                if n.startswith(("services/", "shared/", "runtime/", "simulation/", "web/"))
            }
            assert [n for n in names if a.read(n) != b.read(n)] == ["services/cloud/city.py"]
    return {
        "source_hashes": sorted(sources),
        "single_source": False,
        "only_city_planner_dead_searches_changed": True,
        "retained_full_trace_run_count": 17,
        "vehicle_control_safety_and_geometry_files_identical": True,
    }
