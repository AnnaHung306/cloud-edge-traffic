"""Local, early continuous merges before a native lane-count reduction."""

from collections import Counter

from simulation.city.maneuvers import lane_change_locked


class TaperMerge:
    SPEED = 3.0
    HOLD_DISTANCE = 50
    STAGE_DISTANCE = 30
    MIN_CHANGE_DISTANCE = 25
    POSITION_EPSILON = 1e-6

    def __init__(self, connection, metadata, emit, admission=None):
        self.c, self.emit, self.meta = connection, emit, metadata
        self.admission = admission or (lambda car, target: car.get("lane_change_admitted", False))
        self.rules, self.lengths = {}, {}
        for taper in metadata["tapers"]:
            if taper["from_lanes"] <= taper["to_lanes"]:
                continue
            edge, outgoing = taper["incoming"], taper["outgoing"]
            legal = []
            for index in range(taper["from_lanes"]):
                lane = f"{edge}_{index}"
                self.lengths[lane] = connection.lane.getLength(lane)
                if any(
                    link[0].rsplit("_", 1)[0] == outgoing for link in connection.lane.getLinks(lane)
                ):
                    legal.append(index)
            if not legal:
                raise ValueError(f"No native legal lane through taper {edge}")
            self.rules[edge] = (outgoing, legal)
        self.gates, self.changing, self.waiting, self.yields = {}, {}, {}, {}
        self.retry_holds = set()
        self.metrics = Counter()
        self.last_caps = {}
        self.rounding_admissions = set()

    def snapshot(self):
        rows = {
            vid: {
                "stage": gate["kind"],
                "lane": gate["lane"],
                "stop_position": gate["position"],
                "speed_ceiling_mps": self.last_caps.get(vid),
            }
            for vid, gate in self.gates.items()
        }
        rows.update(
            {
                vid: {
                    "stage": "changing",
                    "target_lane": change["target"],
                    "speed_ceiling_mps": self.last_caps.get(vid, self.SPEED),
                }
                for vid, change in self.changing.items()
            }
        )
        rows.update(
            {
                vid: {"stage": "disappearing_lane", "speed_ceiling_mps": 0}
                for vid in self.retry_holds
            }
        )
        return rows

    def minimum_start_distance(self, car, legal):
        return self.MIN_CHANGE_DISTANCE

    def staging_distance(self, car, legal):
        return self.STAGE_DISTANCE

    def remove_gate(self, vid):
        gate = self.gates.pop(vid, None)
        if gate and vid in self.c.vehicle.getIDList():
            if self.c.vehicle.isStopped(vid):
                self.c.vehicle.resume(vid)
            else:
                self.c.vehicle.setStop(
                    vid, gate["edge"], pos=gate["position"], laneIndex=gate["lane"], duration=0.0
                )

    def before_fault(self, vid):
        self.remove_gate(vid)
        self.changing.pop(vid, None)
        self.waiting.pop(vid, None)
        self.retry_holds.discard(vid)

    def gate(self, now, vid, car, position, kind):
        if vid in self.gates:
            return
        if position <= car["position_on_lane"] + 4:
            return
        self.c.vehicle.setStop(
            vid, car["edge"], pos=position, laneIndex=car["lane_index"], duration=1_000_000.0
        )
        self.gates[vid] = {
            "edge": car["edge"],
            "position": position,
            "lane": car["lane_index"],
            "kind": kind,
        }
        self.emit({"event": "taper_merge_gate", "time": now, "vehicle_id": vid, **self.gates[vid]})

    def update(self, now, observations, disabled, present_ids=None):
        cars, caps = observations.current, {}
        # A junction may submit only its selected alignment owner as a
        # candidate. Other live cars can still have native yield-gap stops;
        # their ownership must survive until those stops are explicitly removed.
        present = cars if present_ids is None else present_ids
        self.gates = {v: g for v, g in self.gates.items() if v in present}
        self.changing = {v: g for v, g in self.changing.items() if v in cars}
        self.waiting = {v: t for v, t in self.waiting.items() if v in cars}
        self.retry_holds.intersection_update(cars)
        heads = {
            lane: max(ids, key=lambda v: cars[v]["position_on_lane"])
            for lane, ids in observations.lanes.items()
        }
        candidates = {}
        for vid, car in cars.items():
            if vid in disabled or car["edge"] not in self.rules:
                continue
            outgoing, legal = self.rules[car["edge"]]
            route = car["route"][car["route_index"] :]
            if len(route) < 2 or route[1] != outgoing:
                continue
            moving = abs(car["lateral_speed"]) > 0.05 or abs(car["lateral_position"]) > 0.05
            change = self.changing.get(vid)
            if change and not moving and car["lane_index"] == change["target"]:
                self.changing.pop(vid)
                self.metrics["completed_lane_changes"] += 1
                self.emit(
                    {
                        "event": "taper_merge_lane_completed",
                        "time": now,
                        "vehicle_id": vid,
                        **change,
                        "lane": car["lane"],
                    }
                )
                change = None
            if car["lane_index"] in legal and not moving and not change:
                if self.gates.get(vid, {}).get("kind") == "disappearing_lane":
                    self.remove_gate(vid)
                if vid in self.waiting:
                    self.c.vehicle.setLaneChangeMode(
                        vid, 512 if lane_change_locked(car, self.meta) else 1621
                    )
                self.waiting.pop(vid, None)
                self.retry_holds.discard(vid)
                continue
            length = self.lengths[car["lane"]]
            distance = length - car["position_on_lane"]
            if change or moving:
                caps[vid] = 0.5 if change and change.get("retry") and not moving else self.SPEED
                continue
            target = min(legal, key=lambda i: (abs(i - car["lane_index"]), i))
            adjacent = car["lane_index"] + (1 if target > car["lane_index"] else -1)
            # Stagger disappearing lane heads so two stopped neighbours can still merge.
            hold_distance = self.HOLD_DISTANCE + 30 * (abs(target - car["lane_index"]) - 1)
            if vid not in self.retry_holds:
                self.gate(now, vid, car, length - hold_distance, "disappearing_lane")
            if distance > hold_distance + 25:
                continue
            caps[vid] = 0 if vid in self.retry_holds else self.SPEED
            if heads.get(car["lane"]) != vid:
                continue
            self.waiting.setdefault(vid, now)
            if vid in self.retry_holds:
                # A queued follower can close the rear sweep gap after a native retry.
                # Reopen it longitudinally while keeping lateral motion locked.
                stage = length - self.staging_distance(car, legal)
                if vid not in self.gates and stage > car["position_on_lane"] + 4:
                    self.gate(now, vid, car, stage, "merge_stage")
                    self.metrics["retry_forward_stages"] += 1
                if self.gates.get(vid, {}).get("kind") == "merge_stage":
                    caps[vid] = 0.5
            # Move only the head forward, leaving its own queued follower behind.
            # This keeps the original rotated-body admission margin fully active.
            gate = self.gates.get(vid)
            if (
                gate
                and gate["kind"] == "disappearing_lane"
                and car["speed"] <= self.SPEED + 0.1
                and vid not in self.retry_holds
            ):
                self.remove_gate(vid)
                self.gate(now, vid, car, length - self.staging_distance(car, legal), "merge_stage")
            candidates[vid] = (car, adjacent, distance)
        # An aged merging head asks only upstream through traffic to leave a gap.
        # Vehicles already beyond the safe stop line finish passing normally.
        wanted = {}
        for vid, (car, _, _) in candidates.items():
            if now - self.waiting[vid] >= 10:
                wanted.setdefault(car["edge"], vid)
        for edge, leader in list(self.yields.items()):
            if (
                leader not in candidates
                and leader not in self.changing
                and leader not in self.retry_holds
            ):
                self.yields.pop(edge)
        self.yields.update({e: v for e, v in wanted.items() if e not in self.yields})
        for vid, gate in list(self.gates.items()):
            if gate["kind"] == "yield_gap" and gate["edge"] not in self.yields:
                self.remove_gate(vid)
        for vid, car in cars.items():
            if vid in disabled or car["edge"] not in self.yields or car["edge"] not in self.rules:
                continue
            _, legal = self.rules[car["edge"]]
            if car["lane_index"] not in legal:
                continue
            merge_car = cars.get(self.yields[car["edge"]])
            if not merge_car:
                continue
            stop = merge_car["position_on_lane"] - 45
            gap = stop - car["position_on_lane"]
            stopping = car["speed"] ** 2 / (2 * car["decel"]) + car["speed"] * 0.5 + 5
            if gap > stopping and vid not in self.changing:
                self.gate(now, vid, car, stop, "yield_gap")
        for vid, (car, target, distance) in candidates.items():
            if car["speed"] > self.SPEED + 0.1 or not self.admission(car, target):
                continue
            minimum = self.minimum_start_distance(car, self.rules[car["edge"]][1])
            if car["position_on_lane"] < 30 or distance + self.POSITION_EPSILON < minimum:
                continue
            boundary_key = (vid, car["edge"], target)
            if distance < minimum and boundary_key not in self.rounding_admissions:
                self.rounding_admissions.add(boundary_key)
                self.metrics["rounding_boundary_admissions"] += 1
                self.emit(
                    {
                        "event": "taper_merge_rounding_boundary",
                        "time": now,
                        "vehicle_id": vid,
                        "distance": distance,
                        "minimum_distance": minimum,
                        "position_epsilon": self.POSITION_EPSILON,
                    }
                )
            retry = vid in self.retry_holds
            stage_gate = self.gates.get(vid)
            if (
                retry
                and stage_gate
                and stage_gate["kind"] == "merge_stage"
                and car["speed"] <= 0.1
                and abs(car["position_on_lane"] - stage_gate["position"]) < 1
            ):
                # Native couldChangeLane remains false while a scheduled stop is active.
                # Release the completed longitudinal stop, retaining the zero speed cap
                # until the native lane-change state confirms a safe gap.
                self.remove_gate(vid)
                caps[vid] = 0
            if retry and (
                car["speed"] > 0.1
                or not self.c.vehicle.couldChangeLane(vid, target - car["lane_index"])
            ):
                continue
            self.remove_gate(vid)
            self.c.vehicle.setLaneChangeMode(vid, 512)
            self.c.vehicle.changeLane(vid, target, 3)
            self.retry_holds.discard(vid)
            self.changing[vid] = {
                "edge": car["edge"],
                "target": target,
                "started": now,
                "retry": retry,
            }
            if retry:
                caps[vid] = 0.5
            self.metrics["requested_lane_changes"] += 1
            self.emit(
                {
                    "event": "taper_merge_lane_requested",
                    "time": now,
                    "vehicle_id": vid,
                    "lane": car["lane"],
                    "target": target,
                    "distance": distance,
                    "minimum_change_distance": minimum,
                    "speed": car["speed"],
                    "retry": retry,
                }
            )
        for vid, change in list(self.changing.items()):
            car = cars[vid]
            if car["edge"] != change["edge"]:
                raise RuntimeError(f"Taper lane change left its road before completion: {vid}")
            if (
                now - change["started"] >= 1
                and car["lane_index"] != change["target"]
                and abs(car["lateral_speed"]) < 0.05
                and abs(car["lateral_position"]) < 0.05
            ):
                self.changing.pop(vid)
                self.c.vehicle.changeLane(vid, car["lane_index"], 0.0)
                self.retry_holds.add(vid)
                caps[vid] = 0
                self.metrics["native_unstarted_retries"] += 1
                self.emit(
                    {
                        "event": "taper_merge_native_deferred",
                        "time": now,
                        "vehicle_id": vid,
                        "edge": car["edge"],
                        "distance": self.lengths[car["lane"]] - car["position_on_lane"],
                        "reason": "cancel_unstarted_command_and_wait_at_current_lane",
                    }
                )
        self.metrics["speed_cap_steps"] += len(caps)
        self.last_caps = caps
        return caps
