"""Cross-check physical events, edge leases, true SUMO network and vehicle dynamics."""

import json
import math
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def audit(rid):
    folder = ROOT / "results" / rid
    config = json.loads((folder / "config.json").read_text(encoding="utf-8"))
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    net = ET.parse(folder / "network.net.xml").getroot()
    assert not net.findall("tlLogic")
    for j, n in config["scenario"]["profiles"].items():
        assert net.find(f"junction[@id='{j}']").get("type") == "priority"
        roads = [e for e in config["scenario"]["edges"] if e["target"] == j or e["source"] == j]
        assert len(roads) == 8
        assert all(len(net.find(f"edge[@id='{e['id']}']").findall("lane")) == n for e in roads)
    zones = {
        j: {key: set(row["zones"]) for key, row in topo["movements"].items()}
        for j, topo in config["reservation_topologies"].items()
    }
    active = {j: {} for j in zones}
    inside = {j: set() for j in zones}
    max_inside = Counter()
    max_active = Counter()
    counts = Counter()
    entry_errors = []
    faults = []
    sources = Counter()
    peers = 0
    penalty_used = False
    for line in (folder / "events.ndjson").open(encoding="utf-8"):
        e = json.loads(line)
        event = e.get("event")
        if not event:
            d = e["decision"]
            assert d["kind"] == "reservation" and "phase" not in d and "signal_instruction" not in d
            sources[d["source"]] += 1
            peers = max(peers, d.get("peer_count", 0))
            penalty_used |= any(
                float(x) > 0
                for x in d.get("cloud_advice", {}).get("outgoing_penalties", {}).values()
            )
            continue
        counts[event] += 1
        if event in (
            "rescue_requested",
            "tow_dispatched",
            "tow_on_scene",
            "incident_cleared",
            "cloud_stopped",
            "cloud_restarted",
        ):
            faults.append({"time": e["time"], "event": event})
        if event == "physical_release":
            j = e["intersection_id"]
            key = e["movement_id"]
            tid = e["ticket_id"]
            assert e["time"] * 1000 >= e["slot_start_ms"]
            assert all(
                not zones[j][key] & zones[j][x["movement_id"]] for x in active[j].values()
            ), (rid, "conflicting releases", e)
            assert tid not in active[j]
            active[j][tid] = e
            max_active[j] = max(max_active[j], len(active[j]))
        elif event == "reserved_entry":
            j = e["intersection_id"]
            tid = e["ticket_id"]
            assert tid in active[j]
            assert e["movement_id"] == active[j][tid]["movement_id"]
            assert e["time"] * 1000 >= active[j][tid]["slot_start_ms"]
            entry_errors.append(round(e["time"] - e["entry_target_ms"] / 1000, 3))
            inside[j].add(tid)
            max_inside[j] = max(max_inside[j], len(inside[j]))
        elif event == "physical_tail_cleared":
            j = e["intersection_id"]
            tid = e["ticket_id"]
            assert tid in active[j]
            active[j].pop(tid)
            inside[j].discard(tid)
    for name in (
        "signal_lights",
        "colliding_vehicle_events",
        "body_overlap_events",
        "teleports",
        "acceleration_violations",
        "unauthorized_entries",
    ):
        assert summary[name] == 0, (name, summary[name])
    assert (
        summary["completed"] + summary["unfinished"] + summary["not_inserted"]
        == summary["vehicles"]
    )
    if summary["completed"] == summary["vehicles"]:
        assert all(not a for a in active.values())
    flow = config.get("flow_case", "mixed")
    if flow == "parallel_right":
        assert max_inside["J1"] >= 2, "No actual concurrent compatible crossings"
    if flow == "crossing":
        assert max_inside["J1"] == 1, "Crossing streams were not physically separated"
    samples = {}
    checked = 0
    for line in (folder / "motion.ndjson").open(encoding="utf-8"):
        m = json.loads(line)
        v = m["vehicle_id"]
        if v in samples:
            old = samples[v]
            dt = m["time"] - old["time"]
            assert dt > 0
            limit = 1.2 if v.startswith("tow-") else 1.8
            assert m["speed"] - old["speed"] <= limit * dt + 0.001
            checked += 1
        samples[v] = m
    for line in (folder / "commands.ndjson").open(encoding="utf-8"):
        c = json.loads(line)
        if c["action"] == "ENTER":
            assert c["reservation"]["state"] == "committed"
            assert c["issued_at"] * 1000 >= c["reservation"]["slot_start_ms"]
        assert 0 <= c["speed_ceiling_mps"] <= 5
    if summary["incident_mode"] == "demo":
        assert summary["incident_summary"]["cleared"] == 1
        assert counts["tow_dispatched"] == counts["tow_on_scene"] == counts["incident_cleared"] == 1
        assert counts["reserved_entry"] > 0
    if summary.get("outage"):
        assert [x["event"] for x in faults if x["event"].startswith("cloud_")] == [
            "cloud_stopped",
            "cloud_restarted",
        ]
        assert sources["edge-safe-degraded"] > 0
        assert sources["city-cloud-reservation"] > 0
    values = sorted(abs(x) for x in entry_errors)
    p95 = values[max(0, math.ceil(len(values) * 0.95) - 1)] if values else None
    return {
        "run_id": rid,
        "flow_case": flow,
        "implementation_hash": config["implementation_hash"],
        "zero_traffic_lights": True,
        "profiles": config["scenario"]["profiles"],
        "completed": summary["completed"],
        "unfinished": summary["unfinished"],
        "not_inserted": summary["not_inserted"],
        "peak_active": summary["peak_active"],
        "max_concurrent_committed": dict(max_active),
        "max_concurrent_inside": dict(max_inside),
        "physical_entry_count": counts["reserved_entry"],
        "entry_target_absolute_error_p95_seconds": p95,
        "entry_target_absolute_error_max_seconds": max(values) if values else None,
        "motion_checks": checked,
        "physical_events": dict(counts),
        "fault_timeline": faults,
        "cloud_peers_max": peers,
        "downstream_penalty_observed": penalty_used,
        "decision_sources": dict(sources),
        "all_safety_checks_passed": True,
    }


if __name__ == "__main__":
    import sys

    results = [audit(x) for x in sys.argv[1:]]
    (ROOT / "results/autonomous-audit.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(results, ensure_ascii=False), flush=True)
