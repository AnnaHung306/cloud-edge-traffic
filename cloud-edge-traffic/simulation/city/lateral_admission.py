"""Target-specific lateral sweep for a stopped, locked opposing queue.

All ordinary blockers retain the full longitudinal radius/reaction rule.
Only static legal opposing traffic outside the entire target sweep can be
excluded; the caller locks those peers laterally until the sweep settles.
"""

import math

from simulation.reservation_geometry import rectangle


class LateralAdmission:
    def __init__(self, meta):
        self.edges = {r["id"]: r for r in meta.get("edges", ())}
        self.lanes = {r["id"]: r for r in meta["lane_shapes"]}
        self.legal = {(r["incoming"], r["outgoing"]): r["lanes"] for r in meta.get("movements", ())}
        self.legal.update(
            {
                (r["incoming"], r["outgoing"]): [c["from_lane"] for c in r["connections"]]
                for r in meta["tapers"]
            }
        )
        for row in meta.get("lane_connections", ()):
            lanes = self.legal.setdefault((row["incoming"], row["outgoing"]), [])
            if row["from_lane"] not in lanes:
                lanes.append(row["from_lane"])

    def excluded_peer(self, car, other, target, tangent):
        own_edge, peer_edge = self.edges.get(car["edge"]), self.edges.get(other["edge"])
        if (
            not own_edge
            or not peer_edge
            or (own_edge["source"], own_edge["target"])
            != (peer_edge["target"], peer_edge["source"])
        ):
            return False
        if (
            other["speed"] > 0.01
            or abs(other["lateral_speed"]) > 0.05
            or abs(other["lateral_position"]) > 0.05
            or other.get("lane_change_admitted", True)
            or other.get("manual_lane_request_active")
        ):
            return False
        route = other["route"][other["route_index"] :]
        if len(route) < 2 or other["lane_index"] not in self.legal.get((route[0], route[1]), ()):
            return False
        if other["distance_to_lane_end"] <= 4 * other["speed"] + 8 * other["accel"] + 5:
            return False
        target_lane = self.lanes.get(f"{car['edge']}_{target}")
        peer_lane = self.lanes.get(other["lane"])
        if not target_lane or not peer_lane:
            return False
        dx, dy = tangent
        a, b = peer_lane["shape"][0], peer_lane["shape"][-1]
        peer_heading = math.atan2(b[1] - a[1], b[0] - a[0])
        heading = math.radians(90 - other["angle"])
        if abs(math.remainder(heading - peer_heading, 2 * math.pi)) > math.radians(1):
            return False
        if abs(math.remainder(peer_heading - math.atan2(dy, dx) - math.pi, 2 * math.pi)) > 0.001:
            return False
        x, y = car["position"]
        tx, ty = target_lane["shape"][0]
        shift = -(tx - x) * dy + (ty - y) * dx
        radius = math.hypot(car["length"], car["width"] / 2)
        low, high = min(0, shift) - radius - 0.25, max(0, shift) + radius + 0.25
        points = rectangle(
            other["position"], heading, length=other["length"], half_width=other["width"] / 2
        )
        sides = [-(px - x) * dy + (py - y) * dx for px, py in points]
        return min(sides) > high or max(sides) < low
