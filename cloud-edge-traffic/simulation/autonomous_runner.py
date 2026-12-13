"""Signal-free multi-lane SUMO runner: per-vehicle leases and physical acknowledgements."""

import json
import math
import time
import urllib.error
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

import sumolib
import traci

from simulation.city.approach_alignment import ApproachAlignment
from simulation.city.flow_metrics import FlowMetrics
from simulation.city.junction_metrics import JunctionMetrics
from simulation.city.physical import CityPhysical
from simulation.city.session import CitySession
from simulation.city.signal_adapter import NativeSignalAdapter
from simulation.city.taper_merge import TaperMerge
from simulation.incident_policy import prepare_incidents
from simulation.incidents import IncidentManager
from simulation.observations import Observations
from simulation.profiling import StageProfile
from simulation.reservation_adapter import ReservationAdapter
from simulation.reservation_geometry import build_topologies, overlaps, rectangle
from simulation.runner import IMPLEMENTATION_HASH, SOURCE_HASHES, post, quantile
from simulation.scenario import build_scenario


def run(folder, config, edge_urls, on_frame=lambda x: None, cloud_switch=None, resources=dict):
    total_start = time.perf_counter()
    profile = StageProfile()
    config = prepare_incidents(config)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    city = CitySession(folder, config, edge_urls) if config.get("network") == "city24" else None
    signal_control = bool(city and config["mode"] != "reservation")
    meta = (
        city.prepare()
        if city
        else build_scenario(
            folder,
            config["vehicles"],
            config["seed"],
            config["demand_seconds"],
            signal_free=True,
            flow_case=config.get("flow_case", "mixed"),
        )
    )
    meta["step_seconds"] = 0.5
    meta["safety_profile"] = config.get("safety_profile", "merge_safe") if city else "v5"
    meta["lane_recovery"] = config.get("lane_recovery", "off") if city else "off"
    meta["reservation_policy"] = config.get("reservation_policy", "legacy") if city else "legacy"
    topologies = build_topologies(folder / "network.net.xml", meta)
    if city:
        # Identical conflict-zone speed for all new paired control methods.
        for topology in topologies.values():
            for movement in topology["movements"].values():
                movement["speed_limit"] = min(5.0, movement["speed_limit"])
        meta["junction_speed_cap_mps"] = 5.0
        city.configure(topologies)
    (folder / "config.json").write_text(
        json.dumps(
            {
                **config,
                "scenario": meta,
                "reservation_topologies": topologies,
                "source_sha256": SOURCE_HASHES,
                "implementation_hash": IMPLEMENTATION_HASH,
                "sumo_version": traci.__version__,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    traci.start(
        [
            sumolib.checkBinary("sumo"),
            "-n",
            str(folder / "network.net.xml"),
            "-r",
            str(folder / "demand.rou.xml"),
            "--step-length",
            ".5",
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
            "--device.emissions.probability",
            "1",
            "--log",
            str(folder / "sumo.log"),
        ],
        label=folder.name,
    )
    c = traci.getConnection(folder.name)
    obs = Observations(c)
    if signal_control:
        assert len(c.trafficlight.getIDList()) == 24
    else:
        assert not c.trafficlight.getIDList(), (
            "Signal-free scenario unexpectedly contains traffic lights"
        )
    # Match the reservation control-zone speed in the native signal baselines.
    if city:
        for lane in meta["lane_shapes"]:
            if lane["edge"].startswith(":J"):
                c.lane.setMaxSpeed(lane["id"], 5.0)
    flow = FlowMetrics(folder, meta, config) if city else None
    if flow:
        flow.assignments = city.assignments
    junction_metrics = JunctionMetrics(folder, meta) if city else None
    start = time.perf_counter()
    arrived = departed = peak = collisions = teleports = accel_bad = body_bad = 0
    latencies = []
    sources = Counter()
    actions = Counter()
    turns = Counter()
    entries = Counter()
    previous = {}
    restart = []
    lateral = []
    resource_peak = {}
    outage = False
    now = 0
    resource_start = resources()
    if city:
        city.sample_cloud_cpu()
    resource_end = {}
    with (
        (folder / "events.ndjson").open("w", encoding="utf-8") as ef,
        (folder / "frames.ndjson").open("w", encoding="utf-8") as ff,
        (folder / "commands.ndjson").open("w", encoding="utf-8") as cf,
        (folder / "reservations.ndjson").open("w", encoding="utf-8") as rf,
        (folder / "motion.ndjson").open("w", encoding="utf-8") as mf,
    ):

        def emit(e):
            ef.write(json.dumps(e, separators=(",", ":")) + "\n")

        try:
            keepers = {
                j: (
                    NativeSignalAdapter(c, j, meta, t, obs, emit, config["mode"])
                    if signal_control
                    else ReservationAdapter(c, j, meta, t, obs, emit)
                )
                for j, t in topologies.items()
            }
        except Exception:
            c.close()
            if city:
                city.close()
            raise

        physical = CityPhysical(meta, emit) if city else None
        taper_merge = (
            TaperMerge(c, meta, emit, physical.can_change_lane)
            if city and meta["safety_profile"] == "merge_safe"
            else None
        )
        alignment = (
            ApproachAlignment(c, meta, emit, physical.can_change_lane)
            if city
            and config.get("approach_alignment", True)
            and meta["safety_profile"] == "merge_safe"
            else None
        )

        def before_fault(vid):
            if alignment:
                alignment.before_fault(vid)
            if taper_merge:
                taper_merge.before_fault(vid)
                physical.protected.discard(vid)
            for k in keepers.values():
                k.remove_gate(vid)

        incidents = IncidentManager(c, meta, config, emit, obs, before_fault)
        command_cache = {}
        via_map = {
            lane: (j, key)
            for j, t in topologies.items()
            for key, row in t["movements"].items()
            for lane in row["internal_lanes"]
        }
        try:
            while (
                c.simulation.getMinExpectedNumber() > 0
                and c.simulation.getTime() < config["max_seconds"]
            ):
                with profile.measure("sumo_step"):
                    c.simulationStep()
                now = c.simulation.getTime()
                with profile.measure("observations"):
                    obs.update()
                    if physical:
                        physical.annotate_admission(obs.current)
                with profile.measure("incidents"):
                    incidents.update(now)
                if config.get("outage") and cloud_switch:
                    target = 120 <= now < 180
                    if target != outage:
                        cloud_switch(not target)
                        outage = target
                        emit(
                            {"time": now, "event": "cloud_stopped" if target else "cloud_restarted"}
                        )
                if city:
                    with profile.measure("city_update"):
                        city.update(now, c, obs, keepers, incidents, emit)
                    with profile.measure("physical_checks"):
                        physical.update(now, obs)
                alignment_caps = (
                    alignment.update(now, obs, incidents.snapshot()) if alignment else {}
                )
                ids = list(obs.current)
                passengers = [v for v in ids if v.startswith("v")]
                arrived += sum(v.startswith("v") for v in c.simulation.getArrivedIDList())
                departed += sum(v.startswith("v") for v in c.simulation.getDepartedIDList())
                peak = max(peak, len(passengers))
                if flow:
                    flow.update(now, obs, departed, arrived, city.operating_mode, city.metrics)
                    junction_metrics.update(now, obs)
                collisions += c.simulation.getCollidingVehiclesNumber()
                teleports += c.simulation.getStartingTeleportNumber()
                bodies = {j: [] for j in keepers}
                for vid, car in obs.current.items():
                    old = previous.get(vid)
                    if old:
                        if car["speed"] - old["speed"] > car["accel"] * 0.5 + 0.001:
                            accel_bad += 1
                        if old["speed"] < 0.1 and car["speed"] > 0.1 and len(restart) < 300:
                            restart.append(
                                {
                                    "vehicle_id": vid,
                                    "time": now,
                                    "before": round(old["speed"], 3),
                                    "after": round(car["speed"], 3),
                                    "dt_seconds": 0.5,
                                    "accel_limit": car["accel"],
                                }
                            )
                    if abs(car["lateral_position"]) > 0.05 and len(lateral) < 100:
                        lateral.append(
                            {
                                "vehicle_id": vid,
                                "time": now,
                                "lateral_position": round(car["lateral_position"], 3),
                                "lateral_speed": round(car["lateral_speed"], 3),
                            }
                        )
                    if car["lane"] in via_map:
                        j, key = via_map[car["lane"]]
                        if old and not old["edge"].startswith(":" + j + "_"):
                            keepers[j].check_entry(now, vid, key)
                            turns[topologies[j]["movements"][key]["turn"]] += 1
                            entries[j] += 1
                        bodies[j].append(
                            (
                                vid,
                                rectangle(
                                    car["position"],
                                    math.radians(90 - car["angle"]),
                                    length=car["length"],
                                    half_width=car["width"] / 2,
                                ),
                            )
                        )
                    previous[vid] = {"speed": car["speed"], "edge": car["edge"]}
                    if vid.startswith(("v00000", "tow-")) or any(
                        i["vehicle_id"] == vid for i in incidents.items
                    ):
                        mf.write(
                            json.dumps(
                                {
                                    "time": now,
                                    "vehicle_id": vid,
                                    "speed": car["speed"],
                                    "acceleration": car["acceleration"],
                                    "lane": car["lane"],
                                    "position": car["position"],
                                    "lateral_position": car["lateral_position"],
                                }
                            )
                            + "\n"
                        )
                for cars in bodies.values():
                    for i, (va, a) in enumerate(cars):
                        for vb, b in cars[i + 1 :]:
                            if overlaps(a, b):
                                body_bad += 1
                                raise RuntimeError(f"Physical body overlap: {va}, {vb}")
                junctions = []
                city_reports = (
                    [k.report(now, folder.name, incidents.snapshot()) for k in keepers.values()]
                    if city
                    else None
                )
                if city:
                    blocked_by_pose = physical.clearance_caps(obs.current)
                    for report in city_reports:
                        for car in report["approaching"]:
                            car["local_clearance_ready"] = car["vehicle_id"] not in blocked_by_pose
                with profile.measure("region_control"):
                    city_decisions = city.decide(now, city_reports) if city else None
                reports_by_j = {r["intersection_id"]: r for r in city_reports} if city else {}
                for j, k in keepers.items():
                    report = (
                        reports_by_j[j]
                        if city
                        else k.report(now, folder.name, incidents.snapshot())
                    )
                    if city:
                        decision = city_decisions[j]
                    elif (
                        not report["approaching"]
                        and not report["progress"]
                        and not k.last.get("slots")
                        and now % 5 != 0
                    ):
                        decision = {
                            "kind": "reservation",
                            "source": "idle-no-request",
                            "vehicle_commands": [],
                            "slots": [],
                            "service_requests": [],
                            "route_notices": [],
                            "metrics": k.last.get("metrics", {}),
                        }
                    else:
                        try:
                            decision, ms = post(edge_urls[j] + "/traffic", report)
                            latencies.append(ms)
                        except urllib.error.HTTPError as exc:
                            raise RuntimeError(
                                "Reservation service rejected telemetry: " + exc.read().decode()
                            ) from exc
                        except OSError:
                            decision = {
                                "kind": "reservation",
                                "source": "edge-unreachable-safe-hold",
                                "vehicle_commands": [],
                                "slots": [
                                    dict(t)
                                    for t in k.leases.values()
                                    if t.get("physical_state") != "cleared"
                                ],
                                "service_requests": [],
                                "route_notices": [],
                                "metrics": {},
                            }
                    sources[decision["source"]] += 1
                    if signal_control:
                        k.apply_decision(now, decision)
                    else:
                        k.apply(now, decision)
                    for cmd in decision["vehicle_commands"]:
                        actions[cmd["action"]] += 1
                        signature = (
                            cmd["action"],
                            cmd["speed_ceiling_mps"],
                            cmd.get("target_lane"),
                            (cmd.get("reservation") or {}).get("ticket_id"),
                        )
                        if (
                            not city
                            or command_cache.get(cmd["vehicle_id"]) != signature
                            or now % 5 == 0
                        ):
                            cf.write(json.dumps(cmd, separators=(",", ":")) + "\n")
                            command_cache[cmd["vehicle_id"]] = signature
                    for change in decision.get("changes", []):
                        rf.write(
                            json.dumps({"intersection_id": j, **change}, separators=(",", ":"))
                            + "\n"
                        )
                    incidents.dispatch(now, decision["service_requests"])
                    incidents.accept_notices(now, decision["route_notices"])
                    record = {
                        key: value
                        for key, value in report.items()
                        if key not in ("reservation_topology", "progress")
                    }
                    record.update(
                        decision=decision,
                        stage=k.stage if signal_control else "reservation",
                        phase_name=k.phase_names[k.phase]
                        if signal_control
                        else "逐車預約 · 無號誌",
                    )
                    junctions.append(record)
                    if city:
                        emit(
                            {
                                **{
                                    key: value
                                    for key, value in record.items()
                                    if key != "approaching"
                                },
                                "decision": {
                                    **decision,
                                    "vehicle_commands": [
                                        cmd
                                        for cmd in decision["vehicle_commands"]
                                        if cmd["action"] == "ENTER"
                                    ],
                                },
                            }
                        )
                    else:
                        emit(record)
                if physical:
                    if taper_merge:
                        physical.merge_caps = taper_merge.update(
                            now,
                            obs,
                            {
                                i["vehicle_id"]
                                for i in incidents.snapshot()
                                if i["status"] != "cleared"
                            },
                        )
                    for vid, cap in alignment_caps.items():
                        physical.merge_caps[vid] = min(physical.merge_caps.get(vid, cap), cap)
                    physical.protect(now, obs, keepers)
                if (
                    now % 5 == 0
                    or now == 0.5
                    or c.simulation.getMinExpectedNumber() == 0
                    or now >= config["max_seconds"]
                ):
                    current_resources = resources()
                    for name, value in current_resources.items():
                        resource_peak[name] = max(
                            resource_peak.get(name, 0), value.get("rss_mb", 0)
                        )
                    vehicles = [
                        {
                            "id": v,
                            "x": round(car["position"][0], 2),
                            "y": round(car["position"][1], 2),
                            "angle": car["angle"],
                            "speed": round(car["speed"], 3),
                            "lane": car["lane"],
                            "type": "tow" if v.startswith("tow-") else "car",
                            "acceleration": round(car["acceleration"], 3),
                            **({"route": list(car["route"][car["route_index"] :])} if city else {}),
                        }
                        for v, car in obs.current.items()
                    ]
                    frame = {
                        "run_id": folder.name,
                        "time": now,
                        "mode": config["mode"],
                        "vehicles": vehicles,
                        "active": len(passengers),
                        "departed": departed,
                        "arrived": arrived,
                        "pending": config["vehicles"] - departed,
                        "junctions": junctions,
                        "api_p95_ms": quantile(city.latencies if city else latencies, 0.95),
                        "collisions": collisions,
                        "cloud_outage": outage,
                        "scenario": meta,
                        "resources": current_resources,
                        "incidents": incidents.snapshot(),
                        "incident_settings": incidents.settings(),
                        "guidance_counts": dict(actions),
                        "city": city.frame() if city else None,
                        "flow": flow.latest if flow else None,
                        "merge_guidance": taper_merge.snapshot() if taper_merge else {},
                        "alignment_guidance": alignment.snapshot() if alignment else {},
                    }
                    ff.write(
                        json.dumps(
                            {k: v for k, v in frame.items() if not city or k != "scenario"},
                            separators=(",", ":"),
                        )
                        + "\n"
                    )
                    on_frame(frame)
                if config.get("pace"):
                    time.sleep(config["pace"])
            resource_end = resources()
            if city:
                city.sample_cloud_cpu()
        finally:
            c.close()
            if outage and cloud_switch:
                cloud_switch(True)
            if city:
                city.close()
    trips = [
        v for v in ET.parse(folder / "tripinfo.xml").getroot() if v.get("id", "").startswith("v")
    ]
    done = [v for v in trips if float(v.get("arrival", "-1")) >= 0]
    waits = [float(v.get("waitingTime", "0")) for v in done]
    wall = round(time.perf_counter() - start, 3)
    summary = {
        **config,
        "run_id": folder.name,
        "engine": "Eclipse SUMO " + str(traci.__version__),
        "scenario_schema": meta["schema"],
        "implementation_hash": IMPLEMENTATION_HASH,
        "junctions": len(meta["junctions"]),
        "signal_lights": 24 if signal_control else 0,
        "demand_total": config["vehicles"],
        "departed": departed,
        "completed": len(done),
        "unfinished": departed - len(done),
        "not_inserted": config["vehicles"] - departed,
        "peak_active": peak,
        "simulation_seconds": now,
        "wall_seconds": wall,
        "setup_seconds": round(start - total_start, 6),
        "total_wall_seconds": round(time.perf_counter() - total_start, 6),
        "stage_profile": profile.summary(wall),
        "simulation_speed_ratio": round(now / wall, 3),
        "mean_wait_seconds": round(sum(waits) / len(waits), 3) if waits else None,
        "p95_wait_seconds": quantile(waits, 0.95),
        "mean_depart_delay_seconds": round(
            sum(float(t.get("departDelay", "0")) for t in trips) / len(trips), 3
        )
        if trips
        else None,
        "api_requests": len(city.latencies if city else latencies),
        "api_p50_ms": quantile(city.latencies if city else latencies, 0.5),
        "api_p95_ms": quantile(city.latencies if city else latencies, 0.95),
        "api_p99_ms": quantile(city.latencies if city else latencies, 0.99),
        "decision_sources": dict(sources),
        "guidance_counts": dict(actions),
        "colliding_vehicle_events": collisions,
        "body_overlap_events": body_bad,
        "teleports": teleports,
        "acceleration_violations": accel_bad,
        "unauthorized_entries": sum(k.metrics["unauthorized_entries"] for k in keepers.values()),
        "junction_entries": dict(entries),
        "turn_counts": dict(turns),
        "restart_samples": restart,
        "lateral_samples": lateral,
        "incident_summary": incidents.summary(),
        "reservation_metrics": {
            j: k.last.get("metrics", {}) if signal_control else dict(k.controller_metrics)
            for j, k in keepers.items()
        },
        "lane_route_recoveries": sum(k.metrics["lane_route_recoveries"] for k in keepers.values()),
        "resources_start": resource_start,
        "resources_end": resource_end,
        "peak_rss_mb": resource_peak,
        "scope": "native protected traffic signals"
        if signal_control
        else "signal-free per-vehicle reservations; physical gates, occupancy acknowledgements and safe acceleration retained",
    }
    if city:
        summary["junction_size_metrics"] = junction_metrics.finish(now)
        summary.update(city.finish(trips))
        summary["physical_metrics"] = dict(physical.metrics)
        summary["taper_merge_metrics"] = dict(taper_merge.metrics) if taper_merge else {}
        summary["approach_alignment_metrics"] = dict(alignment.metrics) if alignment else {}
        summary["flow_metrics"] = flow.finish(
            trips, now, city.metrics["controller_cpu_microseconds"]
        )
        names = ("cloud", "RA", "RB", "RC", "RD")
        deltas = {
            name: max(
                0,
                resource_end.get(name, {}).get("cpu_seconds", 0)
                - resource_start.get(name, {}).get("cpu_seconds", 0),
            )
            for name in names
        }
        summary["flow_metrics"]["service_cpu_seconds"] = deltas
        cloud_cpu = summary["actual_cloud_cpu_delta_seconds"]
        summary["flow_metrics"]["service_cpu_seconds"]["cloud"] = cloud_cpu
        summary["flow_metrics"]["all_control_services_cpu_seconds"] = (
            round(sum(v for k, v in deltas.items() if k != "cloud") + cloud_cpu, 4)
            if cloud_cpu is not None
            else None
        )
        summary["flow_metrics"]["measurement_note"] = (
            "Service CPU is start/end process CPU; per-call CPU uses OS clock granularity. Energy in joules is not measured."
        )
    tmp = folder / "summary.json.tmp"
    tmp.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(folder / "summary.json")
    return summary
