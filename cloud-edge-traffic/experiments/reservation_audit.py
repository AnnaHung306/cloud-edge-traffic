"""Independent physical lease, native integral and unchanged-safety source checks."""

import ast
import json
import math
import zipfile
from collections import Counter
from itertools import pairwise
from pathlib import Path

import sumolib

from experiments.peak_audit import audit_one
from experiments.reservation_sources import verify_sources

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/reservation-improvement"


def verify_parallel_geometry(folder, config):
    net = sumolib.net.readNet(str(folder / "network.net.xml"), withInternal=True)
    checked = 0
    for j, topology in config["reservation_topologies"].items():
        node = net.getNode(j)
        indices = {
            f"{lane.getID()}>{conn.getToLane().getID()}": conn.getJunctionIndex()
            for edge in node.getIncoming()
            if edge.getFunction() != "internal"
            for lane in edge.getLanes()
            for conn in lane.getOutgoing()
            if conn.getToLane().getEdge().getFunction() != "internal" and conn.getViaLaneID()
        }
        for key, a in topology["movements"].items():
            for other in a.get("parallel_straight", []):
                b = topology["movements"][other]
                assert a["turn"] == b["turn"] == "s"
                assert a["incoming"] == b["incoming"] and a["outgoing"] == b["outgoing"]
                assert (
                    a["incoming_lane"] != b["incoming_lane"]
                    and a["outgoing_lane"] != b["outgoing_lane"]
                )
                assert not node.areFoes(indices[key], indices[other]) and not node.areFoes(
                    indices[other], indices[key]
                )
                p, q = a["shape"][0], a["shape"][-1]
                length = math.dist(p, q)
                dx, dy = (q[0] - p[0]) / length, (q[1] - p[1]) / length
                for row in (a, b):
                    origin = row["shape"][0]
                    assert all(
                        abs(-(x - origin[0]) * dy + (y - origin[1]) * dx) <= 0.005
                        for x, y in row["shape"]
                    )
                    assert all(
                        (y[0] - x[0]) * dx + (y[1] - x[1]) * dy > 0
                        for x, y in pairwise(row["shape"])
                    )
                bx, by = b["shape"][0]
                assert abs(-(bx - p[0]) * dy + (by - p[1]) * dx) >= 3.2 - 1e-6
                checked += 1
    assert checked // 2 == 64
    return checked // 2


def main():
    study = json.loads((OUT / "study.json").read_text(encoding="utf-8"))
    assert study["status"] == "complete"
    source_checks = verify_sources(study)
    baseline = "c6d291d8e751806b016272d1b922cd6666bf36fefd9b979a45ff6f333b44a12c"
    with (
        zipfile.ZipFile(ROOT / "results/source" / (baseline + ".zip")) as old,
        zipfile.ZipFile(ROOT / "results/source" / (study["source_hash"] + ".zip")) as new,
    ):
        assert old.read("simulation/city/demand.py") == new.read("simulation/city/demand.py")

        def methods(archive):
            tree = ast.parse(archive.read("simulation/city/physical.py"))
            cls = next(n for n in tree.body if isinstance(n, ast.ClassDef))
            return {n.name: n for n in cls.body if isinstance(n, ast.FunctionDef)}

        old_methods, new_methods = methods(old), methods(new)
        for name in ("update", "protect"):
            assert ast.dump(old_methods[name], include_attributes=False) == ast.dump(
                new_methods[name], include_attributes=False
            ), name

        class RemoveMergeCapIntegration(ast.NodeTransformer):
            changes = 0

            def visit_Assign(self, node):
                if any(
                    isinstance(t, ast.Name) and t.id == "caps" for t in node.targets
                ) and ast.dump(node.value) == ast.dump(
                    ast.parse("dict(self.merge_caps)", mode="eval").body
                ):
                    self.changes += 1
                    node.value = ast.Dict(keys=[], values=[])
                return self.generic_visit(node)

        cap_normalizer = RemoveMergeCapIntegration()
        normalized_caps = cap_normalizer.visit(new_methods["clearance_caps"])
        assert cap_normalizer.changes == 1
        assert ast.dump(old_methods["clearance_caps"], include_attributes=False) == ast.dump(
            normalized_caps, include_attributes=False
        )

        class RemoveDistanceAnnotation(ast.NodeTransformer):
            def visit_Assign(self, node):
                if any(
                    isinstance(t, ast.Subscript)
                    and isinstance(t.slice, ast.Constant)
                    and t.slice.value == "distance_to_lane_end"
                    for t in node.targets
                ):
                    return None
                return self.generic_visit(node)

        normalized = RemoveDistanceAnnotation().visit(new_methods["annotate_admission"])
        assert ast.dump(old_methods["annotate_admission"], include_attributes=False) == ast.dump(
            normalized, include_attributes=False
        )

        def maneuver(archive):
            return next(
                n
                for n in ast.parse(archive.read("simulation/city/maneuvers.py")).body
                if isinstance(n, ast.FunctionDef)
            )

        before_m, after_m = maneuver(old), maneuver(new)
        assert len(after_m.body[0].value.values[1].values) == 4
        after_m.body[0].value.values[1].values.pop()
        assert ast.dump(before_m, include_attributes=False) == ast.dump(
            after_m, include_attributes=False
        )
        assert old.read("services/edge/reservations.py") == new.read(
            "services/edge/reservation_legacy.py"
        )

        def functions(archive):
            tree = ast.parse(archive.read("simulation/reservation_geometry.py"))
            return {
                node.name: ast.dump(node, include_attributes=False)
                for node in tree.body
                if isinstance(node, ast.FunctionDef)
            }

        before, after = functions(old), functions(new)
        for name in ("rectangle", "swept", "overlaps"):
            assert before[name] == after[name]
    results = []
    for row in study["cases"]:
        if not row["config"].get("outage"):
            assert all(
                row["summary"].get(name, 0) == 0
                for name in ("control_failures", "region_failures", "cloud_failures")
            ), (
                "Unplanned transport interruption must remain a separate diagnostic, not a normal baseline"
            )
        result = audit_one(row)
        folder = ROOT / "results" / row["run_id"]
        config = json.loads((folder / "config.json").read_text(encoding="utf-8"))
        result["native_parallel_certificates_verified"] = verify_parallel_geometry(folder, config)
        assignments = json.loads((folder / "initial-plan.json").read_text(encoding="utf-8"))[
            "assignments"
        ]
        destinations = {r["vehicle_id"]: r["route"][-1] for r in assignments}
        recovered = 0
        taper_requests = taper_completed = taper_deferred = 0
        local_gates = 0
        local_edges = {t["incoming"] for t in config["scenario"]["tapers"]}
        edge_sources = {e["id"]: e["source"] for e in config["scenario"]["edges"]}
        head_limits = Counter()
        head_reasons = {
            "conflicting_path_occupied",
            "same_path_headway",
            "yield_to_conflicting_waiter",
            "exit_has_no_physical_space",
            "lateral_clearance",
            "wait_assigned_time",
        }
        no_extra_quota = config["receiving_policy"] == "physical" or config["mode"] != "reservation"
        for line in (folder / "events.ndjson").open(encoding="utf-8"):
            event = json.loads(line)
            if no_extra_quota and "decision" in event:
                assert event["decision"].get("regional_holds", 0) == 0
            if event.get("event") == "taper_merge_gate":
                assert event["edge"] in local_edges
                assert edge_sources[event["edge"]] in config["scenario"]["junctions"]
                assert event["position"] > 0
                local_gates += 1
            if event.get("event") == "taper_merge_lane_requested":
                assert config["safety_profile"] == "merge_safe"
                assert event["distance"] >= 25 and event["speed"] <= 3.1
                assert abs(int(event["lane"].rsplit("_", 1)[1]) - event["target"]) == 1
                taper_requests += 1
                if event.get("retry"):
                    assert event["speed"] <= 0.1
            elif event.get("event") == "taper_merge_native_deferred":
                assert event["reason"] == "cancel_unstarted_command_and_wait_at_current_lane"
                taper_deferred += 1
            elif event.get("event") == "taper_merge_lane_completed":
                assert event["time"] - event["started"] >= 3 - 1e-6
                assert not event["lane"].startswith(":")
                taper_completed += 1
            if event.get("event") != "lane_route_replanned":
                continue
            assert config["lane_recovery"] == "legal_detour" and event["wait_seconds"] >= 10
            assert event["before"][0] == event["after"][0]
            assert event["after"][-1] == destinations[event["vehicle_id"]]
            assert all(
                b in config["scenario"]["edge_model"][a]["next"]
                for a, b in pairwise(event["after"])
            )
            assert any(
                m["incoming_lane"] == event["lane"] and m["outgoing"] == event["after"][1]
                for m in config["reservation_topologies"][event["intersection_id"]][
                    "movements"
                ].values()
            )
            recovered += 1
        assert recovered == row["summary"]["lane_route_recoveries"]
        result["legal_lane_recoveries_verified"] = recovered
        assert taper_requests == row["summary"]["taper_merge_metrics"].get(
            "requested_lane_changes", 0
        )
        assert taper_completed == row["summary"]["taper_merge_metrics"].get(
            "completed_lane_changes", 0
        )
        result["continuous_taper_merges_verified"] = taper_completed
        assert taper_deferred == row["summary"]["taper_merge_metrics"].get(
            "native_unstarted_retries", 0
        )
        result["native_unstarted_retries_verified"] = taper_deferred
        result["taper_gates_inside_city_verified"] = local_gates
        if config["reservation_policy"] == "convoy" and config["mode"] == "reservation":
            for line in (folder / "frames.ndjson").open(encoding="utf-8"):
                frame = json.loads(line)
                for junction in frame["junctions"]:
                    for command in junction["decision"].get("vehicle_commands", []):
                        if (
                            command["reason"] in head_reasons
                            and command["action"] != "ENTER"
                            and command["distance"] <= 30
                        ):
                            head_limits[command["reason"]] += 1
            result["candidate_head_limit_snapshot_counts"] = dict(head_limits)
            result["candidate_sample_scope"] = (
                "Full5-second snapshots plus initial/final frames; repeated vehicle observations, neither independent vehicles nor stopped-time integrals."
            )
        if no_extra_quota:
            assert row["summary"]["regional_hold_samples"] == 0
            result["no_extra_regional_quota_verified"] = True
        if row["case_id"].startswith(("commute-", "heavy-")):
            assert config["safety_profile"] == "merge_safe"
            assert config["lane_recovery"] == "legal_detour", (
                "Primary controllers must share the same vehicle planner"
            )
        if row["summary"]["mode"] == "reservation":
            physical = json.loads(
                (ROOT / "results" / row["run_id"] / "city-audit.json").read_text(encoding="utf-8")
            )
            result["same_path_headway_pairs_verified"] = physical[
                "same_path_headway_pairs_verified"
            ]
            result["parallel_straight_pairs_verified"] = physical[
                "parallel_straight_pairs_verified"
            ]
        restart = row["summary"]["restart_samples"]
        assert all(
            (r["after"] - r["before"]) / r["dt_seconds"] <= r["accel_limit"] + 0.003
            for r in restart
        )
        result["restart_samples_verified"] = len(restart)
        results.append(result)
        print("Audited " + row["case_id"], flush=True)
    result = {
        "status": "passed",
        "runs": len(results),
        "source_hash": study["source_hash"],
        "source_checks": source_checks,
        "collision_braking_speed_checks_identical": True,
        "lane_change_admission_margins_identical": True,
        "merge_guard_additions": [
            "50m exit lane-change lock",
            "native mid-connector clearance axes",
            "early local taper gates and additive speed caps",
        ],
        "original_legacy_controller_preserved_exactly": True,
        "cases": results,
    }
    (OUT / "audit.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        "All native integrals, actual leases, same-path gaps and preserved safety sources verified",
        flush=True,
    )


if __name__ == "__main__":
    main()
