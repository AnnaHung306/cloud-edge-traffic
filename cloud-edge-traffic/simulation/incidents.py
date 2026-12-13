"""Physical stopped vehicle, real tow vehicle, safe merging and route changes."""

from simulation.city.maneuvers import ENTRY_STRAIGHT_METRES, lane_change_locked
from simulation.incident_policy import RandomIncidents, prepare_incidents
from simulation.rescue_access import reachable_staging


class IncidentManager:
    def __init__(
        self, connection, metadata, config, emit, observations, before_breakdown=lambda v: None
    ):
        self.c, self.metadata, self.config, self.emit = connection, metadata, config, emit
        self.config = prepare_incidents(config)
        self.random_events = RandomIncidents(self.config, metadata.get("step_seconds", 1))
        self.items = []
        self.rerouted = set()
        self.merge_requests = 0
        self.attempted = set()
        self.plans = {}
        self.route_notices = {}
        self.notice_receivers = set()
        self.observations = observations
        self.lengths = {}
        self.merge_pending = {}
        self.merged = set()
        self.before_breakdown = before_breakdown

    def lane_length(self, lane):
        if lane not in self.lengths:
            self.lengths[lane] = self.c.lane.getLength(lane)
        return self.lengths[lane]

    def log(self, now, event, **data):
        self.emit({"time": now, "event": event, **data})

    def candidates(self):
        candidates = []
        for v, car in self.observations.current.items():
            if not v.startswith("v"):
                continue
            edge = car["edge"]
            if edge.startswith(":"):
                continue
            p = car["position_on_lane"]
            speed = car["speed"]
            stop = p + speed * speed / (2 * car["decel"]) + 12
            minimum = ENTRY_STRAIGHT_METRES if self.metadata.get("regions") else 20
            if minimum < p and stop < self.lane_length(car["lane"]) - 25:
                candidates.append((v, edge, stop))
        return candidates

    def update(self, now):
        c = self.c
        for v in self.merge_pending:
            if v in self.observations.current:
                self.observations.current[v]["manual_lane_request_active"] = True
        for v, pending in list(self.merge_pending.items()):
            old_lane, incident_id = pending
            car = self.observations.current.get(v)
            if not car:
                self.merge_pending.pop(v)
            elif (
                car["lane"] != old_lane
                and car["edge"] == old_lane.rsplit("_", 1)[0]
                and abs(car["lateral_position"]) < 0.05
                and abs(car["lateral_speed"]) < 0.05
            ):
                self.merged.add(v)
                self.merge_pending.pop(v)
                self.log(
                    now,
                    "merge_completed",
                    vehicle_id=v,
                    incident_id=incident_id,
                    from_lane=old_lane,
                    to_lane=car["lane"],
                )
                self.item(incident_id)["local_merged_vehicles"] += 1
        if (
            self.config.get("incident_mode") != "off"
            and len(self.items) < self.config["max_incidents"]
        ):
            candidates = self.candidates()
            chosen = self.random_events.choose(candidates, now, self.items)
            if chosen:
                v, edge, pos = chosen
                lane = c.vehicle.getLaneID(v)
                self.before_breakdown(v)
                c.vehicle.setStop(
                    v, edge, pos=pos, laneIndex=c.vehicle.getLaneIndex(v), duration=100000.0
                )
                road = next(e for e in self.metadata["edges"] if e["id"] == edge)
                junction = (
                    road["source"]
                    if road["source"] in self.metadata["junctions"]
                    else road["next_junction"]
                )
                self.items.append(
                    {
                        "incident_id": f"breakdown-{len(self.items) + 1:03}",
                        "event_type": "vehicle_breakdown",
                        "trigger": "random_probability",
                        "incident_seed": self.config["incident_seed"],
                        "local_merge_requests": 0,
                        "local_merged_vehicles": 0,
                        "vehicle_id": v,
                        "edge": edge,
                        "lane": lane,
                        "position": round(pos, 2),
                        "intersection_id": junction,
                        "lane_index": c.vehicle.getLaneIndex(v),
                        "road_lanes": road["lanes"],
                        "status": "braking",
                        "created_at": now,
                        "tow_id": None,
                    }
                )
                self.log(now, "breakdown_braking", **self.items[-1])
        for item in self.items:
            v = item["vehicle_id"]
            ids = set(c.vehicle.getIDList())
            if item["status"] == "braking" and v in ids and c.vehicle.isStopped(v):
                item.update(status="reported", reported_at=now)
                item["x"], item["y"] = c.vehicle.getPosition(v)
                self.log(now, "rescue_requested", **item)
            if item["status"] in ("reported", "dispatched", "on_scene"):
                if now % 5 == 0 and item["incident_id"] in self.plans:
                    self.divert(now, item)
                tow = item.get("tow_id")
                if (
                    tow in ids
                    and item["status"] == "dispatched"
                    and c.vehicle.getRoadID(tow) == item["edge"]
                ):
                    position = c.vehicle.getLanePosition(tow)
                    gap = item["position"] - position
                    car = self.observations.current.get(tow)
                    staging = (
                        reachable_staging(item, car, c.vehicle.isStopped(tow)) if car else None
                    )
                    if staging:
                        c.vehicle.replaceStop(
                            tow,
                            0,
                            item["edge"],
                            pos=position,
                            laneIndex=car["lane_index"],
                            duration=100000.0,
                        )
                        item.update(staging)
                        self.log(now, "tow_reachable_staging_planned", **item)
                    if (
                        car is not None
                        and abs(car["lateral_position"]) < 0.05
                        and abs(car["lateral_speed"]) < 0.05
                        and c.vehicle.getSpeed(tow) < 0.1
                        and not c.vehicle.isStopped(tow)
                        and 12.5 < gap <= 150
                        and not item.get("tow_staging_position")
                    ):
                        others = [
                            car
                            for vid, car in self.observations.current.items()
                            if vid != tow
                            and car["lane"] == item["lane"]
                            and position < car["position_on_lane"] <= item["position"] + 1
                        ]
                        if others and all(car["speed"] < 0.1 for car in others):
                            # Park at the physically reachable queue tail; preserve the real vehicle.
                            c.vehicle.replaceStop(
                                tow,
                                0,
                                item["edge"],
                                pos=position,
                                laneIndex=car["lane_index"],
                                duration=100000.0,
                            )
                            item.update(
                                tow_staging_position=position,
                                crew_walk_distance_m=round(
                                    (
                                        (item["x"] - car["position"][0]) ** 2
                                        + (item["y"] - car["position"][1]) ** 2
                                    )
                                    ** 0.5,
                                    3,
                                ),
                                rescue_access="park_and_walk",
                                crew_walk_speed_mps=1.4,
                                tow_actual_staging_lane=car["lane_index"],
                                staging_reason="stationary_queue_near_incident",
                            )
                            self.log(now, "tow_staging_planned", **item)
                    if (
                        item.get("tow_staging_position")
                        and c.vehicle.isStopped(tow)
                        and "crew_departed_at" not in item
                    ):
                        item.update(
                            crew_departed_at=now,
                            crew_arrival_at=now + item["crew_walk_distance_m"] / 1.4,
                        )
                        self.log(now, "crew_walk_started", **item)
                if (
                    tow in ids
                    and item["status"] == "dispatched"
                    and c.vehicle.getRoadID(tow) == item["edge"]
                    and c.vehicle.isStopped(tow)
                    and abs(
                        c.vehicle.getLanePosition(tow)
                        - item.get("tow_staging_position", item["tow_stop_position"])
                    )
                    < 1
                    and now >= item.get("crew_arrival_at", now)
                    and (not item.get("tow_staging_position") or "crew_departed_at" in item)
                ):
                    item.update(status="on_scene", on_scene_at=now)
                    self.log(now, "tow_on_scene", **item)
                if item["status"] == "on_scene" and now - item["on_scene_at"] >= 20:
                    c.vehicle.resume(v)
                    c.vehicle.setMaxSpeed(v, 13.89)
                    if tow in ids and c.vehicle.isStopped(tow):
                        c.vehicle.resume(tow)
                    item.update(status="cleared", cleared_at=now)
                    for other in c.vehicle.getIDList():
                        if other.startswith("v"):
                            c.vehicle.setAdaptedTraveltime(other, item["edge"], None)
                    self.log(now, "incident_cleared", **item)

    def item(self, incident_id):
        return next(i for i in self.items if i["incident_id"] == incident_id)

    def dispatch(self, now, requests):
        for req in requests:
            item = next((x for x in self.items if x["incident_id"] == req["request_id"]), None)
            if not item:
                continue
            self.plans[req["request_id"]] = req
            if item["status"] == "braking":
                self.divert(now, item)
            if item["status"] != "reported":
                continue
            c = self.c
            options = [
                c.simulation.findRoute(base, item["edge"], vType="tow")
                for base in self.metadata.get("tow_bases", ["W1_J1"])
            ]
            available = [r for r in options if r.edges]
            if not available:
                self.log(now, "tow_route_unavailable", incident_id=item["incident_id"])
                continue
            route = min(available, key=lambda r: r.travelTime)
            if not route.edges:
                self.log(now, "tow_route_unavailable", incident_id=item["incident_id"])
                continue
            rid = "tow-route-" + item["incident_id"]
            tid = "tow-" + item["incident_id"]
            c.route.add(rid, list(route.edges))
            c.vehicle.add(tid, rid, typeID="tow", depart="now", departLane="best", departSpeed="0")
            # Stop beside the disabled car where possible; a point obstruction is not an edge closure.
            c.vehicle.setStop(
                tid,
                item["edge"],
                pos=max(8, item["position"] - 12),
                laneIndex=(item["lane_index"] + 1) % item["road_lanes"],
                duration=100000.0,
            )
            item.update(
                status="dispatched",
                tow_id=tid,
                dispatched_at=now,
                tow_stop_position=max(8, item["position"] - 12),
                tow_target_lane=(item["lane_index"] + 1) % item["road_lanes"],
                rescue_access="direct_stop",
            )
            self.log(now, "tow_dispatched", **item)

    def accept_notices(self, now, notices):
        for notice in notices:
            if notice["valid_until"] < now:
                continue
            self.route_notices[notice["incident_id"]] = notice
            key = (notice["incident_id"], notice["receiver"])
            if key not in self.notice_receivers:
                self.notice_receivers.add(key)
                self.log(now, "regional_notice_received", **notice)

    def divert(self, now, item):
        c = self.c
        for v, car in self.observations.current.items():
            if not v.startswith("v") or v == item["vehicle_id"]:
                continue
            edge = car["edge"]
            if edge.startswith(":"):
                continue
            before = list(car["route"])
            remaining = before[car["route_index"] :]
            if item["edge"] not in remaining:
                continue
            if edge == item["edge"]:
                if (
                    car["lane"] == item["lane"]
                    and car["position_on_lane"] < item["position"] - 8
                    and not lane_change_locked(car, self.metadata)
                ):
                    other_lanes = self.plans[item["incident_id"]]["merge_lanes"]
                    remaining = car["route"][car["route_index"] :]
                    if (
                        len(remaining) > 1
                        and self.lane_length(car["lane"]) - car["position_on_lane"] < 130
                    ):
                        legal = next(
                            (
                                m["lanes"]
                                for m in self.metadata["movements"]
                                if m["incoming"] == edge and m["outgoing"] == remaining[1]
                            ),
                            None,
                        )
                        if legal is not None:
                            other_lanes = [i for i in other_lanes if i in legal]
                    if other_lanes and (
                        self.metadata.get("safety_profile") != "merge_safe"
                        or (
                            car.get("lane_change_admitted", False)
                            and not car.get("lateral_peer_locked")
                        )
                    ):
                        target = min(other_lanes, key=lambda lane: abs(lane - car["lane_index"]))
                        c.vehicle.changeLane(v, target, 5)
                        self.merge_requests += 1
                        self.merge_pending[v] = (car["lane"], item["incident_id"])
                        car["manual_lane_request_active"] = True
                        item["local_merge_requests"] += 1
                        self.log(
                            now,
                            "merge_requested",
                            vehicle_id=v,
                            incident_id=item["incident_id"],
                            target_lane=target,
                        )
                continue
            if bool(self.metadata.get("regions")) and self.config.get("coordination") == "global":
                # The city planner owns far reroutes and preserves the current approach turn.
                continue
            if (item["incident_id"], v) in self.attempted:
                continue
            if self.config["mode"] in ("cloud", "reservation"):
                notice = self.route_notices.get(item["incident_id"])
                if not notice or notice["valid_until"] < now:
                    continue
            else:
                road = next(e for e in self.metadata["edges"] if e["id"] == edge)
                if road.get("next_junction") != item["intersection_id"]:
                    continue
            # Avoid last-second rerouting inside a junction approach.
            if self.lane_length(car["lane"]) - car["position_on_lane"] < 80:
                continue
            self.attempted.add((item["incident_id"], v))
            c.vehicle.setAdaptedTraveltime(
                v, item["edge"], self.plans[item["incident_id"]]["penalty_seconds"]
            )
            c.vehicle.rerouteTraveltime(v, currentTravelTimes=False)
            after = list(c.vehicle.getRoute(v))
            car["route"] = tuple(after)
            if before != after:
                self.rerouted.add(v)
                self.log(
                    now,
                    "detour_applied",
                    vehicle_id=v,
                    incident_id=item["incident_id"],
                    before=before,
                    after=after,
                )

    def snapshot(self):
        return [dict(i) for i in self.items]

    def settings(self):
        return {
            k: self.config[k]
            for k in (
                "incident_seed",
                "incident_seed_source",
                "max_incidents",
                "breakdown_rate",
                "incident_mode",
            )
        }

    def summary(self):
        return {
            **self.settings(),
            "incidents": self.snapshot(),
            "breakdowns": len(self.items),
            "cleared": sum(i["status"] == "cleared" for i in self.items),
            "detoured_vehicles": len(self.rerouted),
            "merge_requests": self.merge_requests,
            "merged_vehicles": len(self.merged),
            "probability_unit": "eligible vehicle per simulated second",
            "random_trials": self.random_events.trials,
            "event_cooldown_seconds": 30,
            "regional_notice_receivers": len(self.notice_receivers),
        }
