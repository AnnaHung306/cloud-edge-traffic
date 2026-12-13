"""Vehicle-side gate and actual crossing acknowledgements for signal-free SUMO."""

import math
from collections import Counter

from services.edge.following import following_clear, parallel_clear
from simulation.city.lane_recovery import LaneRecovery
from simulation.city.maneuvers import lane_change_locked
from simulation.owned_stop import insert_stop, remove_stop
from simulation.rescue_access import fully_blocked_edges


class ReservationAdapter:
    def __init__(self, c, junction, metadata, topology, observations, emit):
        self.c, self.junction, self.metadata, self.topology, self.obs, self.emit = (
            c,
            junction,
            metadata,
            topology,
            observations,
            emit,
        )
        self.rows = topology["movements"]
        self.gates = {}
        self.leases = {}
        self.last = {}
        self.controller_metrics = {}
        self.metrics = Counter()
        self.lengths = {
            lane["id"]: c.lane.getLength(lane["id"])
            for lane in metadata["lane_shapes"]
            if not lane["edge"].startswith(":")
        }
        self.incoming = {e["id"] for e in metadata["edges"] if e["target"] == junction}
        self.routes = {
            (r["incoming"], r["outgoing"]): r
            for r in metadata["movements"]
            if r["junction"] == junction
        }
        self.limits = {lane: c.lane.getMaxSpeed(lane) for lane in self.lengths}
        self.speed_cache = {}
        self.lane_headings = {
            lane["id"]: math.degrees(
                math.atan2(
                    lane["shape"][-1][0] - lane["shape"][0][0],
                    lane["shape"][-1][1] - lane["shape"][0][1],
                )
            )
            % 360
            for lane in metadata["lane_shapes"]
            if not lane["edge"].startswith(":")
        }
        self.internal_lengths = {
            lane: c.lane.getLength(lane)
            for row in self.rows.values()
            for lane in row["internal_lanes"]
        }
        self.recovery = (
            LaneRecovery(metadata["edge_model"], self.rows, metadata.get("arterial_vehicles", ()))
            if metadata.get("lane_recovery") == "legal_detour" and metadata.get("regions")
            else None
        )

    def remove_gate(self, vid):
        gate = self.gates.pop(vid, None)
        if gate and vid in self.obs.current and gate.get("kind") != "stationary_hold":
            remove_stop(self.c, vid, gate["edge"], gate["position"], gate["target_lane"])

    def hold_stationary(self, vid, car, edge, lane):
        if car["speed"] > 0.01 or self.lengths[car["lane"]] - car["position_on_lane"] < 0.1:
            raise RuntimeError("Stationary entry hold requires a fully stopped outside vehicle")
        self.c.vehicle.setSpeed(vid, 0)
        self.c.vehicle.setSpeedMode(vid, 31)
        self.c.vehicle.setLaneChangeMode(vid, 512)
        self.speed_cache[vid] = 0
        self.gates[vid] = {
            "edge": edge,
            "position": car["position_on_lane"],
            "target_lane": lane,
            "kind": "stationary_hold",
        }

    def report(self, now, run_id, incidents):
        cars = self.obs.current
        queues = {}
        approaching = []
        downstream = []
        progress = []
        disabled = {i["vehicle_id"] for i in incidents if i["status"] != "cleared"}
        obstructions = [i for i in incidents if i["status"] not in ("cleared", "braking")]
        for vid, lease in list(self.leases.items()):
            car = cars.get(vid)
            row = self.rows[lease["movement_id"]]
            if car:
                clear = (
                    car["edge"] == row["outgoing"]
                    and car["position_on_lane"] >= car["length"] + 2.5
                ) or (
                    not car["edge"].startswith(":")
                    and car["edge"] not in (row["incoming"], row["outgoing"])
                )
                state = (
                    "cleared"
                    if clear
                    else "inside"
                    if car["edge"].startswith(":" + self.junction + "_")
                    else "released"
                )
                if clear and lease.get("physical_state") != "cleared":
                    self.c.vehicle.setSpeed(vid, -1)
                    self.c.vehicle.setSpeedMode(vid, 31)
                    self.c.vehicle.setLaneChangeMode(
                        vid, 512 if lane_change_locked(car, self.metadata) else 1621
                    )
                    self.speed_cache.pop(vid, None)
                    self.emit(
                        {
                            "time": now,
                            "event": "physical_tail_cleared",
                            "intersection_id": self.junction,
                            "vehicle_id": vid,
                            "ticket_id": lease["ticket_id"],
                        }
                    )
                lease["physical_state"] = state
                crossing_speed = lease.get("crossing_speed_mps", 5.0)
                if state == "inside" and self.speed_cache.get(vid) != crossing_speed:
                    self.c.vehicle.setSpeed(vid, crossing_speed)
                    self.speed_cache[vid] = crossing_speed
            elif vid in self.c.simulation.getArrivedIDList():
                lease["physical_state"] = "cleared"
            progress.append(
                {
                    "ticket_id": lease["ticket_id"],
                    "vehicle_id": vid,
                    "movement_id": lease["movement_id"],
                    **self.physical_progress(car, row),
                    "state": lease.get("physical_state", "released"),
                    "reason": "rear_past_exit"
                    if lease.get("physical_state") == "cleared"
                    else None,
                }
            )
        heads = {
            lane: min(ids, key=lambda v: -cars[v]["position_on_lane"])
            for lane, ids in self.obs.lanes.items()
            if ids
        }
        if self.recovery:
            changes = self.recovery.apply(
                now,
                self.obs,
                self.c,
                self.incoming,
                self.lengths,
                disabled | set(self.leases),
                fully_blocked_edges(obstructions),
                self.remove_gate,
            )
            for proposal in changes:
                self.metrics["lane_route_recoveries"] += 1
                self.emit(
                    {
                        "event": "lane_route_replanned",
                        "time": now,
                        "intersection_id": self.junction,
                        **proposal,
                    }
                )
        for edge in self.incoming:
            for lane, ids in self.obs.lanes.items():
                if lane.rsplit("_", 1)[0] != edge:
                    continue
                queues[edge] = queues.get(edge, 0) + sum(cars[v]["speed"] < 0.1 for v in ids)
                for vid in ids:
                    car = cars[vid]
                    blocked = {
                        i["lane"]
                        for i in obstructions
                        if i["edge"] != edge or car["position_on_lane"] <= i["position"] + 8
                    }
                    if car["length"] > 7.8 or car["width"] > 4:
                        raise ValueError("vehicle exceeds configured swept-body envelope")
                    route = car["route"]
                    ri = car["route_index"]
                    if ri + 1 >= len(route):
                        continue
                    outgoing = route[ri + 1]
                    rule = self.routes.get((edge, outgoing))
                    if not rule:
                        raise ValueError("route has no legal junction movement")
                    legal = [idx for idx in rule["lanes"] if f"{edge}_{idx}" not in blocked]
                    target = (
                        car["lane_index"]
                        if car["lane_index"] in legal
                        else (
                            min(legal, key=lambda idx: (abs(idx - car["lane_index"]), idx))
                            if self.metadata.get("reservation_policy")
                            in ("convoy", "advance", "hybrid")
                            else legal[0]
                        )
                        if legal
                        else car["lane_index"]
                    )
                    key = next(
                        (
                            k
                            for k, r in self.rows.items()
                            if r["incoming"] == edge
                            and r["outgoing"] == outgoing
                            and r["lane_index"] == car["lane_index"]
                        ),
                        None,
                    )
                    ready = (
                        key is not None
                        and car["lane_index"] in legal
                        and abs(car["lateral_position"]) < 0.05
                        and abs(car["lateral_speed"]) < 0.05
                    )
                    distance = self.lengths[lane] - car["position_on_lane"]
                    if car.get("alignment_managed"):
                        self.remove_gate(vid)
                    elif vid not in self.leases and vid not in disabled:
                        old = self.gates.get(vid)
                        if old and (old["edge"] != edge or old["target_lane"] != target):
                            self.remove_gate(vid)
                            old = None
                        if not old:
                            if distance < 5 and car["speed"] <= 0.01:
                                self.hold_stationary(vid, car, edge, target)
                            else:
                                insert_stop(
                                    self.c, vid, edge, self.lengths[lane] - 5, target, 100000.0
                                )
                                self.gates[vid] = {
                                    "edge": edge,
                                    "position": self.lengths[lane] - 5,
                                    "target_lane": target,
                                }
                    receiving = True
                    if key:
                        out_lane = self.rows[key]["outgoing_lane"]
                        others = self.obs.lanes.get(out_lane, [])
                        receiving = (
                            not others
                            or min(cars[v]["position_on_lane"] - cars[v]["length"] for v in others)
                            >= 15
                        )
                    approaching.append(
                        {
                            "vehicle_id": vid,
                            "incoming": edge,
                            "outgoing": outgoing,
                            "lane": lane,
                            "lane_index": car["lane_index"],
                            "target_lane": target,
                            "allowed_lanes": rule["lanes"],
                            "movement_id": key,
                            "planned_movement_id": next(
                                (
                                    k
                                    for k, r in self.rows.items()
                                    if r["incoming"] == edge
                                    and r["outgoing"] == outgoing
                                    and r["lane_index"] == target
                                ),
                                None,
                            ),
                            "lane_ready": ready,
                            "lane_head": heads[lane] == vid,
                            "distance": round(distance, 3),
                            "waiting": car["waiting"],
                            "speed": car["speed"],
                            "length": car["length"],
                            "width": car["width"],
                            "parallel_ready": self.parallel_ready(car, self.rows[key])
                            if key
                            else False,
                            "parallel_pose": self.parallel_pose(car, self.rows[key]) if key else {},
                            "road_speed_limit": self.limits[lane],
                            "crossing_speed_limit": self.rows[key]["speed_limit"]
                            if key
                            and self.metadata.get("reservation_policy")
                            in ("convoy", "advance", "hybrid")
                            else 5.0,
                            "accel": car["accel"],
                            "decel": car["decel"],
                            "turn": rule["turn"],
                            "receiving_space": receiving,
                            "stationary_entry_hold": self.gates.get(vid, {}).get("kind")
                            == "stationary_hold",
                            "disabled": vid in disabled,
                            "is_tow": vid.startswith("tow-"),
                        }
                    )
                    road = next(e for e in self.metadata["edges"] if e["id"] == outgoing)
                    dest = road.get("next_junction")
                    if dest in self.metadata["junctions"]:
                        receiving_edge = next(
                            e["id"]
                            for e in self.metadata["edges"]
                            if e["target"] == dest and e["source"] == road["target"]
                        )
                        ref = {"junction": dest, "edge": receiving_edge, "outgoing": outgoing}
                        if "length" in road:
                            tail = next(
                                e for e in self.metadata["edges"] if e["id"] == receiving_edge
                            )
                            ref["travel_seconds"] = (
                                road["length"] / road["speed"] + tail["length"] / tail["speed"]
                            )
                        if ref not in downstream:
                            downstream.append(ref)
        return {
            "run_id": run_id,
            "intersection_id": self.junction,
            "control": "reservation",
            "reservation_policy": self.metadata.get("reservation_policy", "legacy"),
            "simulation_time": now,
            "profile": self.metadata["profiles"][self.junction],
            "incoming_queues": queues,
            "approaching": approaching,
            "progress": progress,
            "downstream_routes": downstream,
            "incidents": [i for i in incidents if i["intersection_id"] == self.junction],
            "reservation_topology": self.topology,
            "internal_vehicles": sum(
                car["edge"].startswith(":" + self.junction + "_") for car in cars.values()
            ),
        }

    def apply(self, now, decision):
        for withdrawal in decision.get("withdrawn_leases", []):
            vid = withdrawal["vehicle_id"]
            lease = self.leases.get(vid)
            if lease is None or lease["ticket_id"] != withdrawal["ticket_id"]:
                continue
            car = self.obs.current.get(vid)
            row = self.rows[lease["movement_id"]]
            if (
                car is None
                or car["edge"] != row["incoming"]
                or car["speed"] > 0.01
                or self.physical_progress(car, row)["front_progress_m"] > -0.1
                or not self.parallel_ready(car, row)
            ):
                raise RuntimeError("Unsafe moving or entered lease withdrawal")
            self.hold_stationary(vid, car, row["incoming"], car["lane_index"])
            self.leases.pop(vid)
            self.metrics["stationary_leases_withdrawn"] += 1
            self.emit(
                {
                    "event": "physical_lease_withdrawn",
                    "time": now,
                    "intersection_id": self.junction,
                    **withdrawal,
                }
            )
        for tid in decision.get("acknowledged_clears", []):
            for vid, lease in list(self.leases.items()):
                if lease["ticket_id"] == tid:
                    self.leases.pop(vid)
        for cmd in decision.get("vehicle_commands", []):
            vid = cmd["vehicle_id"]
            car = self.obs.current.get(vid)
            if not car or now > cmd["valid_until"]:
                continue
            if cmd["action"] == "ENTER":
                ticket = cmd["reservation"]
                row = self.rows[ticket["movement_id"]]
                if (
                    ticket["slot_start_ms"] > round(now * 1000)
                    or car["lane"] != row["incoming_lane"]
                ):
                    raise ValueError("invalid physical admission")
                if vid not in self.leases:
                    for other in self.leases.values():
                        if other.get("physical_state") != "cleared" and set(row["zones"]) & set(
                            self.rows[other["movement_id"]]["zones"]
                        ):
                            same_path = other["movement_id"] == ticket["movement_id"]
                            lead_car = self.obs.current.get(other["vehicle_id"])
                            leader = {
                                **other,
                                **self.physical_progress(lead_car, self.rows[other["movement_id"]]),
                            }
                            follower = {
                                **car,
                                "distance": self.lengths[car["lane"]] - car["position_on_lane"],
                            }
                            if not (
                                self.metadata.get("reservation_policy")
                                in ("convoy", "advance", "hybrid")
                                and lead_car is not None
                                and (
                                    parallel_clear(
                                        ticket["movement_id"],
                                        other["movement_id"],
                                        {
                                            **follower,
                                            "parallel_ready": self.parallel_ready(car, row),
                                            "parallel_pose": self.parallel_pose(car, row),
                                        },
                                        leader,
                                        self.rows,
                                    )
                                    or (same_path and following_clear(follower, leader))
                                )
                            ):
                                raise RuntimeError("Conflicting physical releases")
                    self.remove_gate(vid)
                    self.c.vehicle.setSpeedMode(vid, 23)
                    self.c.vehicle.setLaneChangeMode(vid, 512)
                    self.leases[vid] = {**ticket, "physical_state": "released"}
                    self.emit(
                        {
                            "time": now,
                            "event": "physical_release",
                            "intersection_id": self.junction,
                            **ticket,
                        }
                    )
            if vid in self.leases or vid in self.gates:
                speed = cmd["speed_ceiling_mps"]
                if (
                    self.gates.get(vid, {}).get("kind") == "stationary_hold"
                    and cmd["action"] != "ENTER"
                ):
                    speed = 0
                if self.speed_cache.get(vid) != speed:
                    self.c.vehicle.setSpeed(vid, speed)
                    self.speed_cache[vid] = speed
                if (
                    cmd["action"] == "CHANGE_LANE"
                    and not car.get("alignment_managed")
                    and cmd["distance"] > 30
                    and not lane_change_locked(car, self.metadata)
                    and (
                        self.metadata.get("safety_profile") != "merge_safe"
                        or (
                            car.get("lane_change_admitted", False)
                            and not car.get("lateral_peer_locked")
                        )
                    )
                ):
                    self.c.vehicle.changeLane(vid, cmd["target_lane"], 5)
        self.last = decision
        if decision.get("metrics"):
            self.controller_metrics = dict(decision["metrics"])

    def physical_progress(self, car, row):
        if car is None:
            return {}
        if car["edge"] == row["incoming"]:
            progress = car["position_on_lane"] - self.lengths[car["lane"]]
        elif car["lane"] in row["internal_lanes"]:
            before = row["internal_lanes"][: row["internal_lanes"].index(car["lane"])]
            progress = sum(self.internal_lengths[lane] for lane in before) + car["position_on_lane"]
        elif car["edge"] == row["outgoing"]:
            progress = (
                sum(self.internal_lengths[lane] for lane in row["internal_lanes"])
                + car["position_on_lane"]
            )
        else:
            return {}
        return {
            "front_progress_m": progress,
            "speed": car["speed"],
            "length": car["length"],
            "width": car["width"],
            "parallel_ready": self.parallel_ready(car, row),
            "parallel_pose": self.parallel_pose(car, row),
        }

    def parallel_ready(self, car, row):
        delta = (car["angle"] - self.lane_headings[row["incoming_lane"]] + 180) % 360 - 180
        return (
            abs(delta) <= 1
            and abs(car["lateral_position"]) < 0.05
            and abs(car["lateral_speed"]) < 0.05
        )

    def parallel_pose(self, car, row):
        return {
            "yaw_error_deg": (car["angle"] - self.lane_headings[row["incoming_lane"]] + 180) % 360
            - 180,
            "lateral_position": car["lateral_position"],
            "lateral_speed": car["lateral_speed"],
        }

    def check_entry(self, now, vid, movement):
        lease = self.leases.get(vid)
        if (
            not lease
            or lease["movement_id"] != movement
            or round(now * 1000) < lease["slot_start_ms"]
        ):
            self.metrics["unauthorized_entries"] += 1
            raise RuntimeError("Unreserved junction entry: " + vid)
        self.metrics["verified_entries"] += 1
        self.emit(
            {
                "time": now,
                "event": "reserved_entry",
                "intersection_id": self.junction,
                "vehicle_id": vid,
                "ticket_id": lease["ticket_id"],
                "movement_id": movement,
                "entry_target_ms": lease["entry_target_ms"],
                "release_at_ms": lease["release_at_ms"],
            }
        )
