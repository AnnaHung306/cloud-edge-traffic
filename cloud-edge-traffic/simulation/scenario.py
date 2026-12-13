"""Mixed-size junctions with explicit lane-to-lane turning permissions."""

import math
import random
import subprocess
import xml.etree.ElementTree as ET
from itertools import pairwise
from pathlib import Path

import sumolib

from simulation.environment import prepare_sumo_environment

JUNCTIONS = {"J1": (300, 300), "J2": (700, 300), "J3": (300, 700), "J4": (700, 700)}
PROFILES = {"J1": 3, "J2": 2, "J3": 1, "J4": 3}
POINTS = {
    **JUNCTIONS,
    "W1": (0, 300),
    "W2": (0, 700),
    "E1": (1000, 300),
    "E2": (1000, 700),
    "S1": (300, 0),
    "S2": (700, 0),
    "N1": (300, 1000),
    "N2": (700, 1000),
}
PAIRS = [
    ("W1", "J1"),
    ("J1", "J2"),
    ("J2", "E1"),
    ("W2", "J3"),
    ("J3", "J4"),
    ("J4", "E2"),
    ("S1", "J1"),
    ("J1", "J3"),
    ("J3", "N1"),
    ("S2", "J2"),
    ("J2", "J4"),
    ("J4", "N2"),
]


def write_xml(path, root):
    ET.indent(root)
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def allowed_lanes(count, turn):
    # SUMO lane 0 is the rightmost lane in right-hand traffic.
    return {
        1: {"s": [0], "l": [0], "r": [0]},
        2: {"s": [0, 1], "l": [1], "r": [0]},
        3: {"s": [0, 1], "l": [2], "r": [0]},
    }[count][turn]


def turn_direction(a, junction, b):
    dx, dy = junction[0] - a[0], junction[1] - a[1]
    vx, vy = b[0] - junction[0], b[1] - junction[1]
    cross = dx * vy - dy * vx
    return "s" if cross == 0 else "l" if cross > 0 else "r"


def build_scenario(
    folder: Path, vehicles=1000, seed=42, demand_seconds=600, signal_free=False, flow_case="mixed"
):
    prepare_sumo_environment()
    folder.mkdir(parents=True, exist_ok=True)
    points = dict(POINTS)
    roads = []
    graph = {p: [] for p in POINTS}
    for a, b in PAIRS:
        graph[a].append(b)
        graph[b].append(a)
        if a in JUNCTIONS and b in JUNCTIONS:
            mid = f"M{a[1:]}{b[1:]}"
            points[mid] = tuple((x + y) / 2 for x, y in zip(POINTS[a], POINTS[b]))
            for src, dst in ((a, b), (b, a)):
                roads.extend(
                    [
                        {
                            "id": f"{src}_{mid}",
                            "source": src,
                            "target": mid,
                            "lanes": PROFILES[src],
                            "next_junction": dst,
                        },
                        {
                            "id": f"{mid}_{dst}",
                            "source": mid,
                            "target": dst,
                            "lanes": PROFILES[dst],
                            "next_junction": dst,
                        },
                    ]
                )
        else:
            count = PROFILES.get(a, PROFILES.get(b))
            for src, dst in ((a, b), (b, a)):
                roads.append(
                    {
                        "id": f"{src}_{dst}",
                        "source": src,
                        "target": dst,
                        "lanes": count,
                        "next_junction": dst if dst in JUNCTIONS else None,
                    }
                )
    nodes, edges, connections = ET.Element("nodes"), ET.Element("edges"), ET.Element("connections")
    for name, (x, y) in points.items():
        ET.SubElement(
            nodes,
            "node",
            id=name,
            x=str(x),
            y=str(y),
            type="traffic_light" if name in JUNCTIONS and not signal_free else "priority",
        )
    for road in roads:
        ET.SubElement(
            edges,
            "edge",
            {
                "id": road["id"],
                "from": road["source"],
                "to": road["target"],
                "numLanes": str(road["lanes"]),
                "speed": str({1: 8.33, 2: 11.11, 3: 13.89}[road["lanes"]]),
                "width": "3.2",
            },
        )
    movements = []
    for j in JUNCTIONS:
        for inc in [e for e in roads if e["target"] == j]:
            for out in [e for e in roads if e["source"] == j and e["target"] != inc["source"]]:
                turn = turn_direction(points[inc["source"]], points[j], points[out["target"]])
                lanes = allowed_lanes(PROFILES[j], turn)
                for lane in lanes:
                    target_lane = 0 if turn == "r" else out["lanes"] - 1 if turn == "l" else lane
                    ET.SubElement(
                        connections,
                        "connection",
                        {
                            "from": inc["id"],
                            "to": out["id"],
                            "fromLane": str(lane),
                            "toLane": str(target_lane),
                        },
                    )
                movements.append(
                    {
                        "junction": j,
                        "incoming": inc["id"],
                        "outgoing": out["id"],
                        "turn": turn,
                        "lanes": lanes,
                    }
                )
    for name, root in (
        ("nodes.nod.xml", nodes),
        ("edges.edg.xml", edges),
        ("connections.con.xml", connections),
    ):
        write_xml(folder / name, root)
    result = subprocess.run(
        [
            sumolib.checkBinary("netconvert"),
            "--node-files",
            str(folder / "nodes.nod.xml"),
            "--edge-files",
            str(folder / "edges.edg.xml"),
            "--connection-files",
            str(folder / "connections.con.xml"),
            "--output-file",
            str(folder / "network.net.xml"),
            "--no-turnarounds",
            "true",
            "--junctions.corner-detail",
            "5",
            "--junctions.internal-link-detail",
            "10",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    (folder / "netconvert.log").write_text(result.stdout + result.stderr, encoding="utf-8")
    if result.returncode:
        raise RuntimeError(result.stderr)
    net = sumolib.net.readNet(str(folder / "network.net.xml"), withInternal=True)
    internal_movements = {
        link.get("via"): {
            "junction": next(e["target"] for e in roads if e["id"] == link.get("from")),
            "incoming": link.get("from"),
            "outgoing": link.get("to"),
            "lane": int(link.get("fromLane")),
            "turn": link.get("dir"),
        }
        for link in ET.parse(folder / "network.net.xml").getroot().findall("connection")
        if link.get("from") in {e["id"] for e in roads if e["target"] in JUNCTIONS}
        and link.get("via")
    }
    lane_shapes = [
        {
            "id": lane.getID(),
            "edge": edge.getID(),
            "width": lane.getWidth(),
            "shape": lane.getShape(),
        }
        for edge in net.getEdges(withInternal=True)
        for lane in edge.getLanes()
    ]

    def edge_path(path):
        result = []
        for a, b in pairwise(path):
            direct = next((e["id"] for e in roads if e["source"] == a and e["target"] == b), None)
            if direct:
                result.append(direct)
            else:
                mid = next(
                    e["target"] for e in roads if e["source"] == a and e["next_junction"] == b
                )
                result.extend([f"{a}_{mid}", f"{mid}_{b}"])
        return result

    paths = []
    boundary = [p for p in POINTS if p not in JUNCTIONS]

    def visit(path):
        node = path[-1]
        if node in boundary and len(path) > 1:
            paths.append(path)
            return
        for nxt in graph[node]:
            if nxt not in path:
                visit([*path, nxt])

    for source in boundary:
        visit([source])
    routes = ET.Element("routes")
    ET.SubElement(
        routes,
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
    )
    ET.SubElement(
        routes,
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
    for i, path in enumerate(paths):
        ET.SubElement(routes, "route", id=f"r{i}", edges=" ".join(edge_path(path)))
    if flow_case != "mixed":
        probes = (
            [("W1", "J1", "S1"), ("S1", "J1", "J2", "E1")]
            if flow_case == "parallel_right"
            else [("W1", "J1", "J2", "E1"), ("S1", "J1", "J3", "N1")]
        )
        for i, path in enumerate(probes):
            ET.SubElement(routes, "route", id=f"probe{i}", edges=" ".join(edge_path(path)))
    rng = random.Random(seed)
    demand = []
    weights = [
        (4 if p[0] in ("W1", "E1", "S1", "N2") else 1) * (2 if len(p) > 4 else 1) for p in paths
    ]
    for i in range(vehicles):
        depart = rng.uniform(0, demand_seconds)
        if flow_case != "mixed":
            depart = (i // 2) * demand_seconds / max(1, math.ceil(vehicles / 2))
        route = rng.choices(range(len(paths)), weights=weights)[0]
        demand.append((round(depart, 2), i, route))
    for depart, i, route in sorted(demand):
        ET.SubElement(
            routes,
            "vehicle",
            id=f"v{i:06d}",
            type="car",
            route=f"r{route}" if flow_case == "mixed" else f"probe{i % 2}",
            depart=str(depart),
            departLane="best",
            departSpeed="0",
        )
    write_xml(folder / "demand.rou.xml", routes)
    return {
        "schema": "signal-free-reservation-v1" if signal_free else "mixed-turns-v3",
        "vehicles": vehicles,
        "seed": seed,
        "demand_seconds": demand_seconds,
        "junctions": JUNCTIONS,
        "profiles": PROFILES,
        "points": points,
        "edges": roads,
        "lane_shapes": lane_shapes,
        "internal_movements": internal_movements,
        "movements": movements,
        "route_count": len(paths),
        "car_accel": 1.8,
        "car_decel": 4.0,
        "step_seconds": 1,
        "lanechange_seconds": 3,
        "signal_free": signal_free,
        "flow_case": flow_case,
    }
