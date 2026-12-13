"""Exact-source checks for incident-only fixes; retain only zero-incident traffic."""

import hashlib
import json
import zipfile
from pathlib import Path

from experiments.peak_storage import atomic_json
from simulation.runner import IMPLEMENTATION_HASH, SOURCE_HASHES

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/advance-matrix"
BASE = "b089884ec868a68bc59f1cb024ab77a113f7b52e066cec4201f354cb94c96dd5"
INTERMEDIATE = "9818a08d8f73e2a734ddd7ac1c8c365f751abdb4888ea4cb3068dcafb7189dbc"
OLD = 'self.metadata.get("schema") == "city24-reservation-v1"'
NEW = 'bool(self.metadata.get("regions"))'
FULL_BLOCK = """\n\ndef fully_blocked_edges(incidents):
    lanes, totals = {}, {}
    for item in incidents:
        if item["status"] in ("cleared", "braking"):
            continue
        lanes.setdefault(item["edge"], set()).add(item["lane"])
        totals[item["edge"]] = item["road_lanes"]
    return {edge for edge, blocked in lanes.items() if len(blocked) >= totals[edge]}
"""


def expected_incidents(before):
    text = before.decode().replace("\r\n", "\n").replace(OLD, NEW)
    text = text.replace(
        'item["road_lanes"] == 1',
        'car is not None\n                        and abs(car["lateral_position"]) < 0.05\n                        and abs(car["lateral_speed"]) < 0.05',
    )
    text = text.replace('laneIndex=item["lane_index"],', 'laneIndex=car["lane_index"],')
    text = text.replace(
        "crew_walk_distance_m=round(gap, 3),",
        'crew_walk_distance_m=round(\n                                    ((item["x"] - car["position"][0]) ** 2\n                                     + (item["y"] - car["position"][1]) ** 2) ** 0.5, 3),',
    )
    text = text.replace(
        "crew_walk_speed_mps=1.4,\n",
        'crew_walk_speed_mps=1.4,\n                                tow_actual_staging_lane=car["lane_index"],\n                                staging_reason="stationary_queue_near_incident",\n',
    )
    return text.replace("\n", "\r\n").encode() if b"\r\n" in before else text.encode()


def prove_sources():
    current = {n.replace("\\", "/"): h for n, h in SOURCE_HASHES.items()}
    changes = {}
    for baseline in (BASE, INTERMEDIATE):
        changed = []
        with zipfile.ZipFile(ROOT / "results/source" / (baseline + ".zip")) as saved:
            manifest = {
                n.replace("\\", "/"): h
                for n, h in json.loads(saved.read("source-manifest.json")).items()
            }
            assert set(manifest) == set(current)
            for name, digest in current.items():
                before, after = saved.read(name), (ROOT / name).read_bytes()
                assert hashlib.sha256(before).hexdigest() == manifest[name]
                assert hashlib.sha256(after).hexdigest() == digest
                if name == "simulation/incidents.py":
                    assert expected_incidents(before) == after
                elif before != after:
                    assert baseline == BASE
                    if name == "simulation/rescue_access.py":
                        assert (
                            after.count(FULL_BLOCK.encode()) == 1
                            and after.replace(FULL_BLOCK.encode(), b"") == before
                        )
                    elif name == "simulation/reservation_adapter.py":
                        expected = before.replace(
                            b"from simulation.city.maneuvers import lane_change_locked\r\n",
                            b"from simulation.city.maneuvers import lane_change_locked\r\nfrom simulation.rescue_access import fully_blocked_edges\r\n",
                        )
                        assert (
                            expected.replace(
                                b'{i["edge"] for i in obstructions}',
                                b"fully_blocked_edges(obstructions)",
                            )
                            == after
                        )
                    elif name == "simulation/city/signal_adapter.py":
                        expected = before.replace(
                            b"from simulation.city.lane_recovery import LaneRecovery\n",
                            b"from simulation.city.lane_recovery import LaneRecovery\nfrom simulation.rescue_access import fully_blocked_edges\n",
                        )
                        assert (
                            expected.replace(
                                b'{i["edge"] for i in incidents if i["status"] not in ("cleared", "braking")}',
                                b"fully_blocked_edges(incidents)",
                            )
                            == after
                        )
                    else:
                        raise AssertionError("Unexpected source change: " + name)
                if before != after:
                    changed.append(name)
        changes[baseline] = changed
    proof = {
        "status": "passed",
        "baseline_source": BASE,
        "baseline_sources": [BASE, INTERMEDIATE],
        "updated_source": IMPLEMENTATION_HASH,
        "changed_files_by_baseline": changes,
        "retention_rule": "Only incident_mode=off and zero incident items: modified diversion/rescue branches unreachable, old/new blocked-edge inputs empty. All other source bytes identical.",
        "rerun_required": "All three random-incident controls, including current-lane queue staging and measured crew walking.",
        "scope": "Traffic semantics. Original HTTP, CPU and wall-time measurements remain source-specific observations.",
        "native_sources_preserved": True,
    }
    atomic_json(OUT / "source-amendment.json", proof)
    return proof


def verify_retained_case(row, summary, expected):
    proof = json.loads((OUT / "source-amendment.json").read_text(encoding="utf-8"))
    assert proof["status"] == "passed" and proof["updated_source"] == expected
    source = summary["implementation_hash"]
    assert source in proof["baseline_sources"]
    config = json.loads(
        (ROOT / "results" / row["run_id"] / "config.json").read_text(encoding="utf-8")
    )
    assert config["coordination"] == "global" and len(config["scenario"]["regions"]) == 24
    assert config["incident_mode"] == "off" and summary["incident_summary"]["breakdowns"] == 0
    from simulation.rescue_access import fully_blocked_edges

    assert fully_blocked_edges([]) == set()
    row["source_equivalence"] = {
        "recorded_source": source,
        "equivalent_to": expected,
        "reason": "No incident items: changed rescue/diversion branches unreachable; blocked-edge inputs both empty.",
    }


if __name__ == "__main__":
    print(prove_sources())
