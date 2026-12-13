"""Fixed community background plus through traffic restricted to arterial roads."""

import math
import random

from shared.city_routing import candidates
from simulation.city.demand_profiles import sample

PAIRS = (
    ("J02", "J04"),
    ("J04", "J02"),
    ("J03", "J05"),
    ("J05", "J03"),
    ("J20", "J22"),
    ("J22", "J20"),
    ("J21", "J23"),
    ("J23", "J21"),
)


def arterial_edges(meta):
    return {
        e
        for c in meta["corridors"]
        if meta["profiles"].get(c["source"], 2) >= 2 and meta["profiles"].get(c["target"], 2) >= 2
        for e in c["edges"]
    }


def requests(meta, config):
    seed, total = config["seed"], config["vehicles"]
    profile, duration = config["demand_profile"], config["demand_seconds"]
    allowed = arterial_edges(meta)
    for edge, row in meta["edge_model"].items():
        row["arterial"] = edge in allowed
    background = min(96, total // 5)
    local_rng, main_rng = random.Random(seed ^ 0xC017), random.Random(seed)
    trips, cache = [], {}
    for i in range(total):
        community = i < background
        if community:
            a, b = PAIRS[i % len(PAIRS)]
            # Surge retains precisely the normal 480/900s community process.
            _, _, depart, period, _ = sample(
                local_rng,
                "offpeak" if profile == "offpeak" else "commute_day",
                900 if profile == "spillback" else duration,
            )
        else:
            a, b, depart, period, _ = sample(main_rng, profile, duration)
            if profile == "spillback":
                a, b = main_rng.choice(
                    (
                        ("W1", "E1"),
                        ("E1", "W1"),
                        ("W2", "E2"),
                        ("E2", "W2"),
                        ("N1", "S1"),
                        ("N2", "S2"),
                    )
                )
            else:
                a, b = main_rng.choice((("W1", "E1"), ("E1", "W1"), ("W2", "E2"), ("E2", "W2")))
        key = a, b, community
        if key not in cache:
            cache[key] = candidates(
                meta,
                a,
                b,
                count=1 if community else 4,
                allowed_edges=None if community else allowed,
            )
        depart = round(depart * 2) / 2
        trips.append(
            {
                "vehicle_id": f"v{i:06d}",
                "origin": a,
                "destination": b,
                "requested_departure": depart,
                "cohort": f"{a}>{b}:{math.floor(depart / 30)}",
                "candidates": cache[key],
                "demand_period": period,
                "trip_type": "fixed_community_background" if community else "arterial_through",
                "route_scope": "community" if community else "arterial",
            }
        )
    meta["arterial_vehicles"] = [t["vehicle_id"] for t in trips if t["route_scope"] == "arterial"]
    meta["demand_scope"] = {
        "plan": "arterial_city",
        "community_vehicles": background,
        "arterial_vehicles": total - background,
        "community_reference": "480 vehicles / 900 seconds normal demand",
    }
    return trips
