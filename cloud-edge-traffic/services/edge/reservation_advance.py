"""Rolling advance appointments; physical entry remains a separately checked lease."""

import heapq
import math

from services.edge.advance_trajectory import earliest, pace
from services.edge.reservation_following import FollowingController


class AdvanceController(FollowingController):
    def reset(self, report):
        super().reset(report)
        self.appointments = {}
        self.first_seen = {}
        self.plan_sequence = 0

    def calendar(self, report):
        now = round(report["simulation_time"] * 1000)
        old = self.appointments
        plans, changes, occupied, forecast_entries = {}, [], [], {}
        cars = {c["vehicle_id"]: c for c in report.get("approaching", [])}
        # Actual occupation always takes precedence over a predicted calendar.
        active = {p["vehicle_id"]: p for p in report.get("progress", []) if p["state"] != "cleared"}
        for vid, p in active.items():
            row = self.rows[p["movement_id"]]
            remaining = max(
                0, row["path_length"] + p.get("length", 7.8) + 2.5 - p.get("front_progress_m", 0)
            )
            occupied.append(
                (
                    p["movement_id"],
                    now,
                    now + math.ceil((remaining / max(1, p.get("speed", 0)) + 1) * 2) * 500,
                    vid,
                )
            )
            if p.get("speed", 0) > 0.2:
                if p.get("front_progress_m", 0) < 0 and vid in cars:
                    forecast_entries[vid] = now + math.ceil(earliest(cars[vid]) * 2) * 500
                else:
                    forecast_entries[vid] = now - round(
                        max(0, p.get("front_progress_m", 0)) / max(1, p.get("speed", 0)) * 1000
                    )
        lanes = {}
        for vid, car in cars.items():
            key = car.get("planned_movement_id") or car.get("movement_id")
            if vid in active or not key or car.get("disabled") or car["distance"] > 250:
                continue
            self.first_seen.setdefault(vid, now)
            lanes.setdefault(car["lane"], []).append((car["distance"], vid, key))
        heap = []
        for lane, queue in lanes.items():
            queue.sort()
            distance, vid, key = queue[0]
            heapq.heappush(
                heap,
                (
                    self.first_seen[vid] - 30000 * cars[vid].get("is_tow", False),
                    distance,
                    vid,
                    key,
                    lane,
                    0,
                ),
            )
        lane_end = {}
        while heap:
            _, distance, vid, key, lane, index = heapq.heappop(heap)
            car, row = cars[vid], self.rows[key]
            target = now + math.ceil(earliest(car) * 2) * 500
            if not car["lane_ready"]:
                target = max(target, now + 3500)
            target = max(target, lane_end.get(lane, 0))
            previous = old.get(vid)
            if (
                previous
                and previous["movement_id"] == key
                and 0 <= previous["entry_target_ms"] - target <= 500
            ):
                target = previous["entry_target_ms"]
            duration = (
                math.ceil(
                    (row["path_length"] + car["length"] + 2.5)
                    / max(1, car["crossing_speed_limit"])
                    * 2
                )
                * 500
                + 1000
            )
            # Jump over occupied intervals; same-path entries retain a following headway.
            for _ in range(len(occupied) + 1):
                updated = target
                for other, begin, end, owner in occupied:
                    if not self.conflicting(key, other):
                        continue
                    if other in row.get("parallel_straight", []):
                        continue
                    gap = (
                        math.ceil(
                            (1.5 + (car["length"] + 3) / max(1, car["crossing_speed_limit"])) * 2
                        )
                        * 500
                    )
                    if other == key and (owner in plans or owner in forecast_entries):
                        entry = forecast_entries.get(owner, begin)
                        if owner in forecast_entries or abs(target - entry) < gap:
                            updated = max(updated, entry + gap)
                    elif target < end and target + duration > begin:
                        updated = max(updated, end)
                if updated == target:
                    break
                target = updated
            if target <= now + 120000:
                same = previous and previous["movement_id"] == key
                if not same:
                    self.plan_sequence += 1
                plan = {
                    "ticket_id": previous["ticket_id"]
                    if same
                    else f"advance:{self.run_id}:{self.junction}:{self.plan_sequence}:{vid}",
                    "vehicle_id": vid,
                    "movement_id": key,
                    "state": "planned",
                    "slot_start_ms": target,
                    "entry_target_ms": target,
                    "slot_end_ms": target + duration,
                    "first_booked_at_ms": previous["first_booked_at_ms"] if same else now,
                    "first_booking_distance_m": previous["first_booking_distance_m"]
                    if same
                    else distance,
                    "first_booking_speed_mps": previous["first_booking_speed_mps"]
                    if same
                    else car["speed"],
                    "reason": "rolling_appointment",
                }
                plans[vid] = plan
                # A stopped, unaligned near-line vehicle cannot execute its forecast.
                # Keep its advisory, but do not let this moving prediction starve
                # ready heads on other approaches indefinitely.
                if (
                    car["lane_ready"]
                    and car["receiving_space"]
                    and car.get("local_clearance_ready", True)
                ):
                    occupied.append((key, target, target + duration, vid))
                lane_end[lane] = target + 3500
                if not same or target != previous["entry_target_ms"]:
                    changes.append(
                        {
                            "event": "advance_booked" if not same else "advance_retimed",
                            "time": now / 1000,
                            **plan,
                        }
                    )
            if index + 1 < len(lanes[lane]):
                d, v, k = lanes[lane][index + 1]
                heapq.heappush(heap, (self.first_seen[v], d, v, k, lane, index + 1))
        for vid, plan in old.items():
            if vid not in plans and vid not in active:
                changes.append(
                    {
                        "event": "advance_cancelled",
                        "time": now / 1000,
                        **plan,
                        "reason": "route_changed_or_outside_planning_horizon",
                    }
                )
        self.first_seen = {v: t for v, t in self.first_seen.items() if v in cars}
        self.appointments = plans
        return plans, changes

    def step(self, report, advisory=None):
        if report.get("intersection_id") != self.junction:
            raise ValueError("wrong intersection")
        if report.get("run_id") != self.run_id:
            self.reset(report)
            self.head_wait_since = {}
        now = round(report["simulation_time"] * 1000)
        if now < self.last_time:
            raise ValueError("stale simulation report")
        plans, changes = self.calendar(report)
        cars = {c["vehicle_id"]: c for c in report.get("approaching", [])}
        gated = []
        for vid, car in cars.items():
            plan = plans.get(vid)
            due = plan and plan["entry_target_ms"] - now <= earliest(car) * 1000 + 750
            gated.append(
                {
                    **car,
                    "local_clearance_ready": car.get("local_clearance_ready", True)
                    and bool(due or vid in self.tickets),
                }
            )
        result = super().step({**report, "approaching": gated}, advisory)
        for command in result["vehicle_commands"]:
            command["physical_gate_reason"] = command["reason"]
            vid = command["vehicle_id"]
            plan = plans.get(vid)
            ticket = self.tickets.get(vid)
            if ticket and plan:
                ticket["entry_target_ms"] = plan["entry_target_ms"]
                ticket["advance_appointment"] = dict(plan)
                command["reservation"] = dict(ticket)
            if ticket:
                plan = ticket.get("advance_appointment", plan)
            if plan:
                command["appointment"] = dict(plan)
                command["speed_ceiling_mps"] = pace(
                    cars[vid], max(0.5, (plan["entry_target_ms"] - now) / 1000)
                )
                if command["action"] == "HOLD":
                    command["action"] = "GUIDE"
                    command["reason"] = "pace_to_advance_appointment; physical_gate_retained"
                if not ticket:
                    command["reservation"] = dict(plan)
        result["changes"] = changes + result["changes"]
        # Log the final calendar target actually sent to the vehicle and adapter.
        for change in result["changes"]:
            if change["event"] in ("reservation_granted", "reservation_committed"):
                ticket = self.tickets.get(change["vehicle_id"])
                if ticket and ticket["ticket_id"] == change["ticket_id"]:
                    change.update(
                        entry_target_ms=ticket["entry_target_ms"],
                        advance_appointment=ticket.get("advance_appointment"),
                    )
        result["slots"] = [dict(t) for t in self.tickets.values()] + [
            p for v, p in plans.items() if v not in self.tickets
        ]
        result["policy"] = "advance"
        self.last = {
            "report": {k: v for k, v in report.items() if k != "reservation_topology"},
            "decision": result,
        }
        return result
