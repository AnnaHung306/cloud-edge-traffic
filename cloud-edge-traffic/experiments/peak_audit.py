"""Independently join native trips, full-step stops, geometry and deployed decisions."""

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from itertools import pairwise
from pathlib import Path

from experiments.audit_city import audit as audit_reservations
from experiments.peak_study import geometry, validate
from experiments.peak_worker_evidence import worker_plan_evidence

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/peak"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def arrivals(row):
    return {
        t["vehicle_id"]: t["actual_arrival"]
        for t in read(ROOT / "results" / row["run_id"] / "journeys.json")["trips"]
    }


def canonical(value, run_id):
    return (
        json.dumps(value, sort_keys=True, separators=(",", ":")).replace(run_id, "<run>").encode()
    )


def map_digest(values):
    return hashlib.sha256(
        json.dumps(sorted(values.items()), separators=(",", ":")).encode()
    ).hexdigest()


def decisions(row, metadata=False):
    raw = {}
    latencies, endpoints = [], set()
    with (ROOT / "results" / row["run_id"] / "coordination.ndjson").open(encoding="utf-8") as file:
        for line in file:
            event = json.loads(line)
            if event.get("event") == "control_http":
                assert not event["failed"]
                key = (event["region"], event["time"])
                assert key not in raw
                assert re.fullmatch(r"[0-9a-f]{64}", event["decisions_sha256"])
                raw[key] = event["decisions_sha256"]
                latencies.append(event["duration_ms"])
                endpoints.add(event["endpoint"])
    folder = ROOT / "results" / row["run_id"]
    regions = read(folder / "scenario.json")["regions"]
    result, bucket, time = {}, {}, None

    def flush():
        for region, records in bucket.items():
            key = (region, time)
            assert key in raw and key not in result
            result[key] = hashlib.sha256(canonical(records, row["run_id"])).hexdigest()

    with (folder / "events.ndjson").open(encoding="utf-8") as file:
        for line in file:
            event = json.loads(line)
            if "decision" not in event or "simulation_time" not in event:
                continue
            now = event["simulation_time"]
            if time is not None and now != time:
                flush()
                bucket = {}
            time = now
            j = event["intersection_id"]
            region = regions[j]
            decision = event["decision"]
            if (region, now) in raw and decision["source"] != "idle-energy-saving":
                bucket.setdefault(region, {})[j] = decision
    flush()
    assert set(result) == set(raw), (
        "Every actual HTTP batch needs its persisted decision-state snapshot"
    )
    command_hash, snapshot_hash = hashlib.sha256(), hashlib.sha256()
    commands = snapshots = 0
    with (folder / "commands.ndjson").open(encoding="utf-8") as file:
        for line in file:
            command_hash.update(canonical(json.loads(line), row["run_id"]) + b"\n")
            commands += 1
    with (folder / "frames.ndjson").open(encoding="utf-8") as file:
        for line in file:
            frame = json.loads(line)
            snapshot_hash.update(
                canonical(
                    [
                        frame["time"],
                        {j["intersection_id"]: j["decision"] for j in frame["junctions"]},
                    ],
                    row["run_id"],
                )
                + b"\n"
            )
            snapshots += 1
    if metadata:
        return result, {
            "endpoints": sorted(endpoints),
            "max_response_ms": max(latencies),
            "responses_over_500ms": sum(t > 500 for t in latencies),
            "nominal_control_period_ms": 500,
            "response_count": len(latencies),
            "raw_payload_sequence_sha256": map_digest(raw),
            "normalized_decision_states_sha256": map_digest(result),
            "normalized_vehicle_commands_sha256": command_hash.hexdigest(),
            "normalized_full_snapshots_sha256": snapshot_hash.hexdigest(),
            "saved_vehicle_commands": commands,
            "full_snapshots": snapshots,
            "comparison_scope": "Only run_id is canonicalized. Per-step persisted decision states retain ENTER commands; commands.ndjson records all instruction changes and periodic refreshes; frames retain full decisions at5-second snapshots. Raw HTTP payload hashes are preserved separately.",
        }
    return result


def incident_actions(row):
    s = row["summary"]
    incidents = {i["incident_id"]: i for i in s["incident_summary"]["incidents"]}
    stages, merges, reroutes, holds = defaultdict(list), Counter(), Counter(), Counter()
    order = [
        "breakdown_braking",
        "rescue_requested",
        "tow_dispatched",
        "tow_on_scene",
        "incident_cleared",
    ]
    with (ROOT / "results" / row["run_id"] / "events.ndjson").open(encoding="utf-8") as file:
        for line in file:
            event = json.loads(line)
            kind = event.get("event")
            if kind == "breakdown_braking":
                assert event["trigger"] == "random_probability"
                assert event["incident_seed"] == s["incident_seed"]
            if kind in order:
                stages[event["incident_id"]].append({"event": kind, "time": event["time"]})
            if kind == "merge_completed":
                merges[event["incident_id"]] += 1
            if kind == "global_reroute_applied":
                for incident_id in event.get("incident_ids", []):
                    edge = incidents[incident_id]["edge"]
                    assert edge in event["before"] and edge not in event["after"]
                    reroutes[incident_id] += 1
            if not kind:
                holds.update(event["decision"].get("incident_holds", {}))
    assert len(incidents) == s["incident_summary"]["breakdowns"]
    for identifier, item in incidents.items():
        timeline = stages[identifier]
        assert [e["event"] for e in timeline] == order[: len(timeline)]
        assert all(a["time"] <= b["time"] for a, b in pairwise(timeline))
        assert merges[identifier] == item["local_merged_vehicles"]
        response = s["incident_responses"].get(identifier, {})
        assert reroutes[identifier] == response.get("reroute_changes", 0)
        assert holds[identifier] == response.get("regional_hold_samples", 0)
        if item["status"] == "cleared":
            assert len(timeline) == 5 and item["cleared_at"] - item["on_scene_at"] >= 20
        if item.get("rescue_access") == "park_and_walk" and "crew_departed_at" in item:
            assert (
                abs(
                    item["crew_arrival_at"]
                    - item["crew_departed_at"]
                    - item["crew_walk_distance_m"] / item["crew_walk_speed_mps"]
                )
                < 1e-6
            )
            if "on_scene_at" in item:
                assert item["on_scene_at"] >= item["crew_arrival_at"]
    return {
        "timelines": dict(stages),
        "completed_merges": dict(merges),
        "incident_reroutes": dict(reroutes),
        "regional_holds": dict(holds),
        "remaining": sum(i["status"] != "cleared" for i in incidents.values()),
        "access_modes": dict(
            Counter(i.get("rescue_access", "not_dispatched") for i in incidents.values())
        ),
        "crew_walk_is_timing_model": True,
    }


def audit_one(row):
    validate(row)
    s = row["summary"]
    f = s["flow_metrics"]
    folder = ROOT / "results" / row["run_id"]
    config = read(folder / "config.json")
    native_version = re.search(
        r"Simulation version (\S+) started", (folder / "sumo.log").read_text(encoding="utf-8")
    ).group(1)
    assert native_version == config["sumo_version"]
    assert "could not finish continuous lane change" not in (folder / "sumo.log").read_text(
        encoding="utf-8"
    ), "A continuous lane change was truncated"
    meta = config["scenario"]
    assert len(meta["junctions"]) == 24 and len(meta["tapers"]) == 56
    assert Counter(meta["profiles"].values()) == {3: 4, 2: 12, 1: 8}
    root = ET.parse(folder / "network.net.xml").getroot()
    assert len(root.findall("tlLogic")) == (0 if s["mode"] == "reservation" else 24)
    for j, count in meta["profiles"].items():
        roads = [r for r in meta["edges"] if r["source"] == j or r["target"] == j]
        assert len(roads) == 8
        for road in roads:
            assert len(root.find(f"edge[@id='{road['id']}']").findall("lane")) == count
    native = {
        t.get("id"): t
        for t in ET.parse(folder / "tripinfo.xml").getroot()
        if t.get("id", "").startswith("v")
    }
    journeys = read(folder / "journeys.json")["trips"]
    plans = {t["vehicle_id"]: t for t in read(folder / "initial-plan.json")["assignments"]}
    elapsed = []
    for trip in journeys:
        vid = trip["vehicle_id"]
        plan = plans[vid]
        n = native.get(vid)
        arrival = float(n.get("arrival", -1)) if n is not None else -1
        assert trip["actual_arrival"] == (arrival if arrival >= 0 else None)
        assert trip["first_eta"] == plan["first_eta"]
        assert all(b in meta["edge_model"][a]["next"] for a, b in pairwise(plan["route"]))
        elapsed.append(
            max(
                0,
                (arrival if arrival >= 0 else s["simulation_seconds"])
                - plan["requested_departure"],
            )
        )
    assert (
        abs(sum(elapsed) / len(elapsed) - f["restricted_mean_requested_elapsed_seconds"]) < 0.00051
    )
    fuel = sum(float(t.find("emissions").get("fuel_abs")) for t in native.values()) / 1000
    co2 = sum(float(t.find("emissions").get("CO2_abs")) for t in native.values()) / 1000
    assert abs(fuel - f["modeled_fuel_g"]) < 0.00051
    assert abs(co2 - f["modeled_co2_g"]) < 0.00051
    stop_sum = spillback_sum = 0
    points = 0
    previous = 0
    with (folder / "flow-series.ndjson").open(encoding="utf-8") as file:
        for line in file:
            e = json.loads(line)
            points += 1
            assert e["time"] - previous == 0.5
            previous = e["time"]
            assert e["due_not_inserted"] >= 0 and e["future_demand"] >= 0
            assert e["requested"] - e["departed"] == e["due_not_inserted"]
            assert e["departed"] - e["arrived"] == e["active"]
            stop_sum += e["stopped"] * 0.5
            spillback_sum += bool(e["spillback_corridors"]) * 0.5
    assert points * 0.5 == s["simulation_seconds"]
    assert abs(stop_sum - f["physical_stopped_vehicle_seconds"]) < 1e-6
    assert spillback_sum == f["spillback_seconds"]
    assert f["observed_final"]["due_not_inserted"] == s["not_inserted"]
    start, end = s["actual_cloud_cpu_samples"]
    for name in ("runner", "sumo"):
        assert s["resources_end"][name]["cpu_seconds"] >= s["resources_start"][name]["cpu_seconds"]
    for name in ("RA", "RB", "RC", "RD"):
        before, after = s["resources_start"][name], s["resources_end"][name]
        assert before["pid"] == after["pid"]
        delta = after["cpu_seconds"] - before["cpu_seconds"]
        assert delta >= 0 and abs(delta - f["service_cpu_seconds"][name]) < 1e-9
    assert (
        abs(sum(f["service_cpu_seconds"].values()) - f["all_control_services_cpu_seconds"])
        < 0.000051
    )
    assert (start["pid"], start["started_at"]) == (end["pid"], end["started_at"])
    assert (
        abs(
            end["process_cpu_seconds"]
            - start["process_cpu_seconds"]
            - s["actual_cloud_cpu_delta_seconds"]
        )
        < 1e-9
    )
    if s["planner_location"] == "container":
        assert end["platform"] == "posix"
    events = Counter()
    if s["mode"] == "reservation":
        events = Counter(audit_reservations(row["run_id"])["physical_events"])
    else:
        with (folder / "events.ndjson").open(encoding="utf-8") as file:
            for line in file:
                event = json.loads(line)
                if event.get("event") == "signal_entry":
                    assert event["light"] in "Ggy"
                    events["signal_entry"] += 1
        assert events["signal_entry"] == sum(s["junction_entries"].values())
    control_hashes, control_profile = decisions(row, metadata=True)
    assert len(control_hashes) == s["control_requests"]
    if s["control_location"] == "cloud":
        assert all(
            endpoint == s["cloud_url"] + "/control/batch"
            for endpoint in control_profile["endpoints"]
        )
    else:
        assert all(
            endpoint in [f"http://127.0.0.1:{port}/batch" for port in range(8201, 8205)]
            for endpoint in control_profile["endpoints"]
        )
    result = {
        "run_id": row["run_id"],
        "native_version": native_version,
        "mode": s["mode"],
        "completed": s["completed"],
        "unfinished": s["unfinished"],
        "not_inserted": s["not_inserted"],
        "native_emissions_verified": True,
        "full_step_stop_integral_verified": True,
        "spillback_integral_verified": True,
        "control_http_records": s["control_requests"],
        "actual_cloud_cpu_platform": end["platform"],
        "geometry_sha256": geometry(folder),
        "control_response_profile": control_profile,
        "all_checks_passed": True,
    }
    if s["incident_mode"] == "random":
        result["incident_actions"] = incident_actions(row)
    if s["planner_location"] == "container":
        result["worker_plan"] = worker_plan_evidence(row)
    (folder / "peak-audit.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def main():
    study = read(OUT / "study.json")
    assert study["status"] == "complete" and len(study["cases"]) == 31
    cases = study["cases"]
    results = []
    for row in cases:
        results.append(audit_one(row))
        print("Native audit " + row["run_id"], flush=True)
    assert len({r["geometry_sha256"] for r in results}) == 1
    assert len({r["native_version"] for r in results}) == 1
    source = {r["summary"]["implementation_hash"] for r in cases}
    assert len(source) == 1, "v5 formal study source changed"
    fingerprints = {row["calculation_fingerprint"] for row in cases}
    assert len(fingerprints) == 1
    source_hash = cases[0]["summary"]["implementation_hash"]
    profiles = {r["run_id"]: r["control_response_profile"] for r in results}
    placement = []
    for row in cases:
        if row["group"] not in ("placement", "container", "cloud-eco"):
            continue
        group = "eco" if row["group"] == "cloud-eco" else "commute"
        reference = next(
            r
            for r in cases
            if r["group"] == group
            and r["config"]["mode"] == row["config"]["mode"]
            and r["config"]["seed"] == row["config"]["seed"]
            and r["config"]["scheduling"] == row["config"]["scheduling"]
        )
        same_arrivals = arrivals(row) == arrivals(reference)
        profile, baseline = profiles[row["run_id"]], profiles[reference["run_id"]]
        same_states = (
            profile["normalized_decision_states_sha256"]
            == baseline["normalized_decision_states_sha256"]
        )
        same_commands = (
            profile["normalized_vehicle_commands_sha256"]
            == baseline["normalized_vehicle_commands_sha256"]
        )
        same_snapshots = (
            profile["normalized_full_snapshots_sha256"]
            == baseline["normalized_full_snapshots_sha256"]
        )
        same_decisions = same_states and same_commands and same_snapshots
        # Placement observations remain explicit if deadlines change traffic outcomes.
        placement.append(
            {
                "run_id": row["run_id"],
                "reference": reference["run_id"],
                "same_arrivals": same_arrivals,
                "same_decisions": same_decisions,
                "same_decision_states": same_states,
                "same_vehicle_command_stream": same_commands,
                "same_full_decision_snapshots": same_snapshots,
                "raw_payload_hashes_equal": profile["raw_payload_sequence_sha256"]
                == baseline["raw_payload_sequence_sha256"],
                "cloud_failures": row["summary"]["cloud_failures"],
            }
        )
        if row["summary"]["cloud_failures"] == reference["summary"]["cloud_failures"] == 0:
            assert same_arrivals and same_decisions
    assert any(r["summary"]["flow_metrics"]["spillback_seconds"] > 0 for r in cases), (
        "No genuine spillback demonstrated"
    )
    result = {
        "status": "passed",
        "source_hash": source_hash,
        "source_hashes": sorted(source),
        "calculation_fingerprint": next(iter(fingerprints)),
        "transport_amendment": "v1 payload failure preserved; all v5 formal runs use the corrected16MB ingress, entry buffer, body-sweep admission and current/target-corridor braking",
        "runs": results,
        "placement": placement,
        "remote_cloud_verified": False,
        "total_requested_trips": sum(r["config"]["vehicles"] for r in cases),
        "total_completed_trips": sum(r["summary"]["completed"] for r in cases),
    }
    (OUT / "audit.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        "31-case native geometry, journeys, emissions, stops, spillback and placement audit passed",
        flush=True,
    )


if __name__ == "__main__":
    main()
