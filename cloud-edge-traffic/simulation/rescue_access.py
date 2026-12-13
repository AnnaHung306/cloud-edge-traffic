"""A real stationary tow may stage nearby without violating a lane-change lock."""

import math


def fully_blocked_edges(incidents):
    lanes, totals = {}, {}
    for item in incidents:
        if item["status"] in ("cleared", "braking"):
            continue
        lanes.setdefault(item["edge"], set()).add(item["lane"])
        totals[item["edge"]] = item["road_lanes"]
    return {edge for edge, blocked in lanes.items() if len(blocked) >= totals[edge]}


def reachable_staging(item, car, native_stopped):
    if (
        item["status"] != "dispatched"
        or item.get("tow_staging_position")
        or native_stopped
        or car["edge"] != item["edge"]
        or car["speed"] >= 0.1
        or abs(car.get("lateral_position", 0)) >= 0.05
        or abs(car.get("lateral_speed", 0)) >= 0.05
    ):
        return None
    target_lane = item.get("tow_target_lane", (item["lane_index"] + 1) % item["road_lanes"])
    if (
        car["lane_index"] == target_lane
        or abs(car["position_on_lane"] - item["tow_stop_position"]) >= 1
    ):
        return None
    distance = math.dist(car["position"], (item["x"], item["y"]))
    if not 5 <= distance <= 150:
        return None
    return {
        "tow_staging_position": car["position_on_lane"],
        "crew_walk_distance_m": distance,
        "crew_walk_speed_mps": 1.4,
        "rescue_access": "park_and_walk",
        "tow_actual_staging_lane": car["lane_index"],
        "staging_reason": "stop_lane_mismatch_at_reachable_stationary_position",
    }
