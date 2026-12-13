"""Conservative full swept-body conflict resources from actual SUMO internal paths."""

import math
from itertools import combinations, pairwise

import sumolib


def rectangle(front, angle, length=7.8, half_width=2.0):
    x, y = front
    dx, dy = math.cos(angle), math.sin(angle)
    nx, ny = -dy, dx
    return [
        (x + dx * a + nx * b, y + dy * a + ny * b)
        for a, b in (
            (0.4, half_width),
            (0.4, -half_width),
            (-length, -half_width),
            (-length, half_width),
        )
    ]


def overlaps(a, b):
    if (
        max(p[0] for p in a) < min(p[0] for p in b)
        or max(p[0] for p in b) < min(p[0] for p in a)
        or max(p[1] for p in a) < min(p[1] for p in b)
        or max(p[1] for p in b) < min(p[1] for p in a)
    ):
        return False
    for poly in (a, b):
        for i in range(2):
            dx, dy = poly[i + 1][0] - poly[i][0], poly[i + 1][1] - poly[i][1]
            axis = (-dy, dx)
            pa = [p[0] * axis[0] + p[1] * axis[1] for p in a]
            pb = [p[0] * axis[0] + p[1] * axis[1] for p in b]
            if max(pa) < min(pb) or max(pb) < min(pa):
                return False
    return True


def swept(shape):
    result = []
    for a, b in pairwise(shape):
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy)
        if length < 1e-8:
            continue
        angle = math.atan2(dy, dx)
        for k in range(max(1, math.ceil(length / 0.75)) + 1):
            t = min(1, k * 0.75 / max(length, 0.001))
            result.append(rectangle((a[0] + t * dx, a[1] + t * dy), angle))
    return result


def parallel_straight(a, b):
    """Certify separate straight lane corridors; excludes merges and crossing paths."""
    if (
        a["turn"] != "s"
        or b["turn"] != "s"
        or a["incoming"] != b["incoming"]
        or a["outgoing"] != b["outgoing"]
        or a["incoming_lane"] == b["incoming_lane"]
        or a["outgoing_lane"] == b["outgoing_lane"]
    ):
        return False
    start, end = a["shape"][0], a["shape"][-1]
    length = math.dist(start, end)
    if length < 1:
        return False
    dx, dy = (end[0] - start[0]) / length, (end[1] - start[1]) / length
    for row in (a, b):
        origin = row["shape"][0]
        for x, y in row["shape"]:
            if abs(-(x - origin[0]) * dy + (y - origin[1]) * dx) > 0.005:
                return False
        if any((q[0] - p[0]) * dx + (q[1] - p[1]) * dy <= 0 for p, q in pairwise(row["shape"])):
            return False
    bx, by = b["shape"][0]
    return abs(-(bx - start[0]) * dy + (by - start[1]) * dx) >= 3.2 - 1e-6


def build_topologies(path, metadata):
    net = sumolib.net.readNet(str(path), withInternal=True)
    topology = {}
    for j in metadata["junctions"]:
        node = net.getNode(j)
        rows = {}
        native = {}
        for edge in node.getIncoming():
            if edge.getFunction() == "internal":
                continue
            for lane in edge.getLanes():
                for conn in lane.getOutgoing():
                    if conn.getToLane().getEdge().getFunction() == "internal":
                        continue
                    outgoing = conn.getToLane()
                    via = conn.getViaLaneID()
                    if not via:
                        continue
                    internal = [via]
                    shape = list(net.getLane(via).getShape())
                    seen = {via}
                    current = net.getLane(via)
                    while True:
                        candidates = [
                            c
                            for c in current.getOutgoing()
                            if c.getToLane().getID() == outgoing.getID()
                        ]
                        if not candidates or not candidates[0].getViaLaneID():
                            break
                        nxt = candidates[0].getViaLaneID()
                        if nxt in seen:
                            break
                        seen.add(nxt)
                        internal.append(nxt)
                        shape.extend(net.getLane(nxt).getShape())
                        current = net.getLane(nxt)
                    key = f"{lane.getID()}>{outgoing.getID()}"
                    rule = next(
                        m
                        for m in metadata["movements"]
                        if m["incoming"] == edge.getID()
                        and m["outgoing"] == outgoing.getEdge().getID()
                    )
                    length = sum(math.dist(a, b) for a, b in pairwise(shape))
                    rows[key] = {
                        "id": key,
                        "incoming": edge.getID(),
                        "incoming_lane": lane.getID(),
                        "lane_index": lane.getIndex(),
                        "outgoing": outgoing.getEdge().getID(),
                        "outgoing_lane": outgoing.getID(),
                        "turn": rule["turn"],
                        "internal_lanes": internal,
                        "shape": shape,
                        "path_length": round(length, 3),
                        "speed_limit": min(
                            lane.getSpeed(),
                            outgoing.getSpeed(),
                            *(net.getLane(v).getSpeed() for v in internal),
                        ),
                        "zones": [f"movement:{key}"],
                        "parallel_straight": [],
                    }
                    native[key] = conn.getJunctionIndex()
        footprints = {k: swept(r["shape"]) for k, r in rows.items()}
        for a, b in combinations(rows, 2):
            ra, rb = rows[a], rows[b]
            if (
                parallel_straight(ra, rb)
                and not node.areFoes(native[a], native[b])
                and not node.areFoes(native[b], native[a])
            ):
                ra["parallel_straight"].append(b)
                rb["parallel_straight"].append(a)
            conflict = (
                ra["incoming_lane"] == rb["incoming_lane"]
                or ra["outgoing_lane"] == rb["outgoing_lane"]
                or node.areFoes(native[a], native[b])
                or node.areFoes(native[b], native[a])
            )
            if not conflict:
                conflict = any(overlaps(pa, pb) for pa in footprints[a] for pb in footprints[b])
            if conflict:
                zone = "pair:" + a + "|" + b
                ra["zones"].append(zone)
                rb["zones"].append(zone)
        topology[j] = {
            "junction": j,
            "movements": rows,
            "body_envelope": {"length": 7.8, "width": 4.0, "sample_spacing": 0.75},
            "signal_free": True,
        }
    return topology
