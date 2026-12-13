"""Acceleration-limited arrival estimates and a receding speed instruction."""

import math


def arrival_seconds(distance, speed, accel, decel, cap=5.0):
    if distance <= 0:
        return 0.0
    if speed <= cap:
        t = (cap - speed) / accel
        d = (speed + cap) * t / 2
        return (
            (-speed + math.sqrt(speed * speed + 2 * accel * distance)) / accel
            if distance <= d
            else t + (distance - d) / cap
        )
    t = (speed - cap) / decel
    d = (speed + cap) * t / 2
    return (
        (speed - math.sqrt(max(0, speed * speed - 2 * decel * distance))) / decel
        if distance <= d
        else t + (distance - d) / cap
    )


def arrival_speed(distance, speed, seconds, accel, decel, cap=5.0):
    if seconds <= 0.5 or distance <= 0:
        return cap

    def travelled(target):
        rate = accel if target >= speed else decel
        transition = min(seconds, abs(target - speed) / rate)
        end = speed + (rate * transition if target >= speed else -rate * transition)
        return (speed + end) * transition / 2 + target * (seconds - transition)

    low, high = 0.0, cap
    for _ in range(20):
        mid = (low + high) / 2
        if travelled(mid) < distance:
            low = mid
        else:
            high = mid
    return min(cap, max(0.2, high + 0.03))
