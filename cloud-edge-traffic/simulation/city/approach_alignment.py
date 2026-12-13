"""Prepare legal turn lanes upstream; never start a junction change inside 60m."""

from types import SimpleNamespace

from simulation.city.taper_merge import TaperMerge
from simulation.owned_stop import insert_stop, remove_stop


class ApproachAlignment(TaperMerge):
    HOLD_DISTANCE = 100
    STAGE_DISTANCE = 80
    MIN_CHANGE_DISTANCE = 65
    COMMAND_RESERVE_DISTANCE = 5

    @staticmethod
    def extra_preparation(car, legal):
        remaining = min(abs(lane - car["lane_index"]) for lane in legal)
        return 30 * max(0, remaining - 1)

    def minimum_start_distance(self, car, legal):
        return self.MIN_CHANGE_DISTANCE + self.extra_preparation(car, legal)

    def staging_distance(self, car, legal):
        return self.STAGE_DISTANCE + self.extra_preparation(car, legal)

    def __init__(self, connection, metadata, emit, admission=None):
        def event(value):
            emit({**value, "event": value["event"].replace("taper_merge_", "approach_alignment_")})

        super().__init__(connection, metadata, event, admission)
        self.rules = {}
        self.movements = {(r["incoming"], r["outgoing"]): r["lanes"] for r in metadata["movements"]}
        self.incoming = {key[0] for key in self.movements}
        self.lengths = {
            r["id"]: connection.lane.getLength(r["id"])
            for r in metadata["lane_shapes"]
            if r["edge"] in self.incoming
        }
        self.owners, self.upstream, self.requested = {}, {}, {}
        self.yielding = {}
        self.current = {}
        self.prepared = set()

    def remove_gate(self, vid):
        gate = self.gates.pop(vid, None)
        if gate and vid in self.current:
            remove_stop(self.c, vid, gate["edge"], gate["position"], gate["lane"])

    def remove_upstream(self, vid):
        gate = self.upstream.pop(vid, None)
        if gate and vid in self.current:
            remove_stop(self.c, vid, gate["edge"], gate["position"], gate["lane"])

    def gate(self, now, vid, car, position, kind):
        # An intermediate turn lane may already be at the final preparation
        # stop. Keep it until actual lateral admission; taper-style forward
        # staging must not remove that stop and let an unaligned car creep on.
        if kind == "disappearing_lane":
            kind = "merge_stage"
        if vid in self.gates:
            return
        if position <= car["position_on_lane"] + 4:
            position = self.lengths[car["lane"]] - (
                self.minimum_start_distance(car, self.rules[car["edge"]][1])
                + self.COMMAND_RESERVE_DISTANCE
            )
        if position <= car["position_on_lane"] + 4:
            return
        insert_stop(self.c, vid, car["edge"], position, car["lane_index"], 1_000_000.0)
        self.gates[vid] = {
            "edge": car["edge"],
            "position": position,
            "lane": car["lane_index"],
            "kind": kind,
        }
        self.emit(
            {"event": "approach_alignment_gate", "time": now, "vehicle_id": vid, **self.gates[vid]}
        )

    def before_fault(self, vid):
        self.remove_upstream(vid)
        super().before_fault(vid)
        self.prepared = {key for key in self.prepared if key[0] != vid}

    def update(self, now, observations, incidents):
        cars = self.current = observations.current
        self.prepared = {
            (vid, edge) for vid, edge in self.prepared if vid in cars and cars[vid]["edge"] == edge
        }
        disabled = {i["vehicle_id"] for i in incidents if i["status"] != "cleared"}
        needs, caps = {}, {}
        for vid, car in cars.items():
            if vid in disabled or car["edge"] not in self.incoming:
                continue
            route = car["route"][car["route_index"] :]
            if len(route) < 2:
                continue
            legal = list(self.movements.get((car["edge"], route[1]), ()))
            if not legal:
                continue
            distance = self.lengths[car["lane"]] - car["position_on_lane"]
            extra = self.extra_preparation(car, legal)
            hold_distance = self.HOLD_DISTANCE + extra
            stage_distance = self.STAGE_DISTANCE + extra
            moving = abs(car["lateral_position"]) > 0.05 or abs(car["lateral_speed"]) > 0.05
            aligned = car["lane_index"] in legal and not moving
            car["junction_lane_locked"] = distance <= 150 or not aligned
            if aligned and vid not in self.changing:
                self.remove_upstream(vid)
                if self.gates.get(vid, {}).get("kind") != "yield_gap":
                    self.remove_gate(vid)
                continue
            car["alignment_managed"] = True
            needs[vid] = (car["edge"], route[1], legal)
            self.requested.setdefault(vid, now)
            if moving:
                caps[vid] = self.SPEED
                continue
            if vid not in self.gates and vid not in self.upstream and vid not in self.changing:
                if (vid, car["edge"]) in self.prepared:
                    # A three-lane turn may need a second adjacent change. Its
                    # upstream preparation remains owned until fully aligned.
                    caps[vid] = self.SPEED
                    continue
                if distance + self.POSITION_EPSILON < hold_distance:
                    self.metrics["late_approaches"] += 1
                    self.emit(
                        {
                            "event": "approach_alignment_late",
                            "time": now,
                            "vehicle_id": vid,
                            "distance": distance,
                            "speed": car["speed"],
                        }
                    )
                    raise RuntimeError("Turn-lane alignment was not prepared upstream: " + vid)
                position = self.lengths[car["lane"]] - hold_distance
                if position <= car["position_on_lane"] + 4:
                    position = self.lengths[car["lane"]] - stage_distance
                stopping = car["speed"] ** 2 / (2 * car["decel"]) + car["speed"] * 0.5 + 1
                if position - car["position_on_lane"] < stopping and distance > stage_distance:
                    # Preserve normal braking; this path must be caught upstream.
                    self.emit(
                        {
                            "event": "approach_alignment_late",
                            "time": now,
                            "vehicle_id": vid,
                            "distance": distance,
                            "speed": car["speed"],
                        }
                    )
                    self.metrics["late_approaches"] += 1
                    raise RuntimeError("Turn-lane stop lacks normal braking distance: " + vid)
                if position > car["position_on_lane"] + 4:
                    insert_stop(self.c, vid, car["edge"], position, car["lane_index"], 1_000_000.0)
                    self.upstream[vid] = {
                        "edge": car["edge"],
                        "position": position,
                        "lane": car["lane_index"],
                    }
                    self.prepared.add((vid, car["edge"]))
        self.requested = {v: t for v, t in self.requested.items() if v in needs}
        heads = {
            lane: max(ids, key=lambda v: cars[v]["position_on_lane"])
            for lane, ids in observations.lanes.items()
            if ids
        }
        for edge, owner in list(self.owners.items()):
            if owner not in needs and owner not in self.changing:
                self.owners.pop(edge)
        for vid in sorted(
            needs,
            key=lambda v: (not cars[v].get("is_tow", v.startswith("tow-")), self.requested[v], v),
        ):
            edge = needs[vid][0]
            if (
                edge not in self.owners
                and heads.get(cars[vid]["lane"]) == vid
                and vid not in disabled
            ):
                self.owners[edge] = vid
        owners = set(self.owners.values())
        self.rules = {
            edge: (needs[v][1], needs[v][2]) for edge, v in self.owners.items() if v in needs
        }
        for vid in owners:
            if vid in self.upstream:
                self.remove_upstream(vid)
                self.gate(
                    now,
                    vid,
                    cars[vid],
                    self.lengths[cars[vid]["lane"]]
                    - (self.STAGE_DISTANCE + self.extra_preparation(cars[vid], needs[vid][2])),
                    "merge_stage",
                )
            car = cars[vid]
            distance = self.lengths[car["lane"]] - car["position_on_lane"]
            minimum = self.minimum_start_distance(car, needs[vid][2])
            gate = self.gates.get(vid)
            if (
                gate
                and gate["kind"] == "merge_stage"
                and car["speed"] < 0.1
                and abs(car["position_on_lane"] - gate["position"]) < 1
                and distance > minimum + self.COMMAND_RESERVE_DISTANCE + 5
                and not self.admission(
                    car,
                    car["lane_index"]
                    + (
                        1
                        if min(needs[vid][2], key=lambda i: abs(i - car["lane_index"]))
                        > car["lane_index"]
                        else -1
                    ),
                )
                and vid not in self.changing
            ):
                # Normal braking may leave a yielding neighbour too close
                # behind. Advance the owner longitudinally by at most 15m,
                # Keep 5m before the 65m admission bound: a deferred native
                # command takes 1s to detect, then needs normal braking room.
                self.remove_gate(vid)
                self.gate(
                    now,
                    vid,
                    car,
                    self.lengths[car["lane"]] - minimum - self.COMMAND_RESERVE_DISTANCE,
                    "merge_stage",
                )
                self.metrics["gap_opening_stages"] += 1
                self.emit(
                    {
                        "event": "approach_alignment_gap_stage",
                        "time": now,
                        "vehicle_id": vid,
                        "from_distance": distance,
                        "to_distance": minimum + self.COMMAND_RESERVE_DISTANCE,
                    }
                )
        selected = {v: c for v, c in cars.items() if v not in needs or v in owners}
        proxy = SimpleNamespace(
            current=selected,
            lanes={
                lane: [v for v in ids if v in selected]
                for lane, ids in observations.lanes.items()
                if any(v in selected for v in ids)
            },
        )
        caps.update(super().update(now, proxy, disabled, present_ids=cars))
        self.yielding = {}
        # Hold the owner's own followers so its rear sweep stays clear.
        # Target-lane neighbours already alongside must finish passing;
        # inherited yield_gap stops ask only safely distant traffic to wait.
        for edge, owner in self.owners.items():
            if owner not in cars or owner not in needs:
                continue
            lead = cars[owner]
            for vid, car in cars.items():
                if (
                    vid != owner
                    and car["edge"] == edge
                    and car["position_on_lane"] < lead["position_on_lane"]
                    and car["lane_index"] == lead["lane_index"]
                    and abs(car["lateral_position"]) < 0.05
                    and abs(car["lateral_speed"]) < 0.05
                    and vid not in disabled
                ):
                    caps[vid] = 0
                    self.yielding[vid] = owner
                    self.metrics["cooperative_yield_steps"] += 1
        for vid in needs:
            cars[vid]["junction_lane_locked"] = True
            moving = (
                abs(cars[vid]["lateral_position"]) > 0.05 or abs(cars[vid]["lateral_speed"]) > 0.05
            )
            if (
                cars[vid]["lane_index"] not in needs[vid][2]
                and not moving
                and vid not in self.changing
                and vid not in self.gates
                and vid not in self.upstream
                and not (vid in self.retry_holds and caps.get(vid) == 0)
            ):
                raise RuntimeError("Unaligned vehicle lacks its upstream holding stop: " + vid)
            if vid not in owners:
                cars[vid]["lane_change_admitted"] = False
                if (
                    self.lengths[cars[vid]["lane"]] - cars[vid]["position_on_lane"]
                    <= self.HOLD_DISTANCE + self.extra_preparation(cars[vid], needs[vid][2]) + 25
                ):
                    caps[vid] = self.SPEED
        for vid in list(self.upstream):
            if vid not in needs:
                self.remove_upstream(vid)
        self.last_caps = caps
        return caps

    def snapshot(self):
        rows = {
            **super().snapshot(),
            **{
                v: {"stage": "alignment_yield", "leader_id": owner, "speed_ceiling_mps": 0}
                for v, owner in self.yielding.items()
            },
            **{
                v: {
                    "stage": "alignment_wait",
                    "lane": g["lane"],
                    "stop_position": g["position"],
                    "speed_ceiling_mps": self.last_caps.get(v),
                }
                for v, g in self.upstream.items()
            },
        }
        for owner in self.owners.values():
            if owner in rows and owner in self.current:
                car = self.current[owner]
                rows[owner].update(
                    raw_distance_to_end_m=self.lengths[car["lane"]] - car["position_on_lane"],
                    lane_change_admitted=car.get("lane_change_admitted", False),
                    retry_holding=owner in self.retry_holds,
                    minimum_change_distance_m=self.minimum_start_distance(
                        car, self.rules[car["edge"]][1]
                    ),
                )
        return rows
