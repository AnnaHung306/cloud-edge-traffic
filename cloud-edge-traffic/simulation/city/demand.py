"""Persistent OD requests and real SUMO routes with zero-speed departures."""

import math
import random
import xml.etree.ElementTree as ET

from shared.city_routing import candidates
from simulation.city.demand_profiles import sample
from simulation.scenario import write_xml


def requests(meta, config):
    if config.get("demand_plan") == "arterial_city" and config.get("demand_profile") != "legacy":
        from simulation.city.arterial_demand import requests as arterial_requests

        return arterial_requests(meta, config)
    rng = random.Random(config["seed"])
    places = list(meta["junctions"]) + list(meta["gates"])
    origin, destination = config["origin"], config["destination"]
    trips, cache = [], {}
    for i in range(config["vehicles"]):
        a, b = origin, destination
        profile = config.get("demand_profile", "legacy")
        period, trip_type = "uniform", "selected" if i % 4 == 0 else "mixed"
        if profile != "legacy":
            a, b, depart, period, trip_type = sample(rng, profile, config["demand_seconds"])
        else:
            if config["traffic_pattern"] == "mixed" and i % 4 != 0:
                a, b = rng.sample(places, 2)
            depart = rng.uniform(
                0, 10 if config["traffic_pattern"] == "cohort" else config["demand_seconds"]
            )
        if config.get("coverage_mix", False) and i % 5 == 0:
            pairs = (
                ("J02", "J04"),
                ("J04", "J02"),
                ("J03", "J05"),
                ("J05", "J03"),
                ("J20", "J22"),
                ("J22", "J20"),
                ("J21", "J23"),
                ("J23", "J21"),
            )
            a, b = pairs[(i // 5) % len(pairs)]
            trip_type = "small_junction_coverage"
        depart = 0 if i == 0 and profile == "legacy" else round(depart * 2) / 2
        if (a, b) not in cache:
            cache[a, b] = candidates(meta, a, b)
        trips.append(
            {
                "vehicle_id": f"v{i:06d}",
                "origin": a,
                "destination": b,
                "requested_departure": depart,
                "cohort": f"{a}>{b}:{math.floor(depart / 30)}",
                "candidates": cache[a, b],
                **(
                    {"demand_period": period, "trip_type": trip_type} if profile != "legacy" else {}
                ),
            }
        )
    return trips


def write_demand(folder, assignments, meta):
    root = ET.Element("routes")
    ET.SubElement(
        root,
        "vType",
        id="car",
        vClass="passenger",
        accel="1.8",
        decel="4.0",
        emergencyDecel="8.0",
        sigma="0.1",
        length="5",
        minGap="2.5",
        tau="1.2",
        maxSpeed="13.89",
        lcStrategic="2",
        lcCooperative="1",
        lcSpeedGain="1",
        emissionClass="HBEFA3/PC_G_EU4",
    )
    ET.SubElement(
        root,
        "vType",
        id="tow",
        vClass="delivery",
        accel="1.2",
        decel="3.0",
        length="7",
        minGap="2.5",
        tau="1.5",
        maxSpeed="11.11",
    )
    for trip in sorted(assignments, key=lambda t: (t["requested_departure"], t["vehicle_id"])):
        attributes = {
            "id": trip["vehicle_id"],
            "type": "car",
            "depart": str(trip["requested_departure"]),
            "departLane": "best",
            "departSpeed": "0",
        }
        if trip["origin"] in meta["junctions"]:
            attributes["departPos"] = "15"
        if trip["destination"] in meta["junctions"]:
            attributes["arrivalPos"] = str(
                max(20, meta["edge_model"][trip["route"][-1]]["length"] - 15)
            )
        vehicle = ET.SubElement(root, "vehicle", attributes)
        ET.SubElement(vehicle, "route", edges=" ".join(trip["route"]))
    write_xml(folder / "demand.rou.xml", root)
