"""Per-vehicle admission leases. No traffic-signal phases exist in this controller."""

import math
from collections import Counter

from services.edge.guidance import service_requests
from services.edge.scheduler import IntersectionScheduler
from services.edge.trajectory import arrival_seconds, arrival_speed
from shared.protocol import ReservationRequest


class ReservationController:
    def __init__(self, junction, cloud_url=None):
        self.junction, self.cloud_url = junction, cloud_url
        self.run_id = None
        self.last = {}
        self.retired_runs = set()

    def reset(self, report):
        if report["run_id"] in self.retired_runs:
            raise ValueError("retired experiment")
        if self.run_id is not None:
            self.retired_runs.add(self.run_id)
        self.run_id = report["run_id"]
        self.topology = report["reservation_topology"]
        self.rows = self.topology["movements"]
        self.zones = {k: frozenset(m["zones"]) for k, m in self.rows.items()}
        self.scheduler = IntersectionScheduler(
            self.junction, safety_buffer_ms=1000, slot_step_ms=500, movement_zones=self.zones
        )
        self.tickets = {}
        self.sequence = 0
        self.metrics = Counter()
        self.last_time = -1

    def conflicting(self, a, b):
        return bool(self.zones[a] & self.zones[b])

    def step(self, report, advisory=None):
        if report.get("intersection_id") != self.junction:
            raise ValueError("wrong intersection")
        if report.get("run_id") != self.run_id:
            self.reset(report)
        now = round(float(report["simulation_time"]) * 1000)
        if now < self.last_time:
            raise ValueError("stale simulation report")
        self.last_time = now
        changes = []
        cleared = []
        for progress in report.get("progress", []):
            vid = progress["vehicle_id"]
            tid = progress["ticket_id"]
            ticket = self.tickets.get(vid)
            if progress["state"] == "cleared":
                if ticket and ticket["ticket_id"] == tid:
                    self.scheduler.cancel(tid)
                    self.tickets.pop(vid)
                    self.metrics["cleared"] += 1
                    changes.append(
                        {
                            "event": "reservation_cleared",
                            "time": now / 1000,
                            **ticket,
                            "clear_reason": progress.get("reason"),
                        }
                    )
                cleared.append(tid)
                continue
            if ticket is None:
                if progress["movement_id"] not in self.rows:
                    raise ValueError("unknown recovered movement")
                ticket = {
                    **progress,
                    "slot_start_ms": now,
                    "slot_end_ms": now + 1000,
                    "original_end_ms": now + 1000,
                    "entry_target_ms": now,
                    "release_at_ms": now,
                    "state": "committed",
                }
                self.tickets[vid] = ticket
                self.metrics["recovered_occupancy"] += 1
            if ticket["ticket_id"] != tid:
                raise ValueError("physical lease mismatch")
            if ticket["state"] != "committed":
                ticket["state"] = "committed"
            ticket["physical_state"] = progress["state"]
            extended = max(ticket["slot_end_ms"], now + 1000)
            if extended > ticket["slot_end_ms"]:
                ticket["slot_end_ms"] = extended
                self.metrics["extensions"] += 1
                changes.append({"event": "reservation_extended", "time": now / 1000, **ticket})
            self.scheduler.hold(tid, extended)
        cars = {car["vehicle_id"]: car for car in report.get("approaching", [])}
        for ticket in self.tickets.values():
            if ticket["state"] == "committed":
                extended = max(ticket["slot_end_ms"], now + 1000)
                if extended > ticket["slot_end_ms"]:
                    ticket["slot_end_ms"] = extended
                    self.metrics["extensions"] += 1
                    changes.append({"event": "reservation_extended", "time": now / 1000, **ticket})
                self.scheduler.hold(ticket["ticket_id"], extended)
        for vid, ticket in list(self.tickets.items()):
            if ticket["state"] == "committed":
                continue
            car = cars.get(vid)
            if (
                car is None
                or car.get("movement_id") != ticket["movement_id"]
                or not car["lane_ready"]
                or car.get("disabled")
                or now > ticket["release_at_ms"] + 500
            ):
                self.scheduler.cancel(ticket["ticket_id"])
                self.tickets.pop(vid)
                self.metrics["cancelled_before_commit"] += 1
        advice = advisory or {}
        ranked = sorted(
            cars.values(),
            key=lambda car: (
                -(
                    car["waiting"]
                    + 30 * car.get("is_tow", False)
                    - float(advice.get("outgoing_penalties", {}).get(car["outgoing"], 0))
                ),
                car["distance"],
                car["vehicle_id"],
            ),
        )
        for car in ranked:
            vid = car["vehicle_id"]
            key = car.get("movement_id")
            if (
                vid in self.tickets
                or not car["lane_head"]
                or not car["lane_ready"]
                or not key
                or car["distance"] > 30
                or not car["receiving_space"]
                or not car.get("local_clearance_ready", True)
                or car.get("disabled")
            ):
                continue
            row = self.rows[key]
            self.sequence += 1
            tid = f"{self.run_id}:{self.junction}:{self.sequence}:{vid}"
            # Reserve the launch corridor AND complete crossing, including acceleration from rest.
            approach = car["distance"] / 5 + 5 / float(car["accel"])
            duration = int(math.ceil((approach + row["path_length"] / 3 + 5) * 2) * 500)
            req = ReservationRequest(tid, vid, self.junction, key, now + 500, now + 12500, duration)
            decision = self.scheduler.reserve(req, now, "signal-free-edge")
            if not decision.accepted:
                self.metrics["no_safe_slot"] += 1
                continue
            ticket = {
                "ticket_id": tid,
                "vehicle_id": vid,
                "movement_id": key,
                "slot_start_ms": decision.start_ms,
                "release_at_ms": decision.start_ms,
                "slot_end_ms": decision.end_ms,
                "original_end_ms": decision.end_ms,
                "entry_target_ms": decision.start_ms + int(math.ceil(approach * 2) * 500),
                "state": "booked",
            }
            self.tickets[vid] = ticket
            self.metrics["granted"] += 1
            changes.append({"event": "reservation_granted", "time": now / 1000, **ticket})
        commands = []
        for car in cars.values():
            vid = car["vehicle_id"]
            ticket = self.tickets.get(vid)
            action = "HOLD"
            reason = "await_safe_slot"
            if ticket and ticket["state"] == "booked" and now >= ticket["release_at_ms"]:
                others = [
                    t
                    for other, t in self.tickets.items()
                    if other != vid and t["state"] == "committed"
                ]
                occupied = any(
                    self.conflicting(ticket["movement_id"], t["movement_id"]) for t in others
                )
                if (
                    occupied
                    or not car["receiving_space"]
                    or not car.get("local_clearance_ready", True)
                ):
                    self.scheduler.cancel(ticket["ticket_id"])
                    self.tickets.pop(vid)
                    self.metrics["blocked_by_physical_occupancy"] += 1
                    changes.append(
                        {
                            "event": "reservation_replanned",
                            "time": now / 1000,
                            **ticket,
                            "reason": "occupied_or_exit_blocked",
                        }
                    )
                    ticket = None
                else:
                    ticket["state"] = "committed"
                    ticket["committed_at_ms"] = now
                    ticket["entry_target_ms"] = now + int(
                        math.ceil(
                            (
                                arrival_seconds(
                                    car["distance"], car["speed"], car["accel"], car["decel"]
                                )
                                + 0.5
                            )
                            * 2
                        )
                        * 500
                    )
                    self.metrics["committed"] += 1
                    changes.append({"event": "reservation_committed", "time": now / 1000, **ticket})
            if ticket and ticket["state"] == "committed":
                action, reason = "ENTER", "exclusive_spacetime_lease"
            elif not car["lane_ready"]:
                action, reason = "CHANGE_LANE", "align_with_reserved_movement"
            elif ticket:
                reason = "wait_assigned_time"
            ceiling = (
                arrival_speed(
                    car["distance"],
                    car["speed"],
                    (ticket["entry_target_ms"] - now) / 1000,
                    car["accel"],
                    car["decel"],
                )
                if action == "ENTER"
                else min(5.0, math.sqrt(2 * car["decel"] * max(0, car["distance"] - 5)))
            )
            commands.append(
                {
                    "command_id": f"{self.junction}:{now}:{vid}",
                    "vehicle_id": vid,
                    "intersection_id": self.junction,
                    "issued_at": now / 1000,
                    "valid_until": now / 1000 + 2,
                    "action": action,
                    "reason": reason,
                    "permission": "reserved_entry"
                    if action == "ENTER"
                    else "hold_before_conflict_zone",
                    "target_lane": car["target_lane"],
                    "allowed_lanes": car["allowed_lanes"],
                    "next_edge": car["outgoing"],
                    "turn": car["turn"],
                    "distance": car["distance"],
                    "speed_ceiling_mps": round(ceiling, 3),
                    "accel_limit_mps2": car["accel"],
                    "crossing_speed_mps": 5.0,
                    "reservation": dict(ticket) if ticket else None,
                }
            )
        result = {
            "kind": "reservation",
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
