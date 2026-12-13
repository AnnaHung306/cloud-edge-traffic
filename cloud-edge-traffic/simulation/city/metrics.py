"""Actual arrival spread and immutable ETA error, including incomplete cohorts."""

import json
from collections import defaultdict


def percentile(values, p):
    if not values:
        return None
    values = sorted(values)
    return round(values[max(0, __import__("math").ceil(len(values) * p) - 1)], 3)


def finish(folder, plans, trips, last_eta):
    native = {row.get("id"): row for row in trips}
    records, groups = [], defaultdict(list)
    for plan in plans:
        trip = native.get(plan["vehicle_id"])
        arrival = float(trip.get("arrival", "-1")) if trip is not None else -1
        depart = float(trip.get("depart", "-1")) if trip is not None else -1
        actual = arrival if arrival >= 0 else None
        row = {
            **plan,
            "actual_departure": depart if depart >= 0 else None,
            "actual_arrival": actual,
            "total_elapsed_from_requested": round(actual - plan["requested_departure"], 3)
            if actual is not None
            else None,
            "original_eta_error": round(actual - plan["first_eta"], 3)
            if actual is not None
            else None,
            "last_prediction": last_eta.get(plan["vehicle_id"], plan["first_eta"]),
            "completed": actual is not None,
        }
        records.append(row)
        groups[plan["cohort"]].append(row)
    cohorts = []
    for name, rows in sorted(groups.items()):
        done = [r for r in rows if r["completed"]]
        comparable = len(rows) >= 2 and len(done) == len(rows)
        arrivals = [r["actual_arrival"] for r in done]
        durations = [r["total_elapsed_from_requested"] for r in done]
        spread = round(max(arrivals) - min(arrivals), 3) if len(arrivals) >= 2 else None
        cohorts.append(
            {
                "cohort": name,
                "demand": len(rows),
                "completed": len(done),
                "fully_observed": comparable,
                "arrival_spread_seconds": spread,
                "trip_duration_spread_seconds": round(max(durations) - min(durations), 3)
                if len(durations) >= 2
                else None,
                "within_60_seconds": spread <= 60 if comparable else None,
                "distinct_assigned_routes": len({tuple(r["route"]) for r in rows}),
            }
        )
    eligible = [g for g in cohorts if g["fully_observed"]]
    errors = [abs(r["original_eta_error"]) for r in records if r["completed"]]
    result = {
        "trips": records,
        "cohorts": cohorts,
        "summary": {
            "requested_trips": len(records),
            "completed_trips": sum(r["completed"] for r in records),
            "comparable_cohorts": len(eligible),
            "incomplete_multi_vehicle_cohorts": sum(
                g["demand"] >= 2 and not g["fully_observed"] for g in cohorts
            ),
            "within_60_cohorts": sum(g["within_60_seconds"] for g in eligible),
            "within_60_rate": round(
                sum(g["within_60_seconds"] for g in eligible) / len(eligible), 4
            )
            if eligible
            else None,
            "arrival_spread_p95_seconds": percentile(
                [g["arrival_spread_seconds"] for g in eligible], 0.95
            ),
            "original_eta_absolute_error_p95_seconds": percentile(errors, 0.95),
        },
    }
    (folder / "journeys.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return result["summary"]
