"""Per-car leases with same-path following and bounded conflicting-demand fairness."""

import math

from services.edge.following import approach_ceiling, following_clear, parallel_clear
from services.edge.guidance import service_requests
from services.edge.reservation_legacy import ReservationController as LegacyController
from services.edge.trajectory import arrival_seconds


class FollowingController(LegacyController):
    def blocked(self, car, now, cars):
        key = car.get("movement_id")
        others = [t for v, t in self.tickets.items() if v != car["vehicle_id"]]
        compatible = []
        for ticket in others:
            if parallel_clear(key, ticket["movement_id"], car, ticket, self.rows):
                continue
            if not self.conflicting(key, ticket["movement_id"]):
                continue
            if key != ticket["movement_id"]:
                return "conflicting_path_occupied"
            if ticket["state"] != "committed" or not following_clear(car, ticket):
                return "same_path_headway"
            compatible.append(ticket)
        if compatible and any(
            other.get("movement_id")
            and other["movement_id"] != key
            and not parallel_clear(key, other["movement_id"], car, other, self.rows)
            and self.conflicting(key, other["movement_id"])
            and other["lane_head"]
            and other["lane_ready"]
            and other["receiving_space"]
            and other.get("local_clearance_ready", True)
            and not other.get("disabled")
            and other["distance"] <= self.admission_radius
            and self.head_wait_since.get(other["vehicle_id"], now) <= now - 10
            for other in cars.values()
        ):
            return "yield_to_conflicting_waiter"
        return None

    def step(self, report, advisory=None):
        if report.get("intersection_id") != self.junction:
            raise ValueError("wrong intersection")
        if report.get("run_id") != self.run_id:
            self.reset(report)
            self.head_wait_since = {}
        predictive = report.get("reservation_policy") in ("advance", "hybrid")
        self.admission_radius = getattr(self, "entry_radius", 45) if predictive else 30
        release_delay = 0 if predictive else 500
        now = round(float(report["simulation_time"]) * 1000)
        if now < self.last_time:
            raise ValueError("stale simulation report")
        self.last_time = now
        changes, cleared = [], []
        for progress in report.get("progress", []):
            vid, tid = progress["vehicle_id"], progress["ticket_id"]
            ticket = self.tickets.get(vid)
            if progress["state"] == "cleared":
                if ticket and ticket["ticket_id"] == tid:
                    self.tickets.pop(vid)
                    self.metrics["cleared"] += 1
                    changes.append({"event": "reservation_cleared", "time": now / 1000, **ticket})
                cleared.append(tid)
                continue
            if ticket and ticket["ticket_id"] != tid:
                raise ValueError("physical lease mismatch")
            if ticket is None:
                if progress["movement_id"] not in self.rows:
                    raise ValueError("unknown recovered movement")
                ticket = {
                    **progress,
                    "state": "committed",
                    "slot_start_ms": now,
                    "release_at_ms": now,
                    "entry_target_ms": now,
                    "slot_end_ms": now + 1000,
                    "crossing_speed_mps": self.rows[progress["movement_id"]].get(
                        "speed_limit", 5.0
                    ),
                }
                self.tickets[vid] = ticket
                self.metrics["recovered_occupancy"] += 1
            ticket.update(
                {
                    k: progress[k]
                    for k in (
                        "front_progress_m",
                        "speed",
                        "length",
                        "width",
                        "parallel_ready",
                        "parallel_pose",
                    )
                    if k in progress
                }
            )
            ticket["physical_state"] = progress["state"]
            ticket["state"] = "committed"
            ticket["slot_end_ms"] = max(ticket["slot_end_ms"], now + 1000)
        cars = {c["vehicle_id"]: c for c in report.get("approaching", [])}
        eligible_heads = {
            v
            for v, car in cars.items()
            if car["lane_head"]
            and car["lane_ready"]
            and car.get("movement_id")
            and car["distance"] <= self.admission_radius
            and car["receiving_space"]
            and car.get("local_clearance_ready", True)
            and not car.get("disabled")
            and self.tickets.get(v, {}).get("state") != "committed"
        }
        self.head_wait_since = {v: self.head_wait_since.get(v, now / 1000) for v in eligible_heads}
        advice = advisory or {}
        ranked = sorted(
            cars.values(),
            key=lambda c: (
                -(
                    now / 1000
                    - self.head_wait_since.get(c["vehicle_id"], now / 1000)
                    + 30 * c.get("is_tow", False)
                    - float(advice.get("outgoing_penalties", {}).get(c["outgoing"], 0))
                ),
                c["distance"],
                c["vehicle_id"],
            ),
        )
        reasons = {}
        for car in ranked:
            vid, key = car["vehicle_id"], car.get("movement_id")
            ticket = self.tickets.get(vid)
            if ticket and ticket["state"] == "committed":
                continue
            reason = (
                "disabled"
                if car.get("disabled")
                else "align_with_reserved_movement"
                if not car["lane_ready"] or not key
                else "approach_at_road_limit"
                if car["distance"] > self.admission_radius
                else "follow_lane_head"
                if not car["lane_head"]
                else "exit_has_no_physical_space"
                if not car["receiving_space"]
                else "lateral_clearance"
                if not car.get("local_clearance_ready", True)
                else self.blocked(car, now / 1000, cars)
            )
            if reason:
                reasons[vid] = reason
                self.metrics["hold_" + reason] += 1
                if ticket:
                    self.tickets.pop(vid)
                    changes.append(
                        {
                            "event": "reservation_replanned",
                            "time": now / 1000,
                            **ticket,
                            "reason": reason,
                        }
                    )
                continue
            if ticket is None:
                self.sequence += 1
                cap = self.rows[key].get("speed_limit", 5.0)
                travel = arrival_seconds(
                    car["distance"], car["speed"], car["accel"], car["decel"], cap=cap
                )
                ticket = {
                    "ticket_id": f"{self.run_id}:{self.junction}:{self.sequence}:{vid}",
                    "vehicle_id": vid,
                    "movement_id": key,
                    "slot_start_ms": now + release_delay,
                    "release_at_ms": now + release_delay,
                    "entry_target_ms": now + release_delay + math.ceil(travel * 2) * 500,
                    "slot_end_ms": now
                    + release_delay
                    + math.ceil((travel + self.rows[key]["path_length"] / cap + 5) * 2) * 500,
                    "crossing_speed_mps": cap,
                    "state": "booked",
                }
                ticket["original_end_ms"] = ticket["slot_end_ms"]
                self.tickets[vid] = ticket
                self.metrics["granted"] += 1
                changes.append({"event": "reservation_granted", "time": now / 1000, **ticket})
            if now >= ticket["release_at_ms"]:
                ticket["state"], ticket["committed_at_ms"] = "committed", now
                ticket["front_progress_m"], ticket["speed"], ticket["length"] = (
                    -car["distance"],
                    car["speed"],
                    car.get("length", 7.8),
                )
                self.metrics["committed"] += 1
                ticket["parallel_ready"] = car.get("parallel_ready", False)
                ticket["parallel_pose"] = car.get("parallel_pose", {})
                ticket["width"] = car.get("width", 99)
                changes.append({"event": "reservation_committed", "time": now / 1000, **ticket})
        commands = []
        for car in cars.values():
            ticket = self.tickets.get(car["vehicle_id"])
            enter = ticket is not None and ticket["state"] == "committed"
            action = "ENTER" if enter else "CHANGE_LANE" if not car["lane_ready"] else "HOLD"
            commands.append(
                {
                    "command_id": f"{self.junction}:{now}:{car['vehicle_id']}",
                    "vehicle_id": car["vehicle_id"],
                    "intersection_id": self.junction,
                    "issued_at": now / 1000,
                    "valid_until": now / 1000 + 2,
                    "action": action,
                    "reason": "same_path_safe_following_lease"
                    if enter
                    else reasons.get(car["vehicle_id"], "wait_assigned_time"),
                    "permission": "reserved_entry" if enter else "hold_before_conflict_zone",
                    "target_lane": car["target_lane"],
                    "allowed_lanes": car["allowed_lanes"],
                    "next_edge": car["outgoing"],
                    "turn": car["turn"],
                    "distance": car["distance"],
                    "head_wait_seconds": max(
                        0, now / 1000 - self.head_wait_since.get(car["vehicle_id"], now / 1000)
                    ),
                    "speed_ceiling_mps": ticket["crossing_speed_mps"]
                    if enter
                    else approach_ceiling(car),
                    "accel_limit_mps2": car["accel"],
                    "crossing_speed_mps": self.rows.get(car.get("movement_id"), {}).get(
                        "speed_limit", 5.0
                    ),
                    "reservation": dict(ticket) if ticket else None,
                }
            )
        result = {
            "kind": "reservation",
            "policy": "convoy",
            "source": advice.get("source", "edge-reservation"),
            "version": self.sequence,
            "peer_count": advice.get("peer_count", 0),
            "vehicle_commands": commands,
            "slots": [dict(t) for t in self.tickets.values()],
            "changes": changes,
            "acknowledged_clears": cleared,
            "service_requests": service_requests(report),
            "route_notices": advice.get("route_notices", []),
            "metrics": dict(self.metrics),
            "cloud_advice": advice,
        }
        self.last = {
            "report": {k: v for k, v in report.items() if k != "reservation_topology"},
            "decision": result,
        }
        return result
