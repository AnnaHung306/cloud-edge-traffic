"""Canonical SUMO city: 24 four-way junctions, real tapers and eight city gates."""

import json
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import sumolib

from simulation.environment import prepare_sumo_environment
from simulation.scenario import allowed_lanes, turn_direction, write_xml

REGIONS = ("RA", "RB", "RC", "RD")


def catalogue():
    points, profiles, regions = {}, {}, {}
    for r in range(4):
        for c in range(6):
            j = f"J{r * 6 + c + 1:02}"
            points[j] = (300 + c * 400, 1500 - r * 400)
            profiles[j] = (
                3 if r in (1, 2) and c in (1, 4) else 2 if r in (1, 2) or c in (1, 4) else 1
            )
            regions[j] = REGIONS[(2 if r >= 2 else 0) + (1 if c >= 3 else 0)]
    junctions = dict(points)
    pairs = []
    for r in range(4):
        for c in range(6):
            j = f"J{r * 6 + c + 1:02}"
            if c < 5:
                pairs.append((j, f"J{r * 6 + c + 2:02}"))
            if r < 3:
                pairs.append((j, f"J{(r + 1) * 6 + c + 1:02}"))
    gates = {
        "N1": "J02",
        "N2": "J05",
        "S1": "J20",
        "S2": "J23",
        "W1": "J07",
        "W2": "J13",
        "E1": "J12",
        "E2": "J18",
    }
    for j, (x, y) in junctions.items():
        for direction, dx, dy, missing in (
            ("W", -300, 0, x == 300),
            ("E", 300, 0, x == 2300),
            ("N", 0, 300, y == 1500),
            ("S", 0, -300, y == 300),
        ):
            if missing:
                name = next(
                    (g for g, target in gates.items() if target == j and g[0] == direction),
                    f"A{j[1:]}{direction}",
                )
                points[name] = (x + dx, y + dy)
                pairs.append((name, j))
    return {
        "junctions": junctions,
        "points": points,
        "profiles": profiles,
        "regions": regions,
        "gates": gates,
        "pairs": pairs,
    }


def build_network(folder):
    prepare_sumo_environment()
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    cat = catalogue()
    points, junctions, profiles = dict(cat["points"]), cat["junctions"], cat["profiles"]
    roads, corridors = [], []
    for a, b in cat["pairs"]:
        if a in junctions and b in junctions:
            mid = f"M{a[1:]}x{b[1:]}"
            points[mid] = tuple((x + y) / 2 for x, y in zip(points[a], points[b]))
            for src, dst in ((a, b), (b, a)):
                names = [f"{src}_{mid}", f"{mid}_{dst}"]
                roads.extend(
                    [
                        {
                            "id": names[0],
                            "source": src,
                            "target": mid,
                            "lanes": profiles[src],
                            "next_junction": dst,
                        },
                        {
                            "id": names[1],
                            "source": mid,
                            "target": dst,
                            "lanes": profiles[dst],
                            "next_junction": dst,
                        },
                    ]
                )
                corridors.append({"source": src, "target": dst, "edges": names})
        else:
            count = profiles.get(a, profiles.get(b))
            for src, dst in ((a, b), (b, a)):
                name = f"{src}_{dst}"
                roads.append(
                    {
                        "id": name,
                        "source": src,
                        "target": dst,
                        "lanes": count,
                        "next_junction": dst if dst in junctions else None,
                    }
                )
                corridors.append({"source": src, "target": dst, "edges": [name]})
    nodes, edges, connections = ET.Element("nodes"), ET.Element("edges"), ET.Element("connections")
    for name, (x, y) in points.items():
        ET.SubElement(nodes, "node", id=name, x=str(x), y=str(y), type="priority")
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
    for j in junctions:
        for inc in [e for e in roads if e["target"] == j]:
            for out in [e for e in roads if e["source"] == j and e["target"] != inc["source"]]:
                turn = turn_direction(points[inc["source"]], points[j], points[out["target"]])
                lanes = allowed_lanes(profiles[j], turn)
                for lane in lanes:
                    target = 0 if turn == "r" else out["lanes"] - 1 if turn == "l" else lane
                    ET.SubElement(
                        connections,
                        "connection",
                        {
                            "from": inc["id"],
                            "to": out["id"],
                            "fromLane": str(lane),
                            "toLane": str(target),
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
    for name, value in (
        ("nodes.nod.xml", nodes),
        ("edges.edg.xml", edges),
        ("connections.con.xml", connections),
    ):
        write_xml(folder / name, value)
    args = [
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
    ]
    result = subprocess.run(args, capture_output=True, text=True, check=False)
    (folder / "netconvert.log").write_text(result.stdout + result.stderr, encoding="utf-8")
    if result.returncode:
        raise RuntimeError(result.stderr)
    net = sumolib.net.readNet(str(folder / "network.net.xml"), withInternal=True)
    for road in roads:
        e = net.getEdge(road["id"])
        road.update(
            length=e.getLength(),
            speed=e.getSpeed(),
            region=cat["regions"].get(road["source"], cat["regions"].get(road["target"])),
        )
    model = {
        e["id"]: {
            "length": e["length"],
            "speed": e["speed"],
            "lanes": e["lanes"],
            "region": e["region"],
            "to_region": cat["regions"].get(e.get("next_junction")),
            "target": e["target"],
            "next": sorted(out.getID() for out in net.getEdge(e["id"]).getOutgoing()),
        }
        for e in roads
    }
    for cor in corridors:
        cor["time"] = sum(model[e]["length"] / model[e]["speed"] for e in cor["edges"])
    tapers = []
    for name in points.keys() - junctions.keys():
        incoming, outgoing = (
            [e for e in roads if e["target"] == name],
            [e for e in roads if e["source"] == name],
        )
        if not name.startswith("M"):
            continue
        for inc in incoming:
            for out in outgoing:
                if out["target"] == inc["source"]:
                    continue
                if inc["lanes"] != out["lanes"]:
                    links = [
                        {
                            "from_lane": c.getFromLane().getIndex(),
                            "to_lane": c.getToLane().getIndex(),
                        }
                        for c in net.getEdge(inc["id"]).getConnections(net.getEdge(out["id"]))
                    ]
                    if not links:
                        raise ValueError("Disconnected taper " + name)
                    tapers.append(
                        {
                            "node": name,
                            "incoming": inc["id"],
                            "outgoing": out["id"],
                            "from_lanes": inc["lanes"],
                            "to_lanes": out["lanes"],
                            "connections": links,
                        }
                    )
    meta = {
        **cat,
        "points": points,
        "schema": "city24-reservation-v1",
        "edges": roads,
        "corridors": corridors,
        "edge_model": model,
        "tapers": tapers,
        "lane_connections": [
            {
                "incoming": e.getID(),
                "outgoing": link.getToLane().getEdge().getID(),
                "from_lane": lane.getIndex(),
                "to_lane": link.getToLane().getIndex(),
            }
            for e in net.getEdges()
            for lane in e.getLanes()
            for link in lane.getOutgoing()
        ],
        "lane_shapes": [
            {
                "id": lane.getID(),
                "edge": e.getID(),
                "width": lane.getWidth(),
                "shape": lane.getShape(),
            }
            for e in net.getEdges(withInternal=True)
            for lane in e.getLanes()
        ],
        "movements": movements,
        "step_seconds": 0.5,
        "lanechange_seconds": 3,
        "signal_free": True,
        "bounds": [0, 0, 2600, 1800],
        "tow_bases": ["W1_J07", "E1_J12", "W2_J13", "E2_J18"],
    }
    (folder / "metadata.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return meta
