import time
import unittest

from services.edge.scheduler import IntersectionScheduler
from shared.protocol import Priority, ReservationRequest
from shared.security import issue_emergency_token


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.now = int(time.time() * 1000)
        self.scheduler = IntersectionScheduler("I-001", safety_buffer_ms=200, slot_step_ms=50)

    def request(self, message_id: str, movement: str, vehicle_id: str = "v1"):
        return ReservationRequest(
            message_id=message_id,
            vehicle_id=vehicle_id,
            intersection_id="I-001",
            movement=movement,
            earliest_arrival_ms=self.now + 1000,
            latest_arrival_ms=self.now + 10000,
            duration_ms=1000,
        )

    def test_conflicting_reservations_do_not_overlap(self):
        first = self.scheduler.reserve(self.request("m1", "N_S"), self.now)
        second = self.scheduler.reserve(self.request("m2", "E_W", "v2"), self.now)
        self.assertTrue(first.accepted)
        self.assertTrue(second.accepted)
        self.assertGreaterEqual(second.start_ms, first.end_ms + 200)

    def test_non_conflicting_right_turns_can_overlap(self):
        first = self.scheduler.reserve(self.request("m1", "N_E"), self.now)
        second = self.scheduler.reserve(self.request("m2", "S_W", "v2"), self.now)
        self.assertEqual(first.start_ms, second.start_ms)

    def test_duplicate_is_idempotent(self):
        request = self.request("same", "N_S")
        self.assertEqual(
            self.scheduler.reserve(request, self.now),
            self.scheduler.reserve(request, self.now),
        )
        self.assertEqual(self.scheduler.metrics["duplicate_total"], 1)

    def test_emergency_priority_requires_valid_token(self):
        request = ReservationRequest(
            **{
                **self.request("emergency", "N_S", "ambulance-1").__dict__,
                "priority": Priority.EMERGENCY,
            }
        )
        decision = self.scheduler.reserve(request, self.now)
        self.assertFalse(decision.accepted)
        self.assertEqual(decision.reason, "missing_emergency_token")

    def test_valid_emergency_token_is_accepted(self):
        token = issue_emergency_token("research-only-secret", "ambulance-1", ["I-001"])
        base = self.request("emergency", "N_S", "ambulance-1")
        request = ReservationRequest(**{**base.__dict__, "priority": 100, "emergency_token": token})
        decision = self.scheduler.reserve(request, self.now)
        self.assertTrue(decision.accepted)


if __name__ == "__main__":
    unittest.main()
