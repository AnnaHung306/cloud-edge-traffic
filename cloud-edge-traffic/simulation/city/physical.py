"""All-road body-overlap guard and observed transitions at real lane-count tapers."""

import math
from collections import Counter, defaultdict

from simulation.city.lateral_admission import LateralAdmission
from simulation.city.maneuvers import lane_change_locked
from simulation.reservation_geometry import overlaps, rectangle


class CityPhysical:
    def __init__(self, meta, emit):
        self.meta = meta
        self.emit = emit
        self.transitions = {(t["incoming"], t["outgoing"]): t for t in meta["tapers"]}
        self.last_road, self.last_speed = {}, {}
        self.metrics = Counter(
            {
                name: 0
                for name in (
                    "all_road_body_overlaps",
                    "braking_limit_violations",
                    "hard_braking_steps",
                    "lateral_clearance_holds",
                    "merge_passages",
                    "expansion_passages",
                    "body_pair_checks",
                    "speed_step_checks",
                    "entry_lane_change_restricted_steps",
                    "junction_lane_change_restricted_steps",
                    "lane_end_clearance_holds",
                    "lane_change_clearance_restricted_steps",
                )
            }
        )
        self.tangents = {}
        self.lane_lengths, self.lane_widths = {}, {}
        for lane in meta["lane_shapes"]:
            if lane["edge"].startswith(":") and not (
                meta.get("safety_profile", "merge_safe") == "merge_safe"
                and lane["edge"].startswith(":M")
            ):
                continue
            a, b = lane["shape"][0], lane["shape"][-1]
            angle = math.atan2(b[1] - a[1], b[0] - a[0])
            self.tangents[lane["id"]] = (math.cos(angle), math.sin(angle))
            self.lane_lengths[lane["id"]] = sum(
                math.dist(a, b) for a, b in zip(lane["shape"], lane["shape"][1:])
            )
            self.lane_widths[lane["id"]] = lane["width"]
        self.protected = set()
        self.maneuver_restricted = set()
        self.merge_caps = {}
        self.target_admission = LateralAdmission(meta)
        self.lateral_locks, self.cars, self.now = {}, {}, 0

    def annotate_admission(self, cars):
        """Reserve enough longitudinal space before a new native/manual lateral sweep.

        SUMO's lane-aligned gap can admit a stopped lane change whose rotated rear
        reaches a neighbouring car. Use both full body radii, 3m separation and
        closing-speed reaction margin; keep an ongoing change continuous.
        """
        self.cars = cars
        self.lateral_locks = {
            v: t for v, t in self.lateral_locks.items() if v in cars and t > self.now
        }
        cells = defaultdict(list)
        for vid, car in cars.items():
            x, y = car["position"]
            cells[int(x // 20), int(y // 20)].append((vid, car))
        for vid, car in cars.items():
            car["lane_change_admitted"] = True
            car["lane_change_blockers"] = []
            car["lateral_peer_locked"] = vid in self.lateral_locks
            car["distance_to_lane_end"] = self.lane_lengths.get(
                car["lane"], float("inf")
            ) - car.get("position_on_lane", 0)
            if car["lane"] not in self.tangents or abs(car["lateral_speed"]) > 0.05:
                continue
            dx, dy = self.tangents[car["lane"]]
            x, y = car["position"]
            cx, cy = int(x // 20), int(y // 20)
            radius = math.hypot(car["length"], car["width"] / 2)
            for gx in range(cx - 3, cx + 4):
                for gy in range(cy - 3, cy + 4):
                    for other_id, other in cells.get((gx, gy), ()):
                        if other_id == vid:
                            continue
                        rx, ry = other["position"][0] - x, other["position"][1] - y
                        ahead, lateral = rx * dx + ry * dy, -rx * dy + ry * dx
                        other_radius = math.hypot(other["length"], other["width"] / 2)
                        if abs(lateral) > self.lane_widths[car["lane"]] + radius + other_radius:
                            continue
                        closing = max(
                            0,
                            car["speed"] - other["speed"]
                            if ahead >= 0
                            else other["speed"] - car["speed"],
                        )
                        if abs(ahead) < radius + other_radius + 3 + 1.5 * closing:
                            car["lane_change_admitted"] = False
                            car["lane_change_blockers"].append(other_id)
            if car["lateral_peer_locked"]:
                car["lane_change_admitted"] = False

    def can_change_lane(self, car, target):
        if car.get("lateral_peer_locked"):
            return False
        if car.get("lane_change_admitted", False):
            return True
        blockers = car.get("lane_change_blockers", ())
        if not blockers or abs(target - car["lane_index"]) != 1:
            return False
        for vid in blockers:
            other = self.cars[vid]
            if not self.target_admission.excluded_peer(
                car, other, target, self.tangents[car["lane"]]
            ):
                return False
        for vid in blockers:
            self.lateral_locks[vid] = self.now + 4
            self.cars[vid]["lateral_peer_locked"] = True
        return True

    def clearance_caps(self, cars):
        """A stopped continuous-lane-change pose can extend into its neighbour lane."""
        obstacles = defaultdict(list)
        for vid, car in cars.items():
            internal = car["edge"].startswith(":")
            heading = math.radians(90 - car["angle"])
            angled = internal
            if not internal:
                dx, dy = self.tangents[car["lane"]]
                error = math.atan2(
                    math.sin(heading - math.atan2(dy, dx)), math.cos(heading - math.atan2(dy, dx))
                )
                angled = abs(error) > math.radians(5) or abs(car["lateral_speed"]) > 0.05
            shape = rectangle(
                car["position"], heading, length=car["length"], half_width=car["width"] / 2
            )
            cell = (int(car["position"][0] // 20), int(car["position"][1] // 20))
            obstacles[cell].append((vid, car, shape, angled))
        caps = dict(self.merge_caps)
        self.lane_end_caps = set()
        for vid, car in cars.items():
            if car["lane"] not in self.tangents:
                continue
            dx, dy = self.tangents[car["lane"]]
            x, y = car["position"]
            own_shape = rectangle(
                car["position"],
                math.radians(90 - car["angle"]),
                length=car["length"],
                half_width=car["width"] / 2,
            )
            own_laterals = [-(px - x) * dy + (py - y) * dx for px, py in own_shape]
            corridor_min = min(-car["width"] / 2, min(own_laterals))
            corridor_max = max(car["width"] / 2, max(own_laterals))
            own_heading = math.radians(90 - car["angle"])
            own_error = math.atan2(
                math.sin(own_heading - math.atan2(dy, dx)),
                math.cos(own_heading - math.atan2(dy, dx)),
            )
            own_sweep = abs(car["lateral_speed"]) > 0.05 or abs(own_error) > math.radians(5)
            if abs(car["lateral_speed"]) > 0.05:
                offset, lateral_speed = car["lateral_position"], car["lateral_speed"]
                lateral_remaining = (
                    self.lane_widths[car["lane"]] - abs(offset)
                    if offset * lateral_speed >= 0
                    else abs(offset)
                )
                target_lateral = math.copysign(lateral_remaining, lateral_speed)
                corridor_min = min(corridor_min, target_lateral - car["width"] / 2)
                corridor_max = max(corridor_max, target_lateral + car["width"] / 2)
                seconds = lateral_remaining / abs(lateral_speed) + 0.5
                endpoint = self.lane_lengths[car["lane"]]
                if car["route_index"] == len(car["route"]) - 1:
                    assert car["arrival_position"] >= 0
                    endpoint = min(endpoint, car["arrival_position"])
                distance = max(0, endpoint - car["position_on_lane"] - 1)
                end_cap = distance / seconds
                if end_cap < car["speed"] + car["accel"] * 0.5 + 0.1:
                    caps[vid] = end_cap
                    self.lane_end_caps.add(vid)
            cell_x, cell_y = int(x // 20), int(y // 20)
            nearby = (
                item
                for gx in range(cell_x - 4, cell_x + 5)
                for gy in range(cell_y - 4, cell_y + 5)
                for item in obstacles.get((gx, gy), ())
            )
            for other_id, other, shape, other_angled in nearby:
                if other_id == vid:
                    continue
                if not own_sweep and not other_angled:
                    continue
                rx, ry = other["position"][0] - x, other["position"][1] - y
                ahead = rx * dx + ry * dy
                if ahead <= 0 or ahead > 70:
                    continue
                heading = math.radians(90 - other["angle"])
                error = math.atan2(
                    math.sin(heading - math.atan2(dy, dx)), math.cos(heading - math.atan2(dy, dx))
                )
                if (
                    not own_sweep
                    and abs(error) <= math.radians(5)
                    and abs(other["lateral_speed"]) <= 0.05
                ):
                    continue
                projected = [
                    ((px - x) * dx + (py - y) * dy, -(px - x) * dy + (py - y) * dx)
                    for px, py in shape
                ]
                lateral_min, lateral_max = (
                    min(p[1] for p in projected),
                    max(p[1] for p in projected),
                )
                if lateral_min > corridor_max or lateral_max < corridor_min:
                    continue
                # The tail may still intrude after the front changes to an internal lane.
                # Keep the original full-length margin and the actual projected body bound.
                rear = min(ahead - other["length"], min(p[0] for p in projected))
                gap = max(0, rear - 3)
                reaction = 1.5
                cap = (
                    math.sqrt((car["decel"] * reaction) ** 2 + 2 * car["decel"] * gap)
                    - car["decel"] * reaction
                )
                if cap < car["speed"] + car["accel"] * 0.5 + 0.1:
                    caps[vid] = min(caps.get(vid, float("inf")), cap)
        return caps

    def protect(self, now, observations, keepers):
        restricted = {
            vid for vid, car in observations.current.items() if lane_change_locked(car, self.meta)
        }
        locked_peers = {
            v for v, t in self.lateral_locks.items() if t > now and v in observations.current
        }
        restricted.update(locked_peers)
        for vid in locked_peers:
            observations.c.vehicle.setLaneChangeMode(vid, 512)
        internal_count = sum(observations.current[v]["edge"].startswith(":") for v in restricted)
        entry_count = sum(
            not observations.current[v]["edge"].startswith(":")
            and observations.current[v]["position_on_lane"] < 30
            for v in restricted
        )
        self.metrics["entry_lane_change_restricted_steps"] += entry_count
        self.metrics["junction_lane_change_restricted_steps"] += internal_count
        self.metrics["lane_change_clearance_restricted_steps"] += (
            len(restricted) - entry_count - internal_count
        )
        for vid in restricted ^ self.maneuver_restricted:
            if vid not in observations.current:
                continue
            committed = any(vid in keeper.leases for keeper in keepers.values())
            mode = 512 if vid in restricted or committed else 1621
            observations.c.vehicle.setLaneChangeMode(vid, mode)
            self.emit(
                {
                    "time": now,
                    "event": "lane_change_policy",
                    "zone": "junction"
                    if observations.current[vid]["edge"].startswith(":")
                    else "entry-buffer"
                    if observations.current[vid]["position_on_lane"] < 30
                    else "maneuver-clearance",
                    "vehicle_id": vid,
                    "restricted": vid in restricted,
                    "mode": mode,
                    "edge": observations.current[vid]["edge"],
                    "position_on_lane": observations.current[vid]["position_on_lane"],
                }
            )
        self.maneuver_restricted = restricted
        caps = self.clearance_caps(observations.current)
        for vid in self.protected | set(caps):
            if vid not in observations.current:
                continue
            target = -1
            for keeper in keepers.values():
                if vid in keeper.gates or vid in keeper.leases:
                    target = keeper.speed_cache.get(vid, -1)
                    break
            if vid in caps:
                target = min(target, caps[vid]) if target >= 0 else caps[vid]
                self.metrics["lateral_clearance_holds"] += 1
                self.metrics["lane_end_clearance_holds"] += int(vid in self.lane_end_caps)
                if vid not in self.protected:
                    self.emit(
                        {
                            "time": now,
                            "event": "lateral_clearance_protection",
                            "vehicle_id": vid,
                            "speed_ceiling": target,
                            "reason": "finish_lane_change_before_edge_end"
                            if vid in self.lane_end_caps
                            else "intruding_angled_body",
                        }
                    )
            observations.c.vehicle.setSpeed(vid, target)
        self.protected = set(caps)

    def update(self, now, observations):
        self.now = now
        cells, shapes = defaultdict(list), {}
        for vid, car in observations.current.items():
            x, y = car["position"]
            shapes[vid] = rectangle(
                (x, y),
                math.radians(90 - car["angle"]),
                length=car["length"],
                half_width=car["width"] / 2,
            )
            cell = (int(x // 20), int(y // 20))
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for other in cells[cell[0] + dx, cell[1] + dy]:
                        self.metrics["body_pair_checks"] += 1
                        if overlaps(shapes[vid], shapes[other]):
                            self.metrics["all_road_body_overlaps"] += 1
                            self.emit(
                                {
                                    "time": now,
                                    "event": "physical_overlap",
                                    "cars": {v: observations.current[v] for v in (vid, other)},
                                    "native_collision_count": observations.c.simulation.getCollidingVehiclesNumber(),
                                }
                            )
                            raise RuntimeError(
                                f"Physical overlap on city road: {vid}, {other}, {now}"
                            )
            cells[cell].append(vid)
            if vid in self.last_speed:
                change = car["speed"] - self.last_speed[vid]
                self.metrics["speed_step_checks"] += 1
                if change < -4.5 * 0.5 - 0.01:
                    self.metrics["hard_braking_steps"] += 1
                if change < -8 * 0.5 - 0.01:
                    self.metrics["braking_limit_violations"] += 1
            self.last_speed[vid] = car["speed"]
            edge = car["edge"]
            if edge.startswith(":"):
                continue
            old = self.last_road.get(vid)
            if (old, edge) in self.transitions:
                taper = self.transitions[old, edge]
                kind = "merge" if taper["from_lanes"] > taper["to_lanes"] else "expansion"
                self.metrics[kind + "_passages"] += 1
                self.emit(
                    {
                        "time": now,
                        "event": "taper_passage",
                        "kind": kind,
                        "vehicle_id": vid,
                        "speed": car["speed"],
                        "lane": car["lane"],
                        **taper,
                    }
                )
            self.last_road[vid] = edge
