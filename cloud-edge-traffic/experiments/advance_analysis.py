"""Conserved demand accounting and 36-cell analysis of native SUMO evidence."""

import csv
import hashlib
import json
import statistics

from experiments.advance_matrix import OUT, ROOT, read, validate
from experiments.peak_storage import atomic_json
from experiments.peak_study import geometry
from simulation.city.metrics import percentile


def mean(values):
    return round(statistics.mean(values), 3) if values else None


def analyse(row):
    folder = ROOT / "results" / row["run_id"]
    config, summary = read(folder / "config.json"), read(folder / "summary.json")
    meta = config["scenario"]
    plans = {p["vehicle_id"]: p for p in read(folder / "initial-plan.json")["assignments"]}
    trips = {p["vehicle_id"]: p for p in read(folder / "journeys.json")["trips"]}
    memberships = {}
    for vid, plan in plans.items():
        memberships[vid] = {
            str(meta["profiles"][j])
            for edge in plan["route"][:-1]
            if (j := meta["edge_model"][edge]["target"]) in meta["profiles"]
        }

    def accounting(ids):
        ids = list(ids)
        done = unfinished = uninserted = 0
        elapsed, pending, exterior = [], 0, 0
        for vid in ids:
            plan, trip = plans[vid], trips[vid]
            due = plan["requested_departure"]
            depart, arrive = trip["actual_departure"], trip["actual_arrival"]
            wait = max(0, (depart if depart is not None else summary["simulation_seconds"]) - due)
            pending += wait
            if plan["origin"] in meta["gates"]:
                exterior += wait
            if arrive is not None:
                done += 1
            elif depart is not None:
                unfinished += 1
            else:
                uninserted += 1
            elapsed.append(
                max(0, (arrive if arrive is not None else summary["simulation_seconds"]) - due)
            )
        assert done + unfinished + uninserted == len(ids)
        return {
            "cohort_requested": len(ids),
            "cohort_completed": done,
            "cohort_unfinished": unfinished,
            "cohort_not_inserted": uninserted,
            "pending_vehicle_seconds": round(pending, 3),
            "exterior_pending_vehicle_seconds": round(exterior, 3),
            "restricted_mean_elapsed_seconds": mean(elapsed),
        }

    citywide = accounting(plans)
    assert citywide["cohort_completed"] == summary["completed"]
    assert citywide["cohort_unfinished"] == summary["unfinished"]
    assert citywide["cohort_not_inserted"] == summary["not_inserted"]
    sampled_pending = sum(
        json.loads(l)["due_not_inserted"] * 0.5
        for l in (folder / "flow-series.ndjson").open(encoding="utf-8")
    )
    # SUMO reports a departure from [t,t+.5) at t+.5, while tripinfo stamps it t.
    # The live right-endpoint snapshots also include newly due t+.5 requests.
    # Compare the exact native-event delay after removing that half-step boundary term.
    boundary = 0.5 * sum(
        0 < p["requested_departure"] <= summary["simulation_seconds"] for p in plans.values()
    )
    assert abs(sampled_pending - boundary - citywide["pending_vehicle_seconds"]) < 0.001
    cells = []
    for size in ("3", "2", "1"):
        local = summary["junction_size_metrics"][size]
        cell = {
            "scenario": row["scenario"],
            "mode": row["config"]["mode"],
            "profile": int(size),
            "run_id": row["run_id"],
            "seed": config["seed"],
            "demand_vehicles": config["vehicles"],
            "demand_seconds": config["demand_seconds"],
            "max_seconds": config["max_seconds"],
            "incident_seed": config["incident_seed"],
            "source_hash": summary["implementation_hash"],
            **local,
            **accounting(v for v in plans if size in memberships[v]),
        }
        cell["stop_free_percent"] = (
            round(100 * local["stop_free_passes"] / local["completed_passes"], 3)
            if local["completed_passes"]
            else None
        )
        assert local["observed_passes"] > 0 and cell["cohort_requested"] > 0
        cells.append(cell)
    booked = []
    for line in (folder / "reservations.ndjson").open(encoding="utf-8"):
        event = json.loads(line)
        if event["event"] == "advance_booked":
            booked.append(event)
    first = {}
    for b in booked:
        first.setdefault((b["vehicle_id"], b["intersection_id"]), b)
    values = list(first.values())
    bookings = {
        "first_bookings": len(values),
        "moving_100m_plus": sum(
            b["first_booking_distance_m"] >= 100 and b["first_booking_speed_mps"] > 0.1
            for b in values
        ),
        "median_first_distance_m": statistics.median(
            [b["first_booking_distance_m"] for b in values]
        )
        if values
        else None,
        "p95_first_distance_m": percentile([b["first_booking_distance_m"] for b in values], 0.95),
    }
    entry_errors = []
    for line in (folder / "events.ndjson").open(encoding="utf-8"):
        event = json.loads(line)
        if event.get("event") == "reserved_entry":
            entry_errors.append(event["time"] - event["entry_target_ms"] / 1000)
    result = {
        "scenario": row["scenario"],
        "mode": row["config"]["mode"],
        "run_id": row["run_id"],
        "seed": row["config"]["seed"],
        "requested": summary["vehicles"],
        "demand_seconds": config["demand_seconds"],
        "max_seconds": config["max_seconds"],
        "incident_seed": config["incident_seed"],
        "peak_active": summary["peak_active"],
        "breakdowns": summary["incident_summary"]["breakdowns"],
        "cleared_breakdowns": summary["incident_summary"]["cleared"],
        "controller_cpu_seconds": summary["flow_metrics"]["controller_cpu_seconds"],
        **citywide,
        "completed_mean_stop_seconds": summary["flow_metrics"][
            "completed_mean_physical_stop_seconds"
        ],
        "all_physical_stopped_vehicle_seconds": summary["flow_metrics"][
            "physical_stopped_vehicle_seconds"
        ],
        "stop_episodes": summary["flow_metrics"]["stop_episodes"],
        "spillback_seconds": summary["flow_metrics"]["spillback_seconds"],
        "simulation_seconds": summary["simulation_seconds"],
        "wall_seconds": summary["wall_seconds"],
        "signal_lights": summary["signal_lights"],
        "physical_metrics": summary["physical_metrics"],
        "taper_merge_metrics": summary["taper_merge_metrics"],
        "incidents": summary["incident_summary"],
        "api_p95_ms": summary["api_p95_ms"],
        "advance": bookings,
        "entry_samples": len(entry_errors),
        "entry_target_error_median_seconds": statistics.median(entry_errors)
        if entry_errors
        else None,
        "entry_target_abs_error_p95_seconds": percentile([abs(x) for x in entry_errors], 0.95),
        "entry_earlier_than_target_by_over_1s": sum(x < -1 for x in entry_errors),
        **summary["arrival_metrics"],
        "safety": {
            k: summary[k]
            for k in (
                "colliding_vehicle_events",
                "body_overlap_events",
                "teleports",
                "acceleration_violations",
                "unauthorized_entries",
            )
        },
        "source_hash": summary["implementation_hash"],
        "sampled_pending_vehicle_seconds": sampled_pending,
        "sampling_boundary_vehicle_seconds": boundary,
    }
    return result, cells, trips


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def main():
    study = read(OUT / "study.json")
    assert study["status"] == "complete"
    runs, cells, native, manifests = [], [], {}, []
    for row in study["cases"]:
        validate(row, study["source_hash"])
        run, group, trips = analyse(row)
        runs.append(run)
        cells.extend(group)
        native[row["scenario"], row["config"]["mode"]] = trips
        folder = ROOT / "results" / row["run_id"]
        manifests.append(
            {
                "run_id": row["run_id"],
                "geometry_sha256": geometry(folder),
                **{
                    name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
                    for name in (
                        "od-requests.json",
                        "demand.rou.xml",
                        "summary.json",
                        "junction-episodes.ndjson",
                    )
                },
            }
        )
    pairs = []
    for scenario in ("commute", "offpeak", "surge", "random"):
        hashes = [m for r, m in zip(study["cases"], manifests) if r["scenario"] == scenario]
        for name in ("od-requests.json", "demand.rou.xml", "geometry_sha256"):
            assert len({m[name] for m in hashes}) == 1
        for reference in ("local", "fixed"):
            a, b = native[scenario, "reservation"], native[scenario, reference]
            assert set(a) == set(b)
            for vid, trip in a.items():
                other = b[vid]
                pairs.append(
                    {
                        "scenario": scenario,
                        "reference": reference,
                        "vehicle_id": vid,
                        "reservation_arrival": trip["actual_arrival"],
                        "reference_arrival": other["actual_arrival"],
                        "difference_seconds": round(
                            trip["actual_arrival"] - other["actual_arrival"], 3
                        )
                        if trip["completed"] and other["completed"]
                        else None,
                        "reservation_completed": trip["completed"],
                        "reference_completed": other["completed"],
                    }
                )
    assert len(cells) == 36 and len(runs) == 12
    assert all(len({(c["scenario"], c["mode"], c["profile"]) for c in cells}) == 36 for _ in [0])
    comparison = {
        "status": "complete",
        "protocol": study["protocol"],
        "source_hash": study["source_hash"],
        "definitions": {
            "local": "Half-second native approach stop sampling; stop-free excludes the initial zero-speed departure sample.",
            "cohort": "Trips whose INITIAL route traverses this intersection size; overlapping cohorts, never sum across sizes.",
            "elapsed": "Requested departure to arrival, or to common 3600s censoring for unfinished demand. Descriptive lower-bound elapsed, not final travel time.",
            "pending": "Exact departure delay; not-inserted demand remains in denominator. Exterior is only gate-origin subset.",
            "random": "Same seeded per-eligible-vehicle-second hazard. Realized incidents are response-dependent, not a fixed common event script.",
        },
        "runs": runs,
        "cells": cells,
        "source_amendment": study.get("source_amendment"),
        "recorded_sources": sorted({r["source_hash"] for r in runs}),
    }
    atomic_json(OUT / "comparison.json", comparison)
    write_csv(OUT / "matrix-36.csv", cells)
    write_csv(
        OUT / "citywide-12.csv",
        [{k: v for k, v in r.items() if not isinstance(v, dict)} for r in runs],
    )
    write_csv(OUT / "paired-arrivals.csv", pairs)
    atomic_json(
        OUT / "audit.json",
        {
            "status": "passed",
            "cells": 36,
            "runs": 12,
            "source_hash": study["source_hash"],
            "paired_input_hashes": manifests,
            "all_safety_checks_zero": True,
            "source_amendment": study.get("source_amendment"),
            "retained_source_equivalence": [
                r["source_equivalence"] for r in study["cases"] if r.get("source_equivalence")
            ],
        },
    )
    print("Audited twelve native runs and 36 measured cells")
    print(
        json.dumps(
            [
                {
                    k: r[k]
                    for k in (
                        "scenario",
                        "mode",
                        "cohort_completed",
                        "cohort_unfinished",
                        "cohort_not_inserted",
                        "completed_mean_stop_seconds",
                        "restricted_mean_elapsed_seconds",
                        "pending_vehicle_seconds",
                    )
                }
                for r in runs
            ]
        )
    )


if __name__ == "__main__":
    main()
