"""Explicit, expiring vehicle instructions; SUMO retains collision/acceleration checks."""

import math


def vehicle_guidance(report):
    now = float(report["simulation_time"])
    blocked = {i["lane"] for i in report.get("incidents", []) if i["status"] != "cleared"}
    commands = []
    for car in report.get("approaching", []):
        legal = [i for i in car["allowed_lanes"] if f"{car['incoming']}_{i}" not in blocked]
        current = car["lane_index"]
        lane = current if current in legal else legal[0] if legal else current
        green = report["stage"] == "green" and report["phase"] == car["movement_phase"]
        stop = not green or not legal
        ceiling = (
            min(
                float(car["max_speed"]),
                math.sqrt(2 * float(car["decel"]) * max(0, car["distance"] - 4)),
            )
            if stop
            else float(car["max_speed"])
        )
        action = "HOLD" if stop else "CROSS"
        reason = "red_or_clearance" if stop else "protected_movement"
        if not legal:
            reason = "all_legal_lanes_blocked"
        elif lane != current:
            action, reason = "CHANGE_LANE", "turn_lane_or_incident_merge"
        commands.append(
            {
                "command_id": f"{report['intersection_id']}:{now}:{car['vehicle_id']}",
                "vehicle_id": car["vehicle_id"],
                "next_edge": car.get("outgoing"),
                "intersection_id": report["intersection_id"],
                "issued_at": now,
                "valid_until": now + 2,
                "action": action,
                "reason": reason,
                "target_lane": lane,
                "allowed_lanes": legal,
                "turn": car["turn"],
                "speed_ceiling_mps": round(ceiling, 3),
                "accel_limit_mps2": car["accel"],
                "distance": car["distance"],
                "permission": "yield_stop" if stop else "protected_green",
            }
        )
    return commands


def service_requests(report):
    return [
        {
            "request_id": i["incident_id"],
            "type": "tow_prealert" if i["status"] == "braking" else "tow_dispatch",
            "intersection_id": i["intersection_id"],
            "vehicle_id": i["vehicle_id"],
            "lane": i["lane"],
            "position": i["position"],
            "status": i["status"],
            "avoid_edge": i["edge"],
            "penalty_seconds": 300,
            "merge_lanes": [lane for lane in range(i["road_lanes"]) if lane != i["lane_index"]],
        }
        for i in report.get("incidents", [])
        if i["status"] in ("braking", "reported", "dispatched", "on_scene")
    ]
