"""Signal-free adaptive approach: rolling appointments or pressure-based platoons."""

from collections import Counter

from services.edge.reservation_advance import AdvanceController
from services.edge.reservation_following import FollowingController
from services.region.signal_policy import signal_decision


class HybridController(AdvanceController):
    def reset(self, report):
        super().reset(report)
        self.strategy = "advance"
        self.phase = self.pending_phase = None
        self.phase_since = 0
        self.quiet_since = None
        self.waiting_since = {}
        self.switch_count = 0
        self.last_clear = report["simulation_time"]
        self.clearing_since = None
        self.clearance_ewma = 5.0
        self.outside_stopped_since = {}

    def minimum_service(self):
        return round(max(5.0, min(20.0, 2 * self.clearance_ewma)), 3)

    def withdraw_blocked_approaches(self, report):
        """Release only stationary, aligned bodies still wholly before the entry."""
        now = report["simulation_time"]
        cars = {c["vehicle_id"]: c for c in report["approaching"]}
        retained, withdrawn, eligible = [], [], set()
        for progress in report.get("progress", []):
            vid, tid = progress["vehicle_id"], progress["ticket_id"]
            car = cars.get(vid)
            safe = (
                car is not None
                and progress["state"] == "released"
                and progress.get("front_progress_m", 0) <= -0.1
                and progress.get("speed", 99) <= 0.01
                and car["speed"] <= 0.01
                and progress.get("parallel_ready", False)
                and (not car["receiving_space"] or not car.get("local_clearance_ready", True))
            )
            if safe:
                eligible.add(tid)
                since = self.outside_stopped_since.setdefault(tid, now)
                if now - since >= 3:
                    ticket = self.tickets.get(vid)
                    if ticket is not None and ticket["ticket_id"] != tid:
                        raise ValueError("stationary withdrawal lease mismatch")
                    self.tickets.pop(vid, None)
                    self.appointments.pop(vid, None)
                    withdrawn.append({**progress, "stationary_seconds": now - since})
                    self.metrics["stationary_outside_withdrawals"] += 1
                    continue
            retained.append(progress)
        self.outside_stopped_since = {
            tid: t for tid, t in self.outside_stopped_since.items() if tid in eligible
        }
        removed = {p["vehicle_id"] for p in withdrawn}
        return {
            **report,
            "progress": retained,
            "approaching": [
                {**c, "local_clearance_ready": False, "stationary_entry_hold": True}
                if c["vehicle_id"] in removed
                else c
                for c in report["approaching"]
            ],
        }, withdrawn

    def group(self, key, profile):
        row = self.rows[key]
        points = row["shape"]
        dx, dy = points[1][0] - points[0][0], points[1][1] - points[0][1]
        horizontal = abs(dx) > abs(dy)
        if profile == 3:
            return (0 if horizontal else 2) + int(row["turn"] == "l")
        return (0 if dx > 0 else 1) if horizontal else (2 if dy > 0 else 3)

    def step(self, report, advisory=None):
        if report.get("run_id") != self.run_id:
            self.reset(report)
            self.head_wait_since = {}
        report, withdrawn = self.withdraw_blocked_approaches(report)
        now = report["simulation_time"]
        cars = report["approaching"]
        queued = sum(c["speed"] < 1 and c["distance"] <= 200 for c in cars)
        present = {c["vehicle_id"] for c in cars}
        self.waiting_since = {vid: t for vid, t in self.waiting_since.items() if vid in present}
        for c in cars:
            if c["lane_head"] and c["distance"] <= 60 and c["speed"] < 1:
                self.waiting_since.setdefault(c["vehicle_id"], now)
        oldest = max((now - t for t in self.waiting_since.values()), default=0)
        changes = []
        if self.strategy == "advance" and (queued >= 6 or oldest >= 12):
            self.strategy, self.phase = "platoon", None
            self.switch_count += 1
            changes.append(
                {
                    "event": "strategy_changed",
                    "time": now,
                    "strategy": "platoon",
                    "reason": "queue_or_wait_pressure",
                }
            )
            self.appointments.clear()
        if self.strategy == "platoon":
            if queued <= 2 and oldest < 5:
                if self.quiet_since is None:
                    self.quiet_since = now
            else:
                self.quiet_since = None
            if self.quiet_since is not None and now - self.quiet_since >= 20:
                self.strategy = "advance"
                self.phase = self.pending_phase = None
                self.clearing_since = None
                self.switch_count += 1
                changes.append(
                    {
                        "event": "strategy_changed",
                        "time": now,
                        "strategy": "advance",
                        "reason": "sustained_light_demand",
                    }
                )
        if self.strategy == "advance":
            self.entry_radius = 45
            result = super().step(report, advisory)
        else:
            result = self.platoon(report, advisory or {})
        result["changes"] = changes + result["changes"]
        result["withdrawn_leases"] = withdrawn
        result["changes"] = [
            {"event": "stationary_approach_withdrawn", "time": now, **p} for p in withdrawn
        ] + result["changes"]
        held = {c["vehicle_id"] for c in cars if c.get("stationary_entry_hold")}
        for command in result["vehicle_commands"]:
            if command["vehicle_id"] in held and command["action"] != "ENTER":
                command.update(
                    action="HOLD",
                    speed_ceiling_mps=0,
                    permission="hold_before_conflict_zone",
                    stationary_entry_hold=True,
                )
        result["policy"] = "hybrid"
        result["adaptive"] = {
            "strategy": self.strategy,
            "group": self.phase,
            "pending_group": self.pending_phase,
            "stage": "clearing" if self.pending_phase is not None else "serving",
            "selector": "demand-actuated" if self.strategy == "platoon" else "rolling-appointments",
            "entry_radius_m": self.entry_radius,
            "queued": queued,
            "oldest_wait_seconds": round(oldest, 1),
            "switches": self.switch_count,
            "minimum_service_seconds": self.minimum_service(),
            "measured_clearance_seconds": round(self.clearance_ewma, 3),
        }
        self.last = {
            "report": {k: v for k, v in report.items() if k != "reservation_topology"},
            "decision": result,
        }
        return result

    def platoon(self, report, advice):
        now = report["simulation_time"]
        cars, profile = report["approaching"], report["profile"]
        counts, ages, feasible = Counter(), Counter(), Counter()
        for c in cars:
            key = c.get("movement_id")
            if not key or not c["lane_ready"] or c.get("disabled"):
                continue
            group = self.group(key, profile)
            counts[group] += 1
            ages[group] = max(ages[group], now - self.waiting_since.get(c["vehicle_id"], now))
            if c["lane_head"] and c["receiving_space"] and c.get("local_clearance_ready", True):
                feasible[group] += 1
        options = [g for g in counts if feasible[g]]
        phase = self.phase if self.phase is not None else 0
        selection = signal_decision(
            {
                "simulation_time": now,
                "phase": phase,
                "phase_since": self.phase_since,
                "options": [
                    {
                        "phase": g,
                        "demand": counts[g] if feasible[g] else 0,
                        "oldest_wait": ages[g],
                        "downstream": [
                            {"edge": edge}
                            for edge in sorted(
                                {
                                    c["outgoing"]
                                    for c in cars
                                    if c.get("movement_id")
                                    and self.group(c["movement_id"], profile) == g
                                }
                            )
                        ],
                    }
                    for g in range(4)
                ],
            },
            "local",
            advice,
        )
        best = selection["desired_phase"]
        if best not in options:
            best = max(
                options, key=lambda g: (ages[g] >= 60, counts[g] + 0.1 * ages[g], -g), default=None
            )
        occupied = any(p["state"] != "cleared" for p in report.get("progress", []))
        if self.phase is None:
            self.phase, self.phase_since = best, now
        elif self.pending_phase is None and best is not None and best != self.phase:
            age = now - self.phase_since
            if not feasible[self.phase] or age >= self.minimum_service():
                self.pending_phase = best
                self.clearing_since = now
        if self.pending_phase is not None and not occupied:
            elapsed = now - self.clearing_since
            if elapsed > 0:
                self.clearance_ewma = 0.7 * self.clearance_ewma + 0.3 * elapsed
                self.metrics["platoon_clearing_ms"] += round(elapsed * 1000)
                self.metrics["platoon_clearing_samples"] += 1
            self.phase, self.pending_phase, self.phase_since = self.pending_phase, None, now
            self.clearing_since = None
            self.metrics["platoon_group_changes"] += 1
        serving = self.phase if self.pending_phase is None else None
        gated = []
        for car in cars:
            key = car.get("movement_id")
            permitted = key and serving is not None and self.group(key, profile) == serving
            gated.append(
                {
                    **car,
                    "local_clearance_ready": car.get("local_clearance_ready", True)
                    and bool(permitted),
                }
            )
        self.entry_radius = 10
        result = FollowingController.step(self, {**report, "approaching": gated}, advice)
        result["group_selection"] = selection["metrics"]
        for cmd in result["vehicle_commands"]:
            cmd["physical_gate_reason"] = cmd["reason"]
            cmd["control_strategy"] = "platoon"
            if cmd["action"] == "HOLD" and cmd["reason"] == "lateral_clearance":
                cmd["reason"] = (
                    "clearing_previous_group"
                    if self.pending_phase is not None
                    else "wait_adaptive_group"
                )
        self.metrics["platoon_steps"] += 1
        return result
