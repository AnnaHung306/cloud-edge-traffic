"""Independently join native SUMO trips, actual reservations, tapers and cloud plans."""

import json
import math
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from itertools import pairwise
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def audit(run):
    folder = ROOT / "results" / run
    config, summary = read(folder / "config.json"), read(folder / "summary.json")
    meta = config["scenario"]
    assert len(meta["junctions"]) == 24
    net = ET.parse(folder / "network.net.xml").getroot()
    assert not net.findall("tlLogic")
    profiles = Counter(meta["profiles"].values())
    assert profiles == {3: 4, 2: 12, 1: 8}
    for j, count in meta["profiles"].items():
        roads = [e for e in meta["edges"] if e["source"] == j or e["target"] == j]
        assert len(roads) == 8
        assert all(len(net.find(f"edge[@id='{r['id']}']").findall("lane")) == count for r in roads)
    for taper in meta["tapers"]:
        links = [
            c
            for c in net.findall("connection")
            if c.get("from") == taper["incoming"] and c.get("to") == taper["outgoing"]
        ]
        assert links
        assert all(
            int(c.get("fromLane")) < taper["from_lanes"]
            and int(c.get("toLane")) < taper["to_lanes"]
            for c in links
        )
    initial = {p["vehicle_id"]: p for p in read(folder / "initial-plan.json")["assignments"]}
    journeys = read(folder / "journeys.json")
    trips = {
        t.get("id"): t
        for t in ET.parse(folder / "tripinfo.xml").getroot()
        if t.get("id", "").startswith("v")
    }
    model = meta["edge_model"]
    roads = {e["id"]: e for e in meta["edges"]}

    def legal_route(route):
        assert route
        assert all(b in model[a]["next"] for a, b in pairwise(route)), route

    cohort_rows = defaultdict(list)
    for row in journeys["trips"]:
        plan = initial[row["vehicle_id"]]
        assert row["first_eta"] == plan["first_eta"]
        assert roads[plan["route"][0]]["source"] == row["origin"]
        assert roads[plan["route"][-1]]["target"] == row["destination"]
        legal_route(plan["route"])
        native = trips.get(row["vehicle_id"])
        arrival = float(native.get("arrival")) if native is not None else -1
        assert row["actual_arrival"] == (arrival if arrival >= 0 else None)
        if row["completed"]:
            assert abs(row["original_eta_error"] - (arrival - plan["first_eta"])) < 0.0011
        cohort_rows[row["cohort"]].append(row)
    for group in journeys["cohorts"]:
        rows = cohort_rows[group["cohort"]]
        done = [r for r in rows if r["completed"]]
        assert group["completed"] == len(done)
        if len(done) >= 2:
            expected = max(r["actual_arrival"] for r in done) - min(
                r["actual_arrival"] for r in done
            )
            assert abs(expected - group["arrival_spread_seconds"]) < 0.001
        assert group["fully_observed"] == (len(rows) >= 2 and len(rows) == len(done))
    active = {j: {} for j in meta["junctions"]}
    active_movements = {j: {} for j in active}
    following_proofs = defaultdict(list)
    following_checks = 0
    parallel_checks = 0
    inside = {j: set() for j in active}
    maximum, counts, sources = Counter(), Counter(), Counter()
    entry_errors, faults = [], []
    for line in (folder / "events.ndjson").open(encoding="utf-8"):
        e = json.loads(line)
        event = e.get("event")
        if not event:
            decision = e["decision"]
            assert decision["kind"] == "reservation" and "phase" not in decision
            key = e["intersection_id"], e["simulation_time"]
            slots = {t["ticket_id"]: t for t in decision["slots"]}
            for follower_id, leader_id, parallel in following_proofs.pop(key, []):
                follower, leader = slots[follower_id], slots[leader_id]
                if parallel:
                    assert (
                        leader["movement_id"]
                        in config["reservation_topologies"][e["intersection_id"]]["movements"][
                            follower["movement_id"]
                        ]["parallel_straight"]
                    )
                    for car in (follower, leader):
                        assert 0 < car["width"] <= 2.6 and 0 < car["length"] <= 7.8
                        pose = car["parallel_pose"]
                        assert car["parallel_ready"] and abs(pose["yaw_error_deg"]) <= 1
                        assert (
                            abs(pose["lateral_position"]) < 0.05
                            and abs(pose["lateral_speed"]) < 0.05
                        )
                    parallel_checks += 1
                    continue
                assert follower["movement_id"] == leader["movement_id"]
                assert leader["speed"] >= 0.2
                gap = leader["front_progress_m"] - follower["front_progress_m"] - leader["length"]
                speed = follower["speed"]
                closing = max(0, speed - leader["speed"])
                decel = 3 if follower["vehicle_id"].startswith("tow-") else 4
                assert gap >= 3 + 1.5 * speed + closing * closing / (2 * decel) - 1e-6
                following_checks += 1
            sources[decision["source"]] += 1
            continue
        counts[event] += 1
        if event == "physical_release":
            j, movement = e["intersection_id"], e["movement_id"]
            zones = set(config["reservation_topologies"][j]["movements"][movement]["zones"])
            for other_id, other_zones in active[j].items():
                if not zones.intersection(other_zones):
                    continue
                assert config.get("reservation_policy") == "convoy"
                parallel = movement != active_movements[j][other_id]
                if parallel:
                    assert active_movements[j][other_id] in config["reservation_topologies"][j][
                        "movements"
                    ][movement].get("parallel_straight", []), (
                        "Crossing paths were released together"
                    )
                following_proofs[j, e["time"]].append((e["ticket_id"], other_id, parallel))
            active[j][e["ticket_id"]] = zones
            active_movements[j][e["ticket_id"]] = movement
        elif event == "reserved_entry":
            j = e["intersection_id"]
            assert e["ticket_id"] in active[j]
            assert e["time"] * 1000 >= e["release_at_ms"]
            inside[j].add(e["ticket_id"])
            maximum[j] = max(maximum[j], len(inside[j]))
            entry_errors.append(abs(e["time"] - e["entry_target_ms"] / 1000))
        elif event == "physical_tail_cleared":
            j = e["intersection_id"]
            assert e["ticket_id"] in active[j]
            active[j].pop(e["ticket_id"])
            active_movements[j].pop(e["ticket_id"])
            inside[j].discard(e["ticket_id"])
        elif event in ("global_reroute_applied", "lane_route_replanned"):
            legal_route(e["after"])
            assert e["after"][-1] == initial[e["vehicle_id"]]["route"][-1]
            if event == "lane_route_replanned":
                assert e["wait_seconds"] >= 10
                assert e["before"][0] == e["after"][0]
                assert not any(
                    tid.endswith(":" + e["vehicle_id"])
                    for leases in active.values()
                    for tid in leases
                )
                assert any(
                    row["incoming_lane"] == e["lane"] and row["outgoing"] == e["after"][1]
                    for row in config["reservation_topologies"][e["intersection_id"]][
                        "movements"
                    ].values()
                )
        elif event == "taper_passage":
            assert any(
                t["incoming"] == e["incoming"] and t["outgoing"] == e["outgoing"]
                for t in meta["tapers"]
            )
        if event in (
            "cloud_stopped",
            "cloud_restarted",
            "rescue_requested",
            "tow_dispatched",
            "tow_on_scene",
            "incident_cleared",
        ):
            faults.append({"time": e["time"], "event": event})
    assert not following_proofs, "Release proof did not join its actual decision record"
    assert counts["lane_route_replanned"] == summary.get("lane_route_recoveries", 0)
    for key in (
        "signal_lights",
        "colliding_vehicle_events",
        "body_overlap_events",
        "teleports",
        "acceleration_violations",
        "unauthorized_entries",
    ):
        assert summary[key] == 0, key
    for key in ("all_road_body_overlaps", "braking_limit_violations"):
        assert summary["physical_metrics"][key] == 0, key
    assert (
        summary["completed"] + summary["unfinished"] + summary["not_inserted"] == config["vehicles"]
    )
    if summary["completed"] == config["vehicles"]:
        assert all(not leases for leases in active.values())
    if config["incident_mode"] == "demo":
        assert summary["incident_summary"]["cleared"] == 1
        assert counts["tow_on_scene"] == counts["incident_cleared"] == 1
    if config.get("outage"):
        assert counts["cloud_stopped"] == counts["cloud_restarted"] == 1
        assert sources["region-cloud-degraded"] > 0
        assert summary["cloud_state_restores"] == 1
    report = {
        "run_id": run,
        "implementation_hash": config["implementation_hash"],
        "coordination": config["coordination"],
        "pattern": config["traffic_pattern"],
        "junctions": 24,
        "tapers": len(meta["tapers"]),
        "completed": summary["completed"],
        "unfinished": summary["unfinished"],
        "not_inserted": summary["not_inserted"],
        "physical_events": dict(counts),
        "max_simultaneous_inside": dict(maximum),
        "entry_target_absolute_error_p95": sorted(entry_errors)[
            max(0, math.ceil(len(entry_errors) * 0.95) - 1)
        ]
        if entry_errors
        else None,
        "decision_sources": dict(sources),
        "fault_timeline": faults,
        "arrival_metrics": journeys["summary"],
        "all_checks_passed": True,
        "same_path_headway_pairs_verified": following_checks,
        "parallel_straight_pairs_verified": parallel_checks,
    }
    (folder / "city-audit.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


if __name__ == "__main__":
    results = [audit(rid) for rid in sys.argv[1:]]
    (ROOT / "results/city-audit.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            [
                {k: r[k] for k in ("run_id", "completed", "unfinished", "all_checks_passed")}
                for r in results
            ]
        ),
        flush=True,
    )
