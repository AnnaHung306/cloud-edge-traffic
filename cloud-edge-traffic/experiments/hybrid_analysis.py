"""Audit arterial demand boundaries, adaptive transitions and all 36 cells."""

import json
from collections import Counter

import experiments.advance_analysis as common
import experiments.advance_figures as figures
from experiments.advance_matrix import ROOT, read
from experiments.hybrid_matrix import OUT, validate
from experiments.peak_storage import atomic_json
from simulation.city.metrics import percentile


def main():
    common.OUT = OUT
    common.validate = validate
    common.main()
    study = read(OUT / "study.json")
    data = read(OUT / "comparison.json")
    checks, background = [], {}
    for row in study["cases"]:
        folder = ROOT / "results" / row["run_id"]
        cfg = read(folder / "config.json")
        plans = {t["vehicle_id"]: t for t in read(folder / "initial-plan.json")["assignments"]}
        od = read(folder / "od-requests.json")
        local = [t for t in od if t["route_scope"] == "community"]
        background[row["scenario"], row["config"]["mode"]] = local
        main_ids = {v for v, p in plans.items() if p["route_scope"] == "arterial"}
        model = cfg["scenario"]["edge_model"]
        for vid in main_ids:
            assert all(model[e]["arterial"] for e in plans[vid]["route"])
        modes, junction_modes, route_checks = Counter(), {}, 0
        alignment = Counter()
        min_alignment_distance = None
        rounding_examples = []
        withdrawals = []
        physical_withdrawals, entered_tickets, cleared_tickets = [], set(), set()
        global_changes, incident_changes, incident_associations = 0, 0, 0
        incident_vehicles = set()
        for line in (folder / "events.ndjson").open(encoding="utf-8"):
            event = json.loads(line)
            name = event.get("event", "")
            if name == "global_reroute_applied":
                global_changes += 1
                if event.get("incident_ids"):
                    incident_changes += 1
                    incident_associations += len(event["incident_ids"])
                    incident_vehicles.add(event["vehicle_id"])
            if name == "physical_lease_withdrawn":
                physical_withdrawals.append(event)
            elif name == "reserved_entry":
                entered_tickets.add(event["ticket_id"])
            elif name == "physical_tail_cleared":
                cleared_tickets.add(event["ticket_id"])
            if name.startswith("approach_alignment_"):
                alignment[name] += 1
                assert name != "approach_alignment_late", (row["run_id"], event)
                if name == "approach_alignment_rounding_boundary":
                    assert 0 <= event["minimum_distance"] - event["distance"] <= 1e-6
                    if len(rounding_examples) < 5:
                        rounding_examples.append(event)
                if name == "approach_alignment_lane_requested":
                    assert event["minimum_change_distance"] >= 65
                    assert (
                        event["distance"] + 1e-6 >= event["minimum_change_distance"]
                        and event["speed"] <= 3.1
                    )
                    min_alignment_distance = min(
                        min_alignment_distance or event["distance"], event["distance"]
                    )
            if event.get("vehicle_id") in main_ids:
                route = event.get("after") or (
                    event.get("route") if event.get("event") == "global_reroute_applied" else None
                )
                if route:
                    assert all(model[e]["arterial"] for e in route), event
                    route_checks += 1
        for line in (folder / "reservations.ndjson").open(encoding="utf-8"):
            event = json.loads(line)
            if event["event"] == "stationary_approach_withdrawn":
                assert (
                    event["state"] == "released"
                    and event["front_progress_m"] <= -0.1
                    and event["speed"] <= 0.01
                    and event["parallel_ready"]
                    and event["stationary_seconds"] >= 3
                )
                withdrawals.append(event)
            if event["event"] == "strategy_changed":
                modes[event["strategy"]] += 1
                junction_modes.setdefault(event["intersection_id"], []).append(
                    {k: event[k] for k in ("time", "strategy", "reason")}
                )
        withdrawal_ids = {p["ticket_id"] for p in withdrawals}
        assert len(withdrawals) == len(withdrawal_ids)
        assert withdrawal_ids == {p["ticket_id"] for p in physical_withdrawals}
        assert not withdrawal_ids & (entered_tickets | cleared_tickets)
        result = next(r for r in data["runs"] if r["run_id"] == row["run_id"])
        result["adaptive_transitions"] = dict(modes)
        result["stationary_outside_withdrawals"] = len(withdrawals)
        result["adaptive_control_metrics"] = row["summary"]["reservation_metrics"]
        result["approach_alignment_metrics"] = row["summary"].get("approach_alignment_metrics", {})
        responses = row["summary"]["incident_responses"]
        # CitySession exports a sparse Counter; absent zero counts are valid.
        assert global_changes == row["summary"].get("global_reroutes", 0)
        assert incident_vehicles == {
            vid for response in responses.values() for vid in response["vehicles"]
        }
        assert incident_associations == sum(
            response["reroute_changes"] for response in responses.values()
        )
        result["coordination_metrics"] = {
            "global_route_changes": global_changes,
            "incident_route_changes": incident_changes,
            "incident_route_associations": incident_associations,
            "incident_unique_rerouted_vehicles": len(incident_vehicles),
            "incident_responses": responses,
        }
        journeys = read(folder / "journeys.json")["trips"]
        completed_elapsed = [t["total_elapsed_from_requested"] for t in journeys if t["completed"]]
        assert len(completed_elapsed) == result["cohort_completed"]
        result["elapsed_tail"] = {
            "completed_count": len(completed_elapsed),
            "completed_p95_seconds": percentile(completed_elapsed, 0.95),
            "completed_max_seconds": max(completed_elapsed, default=None),
            "restricted_max_seconds": max(
                (t["actual_arrival"] if t["completed"] else result["simulation_seconds"])
                - t["requested_departure"]
                for t in journeys
            ),
        }
        result["scope_audit"] = {
            "arterial_vehicles": len(main_ids),
            "community_vehicles": len(local),
            "checked_reroutes": route_checks,
            "small_road_violations": 0,
        }
        checks.append(
            {
                "run_id": row["run_id"],
                **result["scope_audit"],
                "adaptive_transitions": dict(modes),
                "stationary_outside_withdrawals": len(withdrawals),
                "withdrawal_examples": withdrawals[:5],
                "junction_strategy_events": junction_modes,
                "upstream_lane_preparation_events": dict(alignment),
                "rounding_boundary_examples": rounding_examples,
                "minimum_lane_change_request_distance_m": min_alignment_distance,
                "approach_alignment_metrics": row["summary"].get("approach_alignment_metrics", {}),
            }
        )
    for mode in ("fixed", "local", "reservation"):
        assert background["surge", mode] == background["commute", mode]
        assert len(background["surge", mode]) == 96
    adaptive = [r for r in data["runs"] if r["mode"] == "reservation"]
    data["withdrawal_verification"] = {
        "observed_in_matrix": sum(r["stationary_outside_withdrawals"] for r in adaptive),
        "positive_native_regression": "tests.test_native_withdrawal.NativeWithdrawalTests.test_real_car_stays_outside_then_restarts_only_with_new_permission",
        "test_evidence": "unit-tests.json",
    }
    assert any(r["adaptive_transitions"].get("platoon", 0) for r in adaptive)
    assert any(r["adaptive_transitions"].get("advance", 0) for r in adaptive)
    data["definitions"]["demand_scope"] = (
        "96 identical normal community trips retained in the surge; all excess vehicles remain on arterial roads through initial and dynamic routing."
    )
    atomic_json(OUT / "comparison.json", data)
    common.write_csv(
        OUT / "citywide-12.csv",
        [{k: v for k, v in r.items() if not isinstance(v, (dict, list))} for r in data["runs"]],
    )
    common.write_csv(
        OUT / "elapsed-tail.csv",
        [
            {
                "scenario": r["scenario"],
                "mode": r["mode"],
                "run_id": r["run_id"],
                **r["elapsed_tail"],
            }
            for r in data["runs"]
        ],
    )
    atomic_json(
        OUT / "scope-audit.json",
        {
            "status": "passed",
            "source_hash": data["source_hash"],
            "normal_surge_community_identical": True,
            "runs": checks,
        },
    )
    figures.OUT = OUT
    figures.MODES["reservation"] = "無燈號自適應"
    figures.main()
    print("Arterial boundaries and adaptive transitions audited")


if __name__ == "__main__":
    main()
