"""Read-only, source-matched diagnosis of the frozen random-failure comparison."""

import json
import xml.etree.ElementTree as ET
from collections import Counter

from experiments.advance_matrix import ROOT, read
from experiments.hybrid_matrix import OUT as MATRIX
from experiments.peak_storage import atomic_json
from simulation.runner import IMPLEMENTATION_HASH

OUT = ROOT / "results/incident-review"


def analyze(row):
    folder = ROOT / "results" / row["run_id"]
    summary = row["summary"]
    assert summary["implementation_hash"] == IMPLEMENTATION_HASH
    assert summary["completed"] == summary["demand_total"] == 720
    count = summary["demand_total"]
    trips = read(folder / "journeys.json")["trips"]
    assert len(trips) == count and all(t["completed"] for t in trips)
    mean_elapsed = sum(t["actual_arrival"] - t["requested_departure"] for t in trips) / count
    mean_depart = sum(t["actual_departure"] - t["requested_departure"] for t in trips) / count
    mean_stop = summary["flow_metrics"]["completed_mean_physical_stop_seconds"]
    lengths = [
        float(t.attrib["routeLength"])
        for t in ET.parse(folder / "tripinfo.xml").getroot()
        if t.tag == "tripinfo" and t.attrib["id"].startswith("v")
    ]
    assert len(lengths) == count
    checkpoints, sampled = [], Counter()
    times = [400, 600, 900, 1200, 1500]
    previous = None
    for line in (folder / "frames.ndjson").open(encoding="utf-8"):
        frame = json.loads(line)
        if previous is not None:
            dt = frame["time"] - previous["time"]
            commands = {
                c["vehicle_id"]: c
                for j in previous["junctions"]
                for c in j["decision"].get("vehicle_commands", [])
            }
            disabled = {i["vehicle_id"] for i in previous["incidents"] if i["status"] != "cleared"}
            for car in previous["vehicles"]:
                vid = car["id"]
                if not vid.startswith("v") or car["speed"] > 0.1:
                    continue
                if vid in disabled:
                    reason = "broken_vehicle"
                elif vid in previous.get("alignment_guidance", {}):
                    reason = "turn_lane_preparation"
                elif vid in previous.get("merge_guidance", {}):
                    reason = "taper_merge"
                else:
                    reason = commands.get(vid, {}).get("reason", "native_queue_or_unannotated")
                sampled[reason] += dt
        while times and frame["time"] >= times[0]:
            requested_time = times.pop(0)
            checkpoints.append(
                {
                    "requested_time": requested_time,
                    "observed_time": frame["time"],
                    "arrived": frame["arrived"],
                    "active": frame["active"],
                    "pending": frame["pending"],
                }
            )
        previous = frame
    incidents = [
        {
            "id": i["incident_id"],
            "edge": i["edge"],
            "lane": i["lane"],
            "created": i["created_at"],
            "cleared": i["cleared_at"],
            "blocked_lane_seconds": i["cleared_at"] - i["created_at"],
            "rescue_access": i["rescue_access"],
            "local_merged": i["local_merged_vehicles"],
        }
        for i in summary["incident_summary"]["incidents"]
    ]
    clearance = (
        sum(v.get("platoon_clearing_ms", 0) for v in summary["reservation_metrics"].values()) / 1000
    )
    return {
        "mode": row["config"]["mode"],
        "run_id": row["run_id"],
        "vehicles": count,
        "mean_elapsed_s": mean_elapsed,
        "mean_departure_wait_s": mean_depart,
        "mean_physical_stop_s": mean_stop,
        "mean_nonstopped_s": mean_elapsed - mean_depart - mean_stop,
        "mean_actual_route_m": sum(lengths) / count,
        "simulation_end_s": summary["simulation_seconds"],
        "tail_after_demand_end_s": summary["simulation_seconds"] - row["config"]["demand_seconds"],
        "incidents": incidents,
        "last_incident_cleared_s": max(i["cleared"] for i in incidents),
        "checkpoints": checkpoints,
        "sampled_stopped_vehicle_seconds": dict(sampled.most_common()),
        "sampling_note": "Approximate left-sample integration of saved ~5s frames, mutually exclusive status labels; associations, not causal attribution.",
        "platoon_total_clearance_junction_seconds": clearance,
        "formal_physical_stopped_vehicle_seconds": summary["flow_metrics"][
            "physical_stopped_vehicle_seconds"
        ],
    }


def main():
    OUT.mkdir(exist_ok=True)
    study = read(MATRIX / "study.json")
    assert study["status"] == "complete" and study["source_hash"] == IMPLEMENTATION_HASH
    runs = [analyze(r) for r in study["cases"] if r["scenario"] == "random"]
    a, b = (next(r for r in runs if r["mode"] == mode) for mode in ("reservation", "local"))
    difference = {
        k: a[k] - b[k]
        for k in (
            "mean_elapsed_s",
            "mean_departure_wait_s",
            "mean_physical_stop_s",
            "mean_nonstopped_s",
            "mean_actual_route_m",
        )
    }
    assert (
        abs(
            difference["mean_elapsed_s"]
            - sum(
                difference[k]
                for k in ("mean_departure_wait_s", "mean_physical_stop_s", "mean_nonstopped_s")
            )
        )
        < 1e-6
    )
    atomic_json(
        OUT / "analysis.json",
        {
            "status": "passed",
            "source_hash": IMPLEMENTATION_HASH,
            "paired_seeds": 1,
            "incident_seed": 91573,
            "runs": runs,
            "reservation_minus_smart": difference,
            "causal_limit": "Different endogenous eligible-vehicle samples produce different realized incidents. No same-incident counterfactual has been measured.",
        },
    )
    print(
        json.dumps(
            {
                "difference": difference,
                "runs": [
                    {
                        k: r[k]
                        for k in (
                            "mode",
                            "simulation_end_s",
                            "last_incident_cleared_s",
                            "mean_actual_route_m",
                            "sampled_stopped_vehicle_seconds",
                        )
                    }
                    for r in runs
                ],
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
