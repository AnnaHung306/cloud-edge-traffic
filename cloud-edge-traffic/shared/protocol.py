from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import IntEnum
from typing import Any


class Priority(IntEnum):
    NORMAL = 10
    TRANSIT = 30
    EMERGENCY = 100


@dataclass(frozen=True)
class ReservationRequest:
    message_id: str
    vehicle_id: str
    intersection_id: str
    movement: str
    earliest_arrival_ms: int
    latest_arrival_ms: int
    duration_ms: int = 1200
    priority: int = Priority.NORMAL
    created_at_ms: int = 0
    emergency_token: str | None = None

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> ReservationRequest:
        required = {
            "message_id",
            "vehicle_id",
            "intersection_id",
            "movement",
            "earliest_arrival_ms",
            "latest_arrival_ms",
        }
        missing = sorted(required - value.keys())
        if missing:
            raise ValueError(f"missing fields: {', '.join(missing)}")
        if int(value.get("duration_ms", 1200)) <= 0:
            raise ValueError("duration_ms must be positive")
        if int(value["latest_arrival_ms"]) < int(value["earliest_arrival_ms"]):
            raise ValueError("invalid time window")
        if value.get("emergency_token") is not None and not isinstance(
            value["emergency_token"], str
        ):
            raise ValueError("emergency_token must be a string")
        return cls(
            message_id=str(value["message_id"]),
            vehicle_id=str(value["vehicle_id"]),
            intersection_id=str(value["intersection_id"]),
            movement=str(value["movement"]),
            earliest_arrival_ms=int(value["earliest_arrival_ms"]),
            latest_arrival_ms=int(value["latest_arrival_ms"]),
            duration_ms=max(200, int(value.get("duration_ms", 1200))),
            priority=int(value.get("priority", Priority.NORMAL)),
            created_at_ms=int(value.get("created_at_ms", 0)),
            emergency_token=value.get("emergency_token"),
        )


@dataclass(frozen=True)
class ReservationDecision:
    message_id: str
    vehicle_id: str
    intersection_id: str
    accepted: bool
    start_ms: int | None
    end_ms: int | None
    reason: str
    decision_version: int
    mode: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
