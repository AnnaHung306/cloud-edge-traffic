"""Road-speed approach with bounded acceleration and a terminal junction speed."""

import math


def travel_seconds(distance, speed, accel, decel, cruise, terminal):
    d, v = max(0, distance), max(0, speed)
    a, b, cap = max(0.1, accel), max(0.1, decel), max(0.2, cruise)
    end = min(cap, max(0.2, terminal))
    if not d:
        return 0.0
    if v > cap:
        braking = (v * v - cap * cap) / (2 * b)
        if d <= braking:
            return (v - math.sqrt(max(0, v * v - 2 * b * d))) / b
        return (v - cap) / b + travel_seconds(d - braking, cap, a, b, cap, end)
    if v < end and d <= (end * end - v * v) / (2 * a):
        # The crossing value is a ceiling; a short start can reach the line below it.
        return (math.sqrt(v * v + 2 * a * d) - v) / a
    if v > end and d <= (v * v - end * end) / (2 * b):
        return (v - math.sqrt(max(0, v * v - 2 * b * d))) / b
    peak = min(cap, math.sqrt(max(0, (2 * a * b * d + b * v * v + a * end * end) / (a + b))))
    if peak < v:
        return (v - math.sqrt(max(0, v * v - 2 * b * d))) / b
    up, down = (peak * peak - v * v) / (2 * a), max(0, (peak * peak - end * end) / (2 * b))
    return (peak - v) / a + max(0, peak - end) / b + max(0, d - up - down) / max(0.2, peak)


def earliest(car):
    return travel_seconds(
        car["distance"],
        car["speed"],
        car["accel"],
        car["decel"],
        car["road_speed_limit"],
        car["crossing_speed_limit"],
    )


def pace(car, seconds):
    """A speed ceiling, not an instantaneous velocity or permission to enter."""
    if seconds <= 0.75 or car["distance"] <= 1:
        return float(car["crossing_speed_limit"])
    lo, hi = 0.5, float(car["road_speed_limit"])
    for _ in range(18):
        mid = (lo + hi) / 2
        eta = travel_seconds(
            car["distance"],
            car["speed"],
            car["accel"],
            car["decel"],
            mid,
            car["crossing_speed_limit"],
        )
        if eta > seconds:
            lo = mid
        else:
            hi = mid
    braking = math.sqrt(
        car["crossing_speed_limit"] ** 2 + 2 * car["decel"] * max(0, car["distance"])
    )
    return round(min(float(car["road_speed_limit"]), braking, hi + 0.05), 3)
