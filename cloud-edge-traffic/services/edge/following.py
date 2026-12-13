"""Same-path following uses physical progress; crossing paths remain exclusive."""

import math


def parallel_clear(a_key, b_key, a, b, rows):
    def aligned(car):
        pose = car.get("parallel_pose", {})
        return (
            car.get("parallel_ready", False)
            and abs(pose.get("yaw_error_deg", 99)) <= 1
            and abs(pose.get("lateral_position", 99)) < 0.05
            and abs(pose.get("lateral_speed", 99)) < 0.05
        )

    return (
        b_key in rows[a_key].get("parallel_straight", [])
        and aligned(a)
        and aligned(b)
        and 0 < a.get("width", 99) <= 2.6
        and 0 < b.get("width", 99) <= 2.6
        and 0 < a.get("length", 99) <= 7.8
        and 0 < b.get("length", 99) <= 7.8
    )


def following_clear(car, leader):
    if leader.get("physical_state") == "cleared":
        return True
    progress = leader.get("front_progress_m")
    if progress is None or leader.get("speed", 0) < 0.2:
        return False
    gap = progress + car["distance"] - leader.get("length", 7.8)
    speed = car["speed"]
    closing = max(0, speed - leader.get("speed", 0))
    required = 3 + 1.5 * speed + closing * closing / (2 * car["decel"])
    return gap >= required


def approach_ceiling(car):
    """Road-limit cruise, then decelerate to the native lane/path speed limit."""
    return min(
        car.get("road_speed_limit", 5.0),
        math.sqrt(
            car.get("crossing_speed_limit", 5.0) ** 2
            + 2 * car["decel"] * max(0, car["distance"] - 30)
        ),
    )
