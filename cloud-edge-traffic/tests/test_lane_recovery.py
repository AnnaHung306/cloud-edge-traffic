import unittest

from simulation.city.lane_recovery import LaneRecovery


class LaneRecoveryTests(unittest.TestCase):
    def setUp(self):
        model = {
            edge: {"next": nxt, "length": 100, "speed": 10}
            for edge, nxt in {
                "in": ["left", "straight"],
                "left": ["goal"],
                "straight": ["goal"],
                "goal": [],
            }.items()
        }
        self.recovery = LaneRecovery(model, {"turn": {"incoming_lane": "in_2", "outgoing": "left"}})
        self.car = {
            "vehicle_id": "v1",
            "edge": "in",
            "lane": "in_2",
            "route": ["in", "straight", "goal"],
            "route_index": 0,
            "speed": 0,
            "distance": 5,
        }

    def test_stopped_wrong_lane_head_uses_legal_detour_with_same_destination(self):
        self.assertIsNone(self.recovery.propose(0, self.car, True, False, set()))
        result = self.recovery.propose(10, self.car, True, False, set())
        self.assertEqual(result["after"], ["in", "left", "goal"])
        self.assertEqual(result["before"][-1], result["after"][-1])
        self.assertIsNone(self.recovery.propose(30, self.car, True, False, set()))

    def test_correct_lane_moving_non_head_or_disabled_vehicle_keeps_original_route(self):
        for kwargs in ({"speed": 1}, {"route": ["in", "left", "goal"]}, {"distance": 80}):
            car = {**self.car, **kwargs}
            self.assertIsNone(self.recovery.propose(0, car, True, False, set()))
            self.assertIsNone(self.recovery.propose(30, car, True, False, set()))
        self.assertIsNone(self.recovery.propose(40, self.car, False, False, set()))
        self.assertIsNone(self.recovery.propose(50, self.car, True, True, set()))

    def test_no_path_or_incident_blocked_path_keeps_vehicle_held(self):
        self.recovery.propose(0, self.car, True, False, {"left"})
        self.assertIsNone(self.recovery.propose(10, self.car, True, False, {"left"}))


if __name__ == "__main__":
    unittest.main()
