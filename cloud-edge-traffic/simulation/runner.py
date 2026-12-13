import hashlib
import json
import math
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

import sumolib
import traci

from services.edge.guidance import service_requests
from simulation.incident_policy import prepare_incidents
from simulation.incidents import IncidentManager
from simulation.observations import Observations
from simulation.scenario import JUNCTIONS, build_scenario
from simulation.signals import SignalController

SOURCE_ROOT = Path(__file__).resolve().parents[1]
SOURCE_HASHES = {
    str(p.relative_to(SOURCE_ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
    for part in ("services", "shared", "runtime", "simulation", "web")
    for p in sorted((SOURCE_ROOT / part).rglob("*"))
    if p.suffix in (".py", ".js", ".mjs", ".css", ".html")
}
IMPLEMENTATION_HASH = hashlib.sha256(json.dumps(SOURCE_HASHES, sort_keys=True).encode()).hexdigest()


def post(url, value):
    start = time.perf_counter()
    req = urllib.request.Request(
        url, data=json.dumps(value).encode(), headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=3) as response:
        data = json.load(response)
    return data, (time.perf_counter() - start) * 1000


def quantile(values, p):
    v = sorted(values)
    return round(v[max(0, math.ceil(len(v) * p) - 1)], 3) if v else None


def run(folder, config, edge_urls, on_frame=lambda x: None, cloud_switch=None, resources=dict):
    config = prepare_incidents(config)
    folder = Path(folder)
    metadata = build_scenario(
        folder,
        config["vehicles"],
        config["seed"],
        config["demand_seconds"],
        flow_case=config.get("flow_case", "mixed"),
    )
    (folder / "config.json").write_text(
        json.dumps(
            {
                **config,
                "scenario": metadata,
                "sumo_version": traci.__version__,
                "python": sys.version,
                "source_sha256": SOURCE_HASHES,
                "implementation_hash": IMPLEMENTATION_HASH,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    label = folder.name
    traci.start(
        [
            sumolib.checkBinary("sumo"),
            "-n",
            str(folder / "network.net.xml"),
            "-r",
            str(folder / "demand.rou.xml"),
            "--step-length",
            "1",
            "--lanechange.duration",
            "3",
            "--lanechange-output",
            str(folder / "lanechanges.xml"),
            "--seed",
            str(config["seed"]),
            "--no-step-log",
            "true",
            "--duration-log.disable",
            "true",
            "--time-to-teleport",
            "-1",
            "--collision.check-junctions",
            "true",
            "--collision.action",
            "warn",
            "--tripinfo-output",
            str(folder / "tripinfo.xml"),
            "--tripinfo-output.write-unfinished",
            "true",
            "--log",
            str(folder / "sumo.log"),
        ],
        label=label,
        stdout=None,
    )
    c = traci.getConnection(label)
    observations = Observations(c)
    controllers = {j: SignalController(c, j, metadata) for j in JUNCTIONS}
    latencies = []
    sources = Counter()
    collisions = teleports = arrived = departed = 0
    peak = 0
    start = time.perf_counter()
    outage_active = False
    events = 0
    resource_start = resources()
    resource_peak = {}
    resource_end = {}
    instructions = Counter()
    transitions = Counter()
    previous = {}
    acceleration_violations = 0
    restart_samples = []
    turn_counts = Counter()
    illegal_entries = 0
    controlled = set()
    applied_speeds = {}
    actuator_requests = Counter()
    lateral_samples = []
    clearance_holds = Counter()
    try:
        with (
            (folder / "events.ndjson").open("w", encoding="utf-8") as event_file,
            (folder / "frames.ndjson").open("w", encoding="utf-8") as frame_file,
            (folder / "commands.ndjson").open("w", encoding="utf-8") as command_file,
        ):

            def incident_event(event):
                event_file.write(json.dumps(event, separators=(",", ":")) + "\n")

            incidents = IncidentManager(c, metadata, config, incident_event, observations)
            while (
                c.simulation.getMinExpectedNumber() > 0
                and c.simulation.getTime() < config["max_seconds"]
            ):
                c.simulationStep()
                now = c.simulation.getTime()
                observations.update()
                incidents.update(now)
                if config.get("outage") and cloud_switch:
                    target = 120 <= now < 180
                    if target != outage_active:
                        cloud_switch(not target)
                        outage_active = target
                        event_file.write(
                            json.dumps(
                                {
                                    "time": now,
                                    "event": "cloud_stopped" if target else "cloud_restarted",
                                }
                            )
                            + "\n"
                        )
                ids = list(observations.current)
                passenger_ids = [v for v in ids if v.startswith("v")]
                peak = max(peak, len(passenger_ids))
                arrived += sum(v.startswith("v") for v in c.simulation.getArrivedIDList())
                departed += sum(v.startswith("v") for v in c.simulation.getDepartedIDList())
                for v in passenger_ids:
                    car = observations.current[v]
                    if abs(car["lateral_position"]) > 0.05 and len(lateral_samples) < 100:
                        lateral_samples.append(
                            {
                                "vehicle_id": v,
                                "time": now,
                                "lane": car["lane"],
                                "lateral_position": round(car["lateral_position"], 3),
                                "lateral_speed": round(car["lateral_speed"], 3),
                            }
                        )
                    speed = observations.current[v]["speed"]
                    edge = observations.current[v]["edge"]
                    if v in previous:
                        old = previous[v]
                        if speed - old["speed"] > observations.current[v]["accel"] + 0.001:
                            acceleration_violations += 1
                        if old["speed"] < 0.1 and speed > 0.1 and len(restart_samples) < 100:
                            restart_samples.append(
                                {
                                    "vehicle_id": v,
                                    "time": now,
                                    "before": round(old["speed"], 3),
                                    "after": round(speed, 3),
                                    "accel_limit": observations.current[v]["accel"],
                                }
                            )
                        if not old["edge"].startswith(":") and edge.startswith(":"):
                            movement = metadata["internal_movements"].get(
                                observations.current[v]["lane"]
                            )
                            if movement:
                                transitions[movement["junction"]] += 1
                                turn_counts[movement["turn"]] += 1
                                rule = next(
                                    m
                                    for m in metadata["movements"]
                                    if m["incoming"] == movement["incoming"]
                                    and m["outgoing"] == movement["outgoing"]
                                )
                                if movement["lane"] not in rule["lanes"]:
                                    illegal_entries += 1
                                incident_event(
                                    {
                                        "time": now,
                                        "event": "movement_entered",
                                        "vehicle_id": v,
                                        **movement,
                                    }
                                )
                    previous[v] = {"speed": speed, "edge": edge}
                collisions += c.simulation.getCollidingVehiclesNumber()
                teleports += c.simulation.getStartingTeleportNumber()
                junctions = []
                current_controlled = set()
                for j, controller in controllers.items():
                    report = controller.telemetry(now, observations)
                    report["control"] = config["mode"]
                    report["run_id"] = label
                    report["incidents"] = [
                        i for i in incidents.snapshot() if i["intersection_id"] == j
                    ]
                    if config["mode"] == "fixed":
                        decision = {
                            "phase": controller.phase,
                            "source": "fixed",
                            "vehicle_commands": [],
                            "service_requests": service_requests(report),
                        }
                    else:
                        decision, ms = post(edge_urls[j] + "/traffic", report)
                        latencies.append(ms)
                        sources[decision["source"]] += 1
                    controller.update(
                        now,
                        int(decision["phase"]),
                        config["mode"],
                        decision.get("signal_instruction"),
                        report["internal_vehicles"],
                    )
                    if controller.stage == "all-red" and report["internal_vehicles"]:
                        clearance_holds[j] += 1
                    for command in decision.get("vehicle_commands", []):
                        v = command["vehicle_id"]
                        if v not in passenger_ids or now > command["valid_until"]:
                            continue
                        if incidents.items and any(
                            i["vehicle_id"] == v and i["status"] != "cleared"
                            for i in incidents.items
                        ):
                            continue
                        ceiling = command["speed_ceiling_mps"]
                        if applied_speeds.get(v) != ceiling:
                            c.vehicle.setSpeed(v, ceiling)
                            applied_speeds[v] = ceiling
                            actuator_requests["speed_updated"] += 1
                            applied = "speed_ceiling"
                        else:
                            actuator_requests["speed_retained"] += 1
                            applied = "retained_speed_ceiling"
                        current_controlled.add(v)
                        if (
                            command["target_lane"] != observations.current[v]["lane_index"]
                            and command["distance"] > 30
                        ):
                            c.vehicle.changeLane(v, command["target_lane"], 3)
                            actuator_requests["lane_requested"] += 1
                            applied += "+safe_lane_request"
                        instructions[command["action"]] += 1
                        command_file.write(
                            json.dumps({**command, "applied": applied}, separators=(",", ":"))
                            + "\n"
                        )
                    incidents.dispatch(now, decision.get("service_requests", []))
                    incidents.accept_notices(now, decision.get("route_notices", []))
                    item = {
                        **report,
                        "decision": decision,
                        "phase": controller.phase,
                        "stage": controller.stage,
                        "phase_name": controller.phase_names[controller.phase],
                        "signals": [
                            {
                                "lane": links[0][0],
                                "state": (
                                    controller.states[controller.phase][index]
                                    if controller.stage == "green"
                                    else "y"
                                    if controller.stage == "yellow"
                                    and controller.states[controller.phase][index] == "G"
                                    else "r"
                                ),
                            }
                            for index, links in enumerate(controller.links)
                        ],
                    }
                    junctions.append(item)
                    event_file.write(json.dumps(item, separators=(",", ":")) + "\n")
                    events += 1
                for v in controlled - current_controlled:
                    if v in passenger_ids:
                        c.vehicle.setSpeed(v, -1)
                        applied_speeds.pop(v, None)
                        actuator_requests["speed_released"] += 1
                controlled = current_controlled
                if (
                    int(now) % 5 == 0
                    or now == 1
                    or c.simulation.getMinExpectedNumber() == 0
                    or now >= config["max_seconds"]
                ):
                    vehicles = []
                    for v in ids:
                        x, y = observations.current[v]["position"]
                        vehicles.append(
                            {
                                "id": v,
                                "x": round(x, 1),
                                "y": round(y, 1),
                                "angle": observations.current[v]["angle"],
                                "speed": round(observations.current[v]["speed"], 2),
                                "lane": observations.current[v]["lane"],
                                "type": "tow" if v.startswith("tow-") else "car",
                                "acceleration": round(observations.current[v]["acceleration"], 3),
                            }
                        )
                    resource_current = resources()
                    for name, values in resource_current.items():
                        resource_peak[name] = max(
                            resource_peak.get(name, 0), values.get("rss_mb", 0)
                        )
                    frame = {
                        "run_id": label,
                        "time": now,
                        "mode": config["mode"],
                        "vehicles": vehicles,
                        "active": len(passenger_ids),
                        "departed": departed,
                        "arrived": arrived,
                        "pending": config["vehicles"] - departed,
                        "junctions": junctions,
                        "api_p95_ms": quantile(latencies, 0.95),
                        "collisions": collisions,
                        "cloud_outage": outage_active,
                        "scenario": metadata,
                        "resources": resource_current,
                        "incidents": incidents.snapshot(),
                        "incident_settings": incidents.settings(),
                        "guidance_counts": dict(instructions),
                    }
                    frame_file.write(json.dumps(frame, separators=(",", ":")) + "\n")
                    on_frame(frame)
                if config.get("pace", 0):
                    time.sleep(float(config["pace"]))
            resource_end = resources()
    finally:
        c.close()
        if outage_active and cloud_switch:
            cloud_switch(True)
    trips = [
        v for v in ET.parse(folder / "tripinfo.xml").getroot() if v.get("id", "").startswith("v")
    ]
    completed = [v for v in trips if float(v.get("arrival", "-1")) >= 0]
    waits = [float(v.get("waitingTime", "0")) for v in completed]
    delays = [float(v.get("departDelay", "0")) for v in trips]
    summary = {
        **config,
        "run_id": label,
        "engine": "Eclipse SUMO " + str(traci.__version__),
        "junctions": 4,
        "demand_total": config["vehicles"],
        "departed": departed,
        "completed": len(completed),
        "unfinished": departed - len(completed),
        "not_inserted": config["vehicles"] - departed,
        "peak_active": peak,
        "simulation_seconds": now,
        "wall_seconds": round(time.perf_counter() - start, 3),
        "mean_wait_seconds": round(sum(waits) / len(waits), 3) if waits else None,
        "p95_wait_seconds": quantile(waits, 0.95),
        "mean_depart_delay_seconds": round(sum(delays) / len(delays), 3) if delays else None,
        "api_requests": len(latencies),
        "api_p50_ms": quantile(latencies, 0.5),
        "api_p95_ms": quantile(latencies, 0.95),
        "api_p99_ms": quantile(latencies, 0.99),
        "decision_sources": dict(sources),
        "colliding_vehicle_events": collisions,
        "teleports": teleports,
        "events": events,
        "scope": "mixed 3/2/1-lane junctions, protected turns, edge vehicle guidance, physical tow recovery",
        "scenario_schema": metadata["schema"],
        "implementation_hash": IMPLEMENTATION_HASH,
        "guidance_counts": dict(instructions),
        "actuator_requests": dict(actuator_requests),
        "lateral_samples": lateral_samples,
        "clearance_hold_steps": dict(clearance_holds),
        "incident_summary": incidents.summary(),
        "acceleration_violations": acceleration_violations,
        "restart_samples": restart_samples,
        "junction_entries": dict(transitions),
        "turn_counts": dict(turn_counts),
        "illegal_lane_entries": illegal_entries,
        "resources_start": resource_start,
        "resources_end": resource_end,
        "peak_rss_mb": resource_peak,
    }
    summary["api_requests_per_wall_second"] = round(len(latencies) / summary["wall_seconds"], 3)
    summary["simulation_speed_ratio"] = round(now / summary["wall_seconds"], 3)
    pending_summary = folder / "summary.json.tmp"
    pending_summary.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    pending_summary.replace(folder / "summary.json")
    return summary
