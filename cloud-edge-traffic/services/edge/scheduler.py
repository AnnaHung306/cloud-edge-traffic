from __future__ import annotations

import threading
from dataclasses import dataclass, replace

from shared.conflicts import zones_for
from shared.protocol import Priority, ReservationDecision, ReservationRequest
from shared.security import verify_emergency_token


@dataclass(frozen=True)
class Slot:
    message_id: str
    vehicle_id: str
    movement: str
    zones: frozenset[str]
    start_ms: int
    end_ms: int
    priority: int


class IntersectionScheduler:
    def __init__(
        self,
        intersection_id: str,
        safety_buffer_ms: int = 250,
        slot_step_ms: int = 100,
        emergency_secret: str = "research-only-secret",
        movement_zones: dict[str, frozenset[str]] | None = None,
    ) -> None:
        self.intersection_id = intersection_id
        self.safety_buffer_ms = safety_buffer_ms
        self.slot_step_ms = slot_step_ms
        self.emergency_secret = emergency_secret
        self.movement_zones = movement_zones
        self._slots: list[Slot] = []
        self._decisions: dict[str, ReservationDecision] = {}
        self._lock = threading.RLock()
        self._version = 0
        self.metrics = {
            "requests_total": 0,
            "accepted_total": 0,
            "rejected_total": 0,
            "emergency_total": 0,
            "duplicate_total": 0,
        }

    def reserve(
        self, request: ReservationRequest, now_ms: int, mode: str = "edge"
    ) -> ReservationDecision:
        with self._lock:
            self.metrics["requests_total"] += 1
            if request.message_id in self._decisions:
                self.metrics["duplicate_total"] += 1
                return self._decisions[request.message_id]

            if request.intersection_id != self.intersection_id:
                return self._reject(request, "wrong_intersection", mode)
            if request.latest_arrival_ms < now_ms:
                return self._reject(request, "request_expired", mode)
            if request.latest_arrival_ms < request.earliest_arrival_ms:
                return self._reject(request, "invalid_time_window", mode)

            try:
                zones = (
                    self.movement_zones[request.movement]
                    if self.movement_zones is not None
                    else zones_for(request.movement)
                )
            except (ValueError, KeyError):
                return self._reject(request, "unsupported_movement", mode)

            effective_priority = min(int(request.priority), int(Priority.TRANSIT))
            if request.priority >= Priority.EMERGENCY:
                if not request.emergency_token:
                    return self._reject(request, "missing_emergency_token", mode)
                try:
                    verify_emergency_token(
                        request.emergency_token,
                        self.emergency_secret,
                        request.vehicle_id,
                        self.intersection_id,
                    )
                except ValueError as exc:
                    return self._reject(request, str(exc).replace(" ", "_"), mode)
                effective_priority = int(Priority.EMERGENCY)
                self.metrics["emergency_total"] += 1

            self._slots = [
                slot for slot in self._slots if slot.end_ms + self.safety_buffer_ms >= now_ms
            ]
            start = max(now_ms, request.earliest_arrival_ms)
            while start <= request.latest_arrival_ms:
                end = start + request.duration_ms
                if self._is_available(zones, start, end):
                    self._version += 1
                    slot = Slot(
                        request.message_id,
                        request.vehicle_id,
                        request.movement,
                        zones,
                        start,
                        end,
                        effective_priority,
                    )
                    self._slots.append(slot)
                    self._slots.sort(key=lambda item: (item.start_ms, -item.priority))
                    decision = ReservationDecision(
                        request.message_id,
                        request.vehicle_id,
                        request.intersection_id,
                        True,
                        start,
                        end,
                        "accepted",
                        self._version,
                        mode,
                    )
                    self._decisions[request.message_id] = decision
                    self.metrics["accepted_total"] += 1
                    return decision
                start += self.slot_step_ms
            return self._reject(request, "no_safe_slot", mode)

    def _is_available(self, zones: frozenset[str], start_ms: int, end_ms: int) -> bool:
        buffer_ms = self.safety_buffer_ms
        for slot in self._slots:
            if not zones.intersection(slot.zones):
                continue
            separated = end_ms + buffer_ms <= slot.start_ms or start_ms >= slot.end_ms + buffer_ms
            if not separated:
                return False
        return True

    def _reject(self, request: ReservationRequest, reason: str, mode: str) -> ReservationDecision:
        self._version += 1
        decision = ReservationDecision(
            request.message_id,
            request.vehicle_id,
            request.intersection_id,
            False,
            None,
            None,
            reason,
            self._version,
            mode,
        )
        self._decisions[request.message_id] = decision
        self.metrics["rejected_total"] += 1
        return decision

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            return {
                "intersection_id": self.intersection_id,
                "version": self._version,
                "safety_buffer_ms": self.safety_buffer_ms,
                "active_slots": [
                    {**slot.__dict__, "zones": sorted(slot.zones)} for slot in self._slots
                ],
                "metrics": dict(self.metrics),
            }

    def cancel(self, message_id: str) -> bool:
        """Cancel only through the owner of the physical reservation lifecycle."""
        with self._lock:
            before = len(self._slots)
            self._slots = [slot for slot in self._slots if slot.message_id != message_id]
            return len(self._slots) != before

    def hold(self, message_id: str, until_ms: int) -> None:
        """An occupied resource is never freed merely because its estimate expired."""
        with self._lock:
            self._slots = [
                replace(slot, end_ms=max(slot.end_ms, until_ms))
                if slot.message_id == message_id
                else slot
                for slot in self._slots
            ]
