import unittest

from simulation.rescue_access import fully_blocked_edges, reachable_staging


class RescueAccessTests(unittest.TestCase):
    def test_partial_lane_obstruction_does_not_forbid_legal_recovery_turn(self):
        a = {"edge": "road", "lane": "road_0", "road_lanes": 3, "status": "reported"}
        self.assertEqual(fully_blocked_edges([a, a]), set())
        self.assertEqual(fully_blocked_edges([a, {**a, "lane": "road_1"}]), set())
        self.assertEqual(
            fully_blocked_edges([a, {**a, "lane": "road_1"}, {**a, "lane": "road_2"}]), {"road"}
        )
        self.assertEqual(fully_blocked_edges([{**a, "road_lanes": 1}]), {"road"})
        self.assertEqual(fully_blocked_edges([{**a, "status": "cleared"}]), set())
        self.assertEqual(fully_blocked_edges([]), set())

    def setUp(self):
        self.item = {
            "status": "dispatched",
            "edge": "road",
            "lane_index": 0,
            "road_lanes": 2,
            "tow_target_lane": 1,
            "tow_stop_position": 136.92,
            "x": 148.92,
            "y": 0,
        }
        self.car = {
            "edge": "road",
            "speed": 0,
            "lane_index": 0,
            "position_on_lane": 136.92,
            "position": (136.92, 0),
            "lateral_position": 0,
            "lateral_speed": 0,
        }

    def test_reachable_stationary_tow_uses_actual_lane_and_accounts_for_walk(self):
        plan = reachable_staging(self.item, self.car, False)
        self.assertEqual(plan["tow_actual_staging_lane"], 0)
        self.assertEqual(plan["tow_staging_position"], 136.92)
        self.assertAlmostEqual(plan["crew_walk_distance_m"], 12)
        self.assertGreater(plan["crew_walk_distance_m"] / plan["crew_walk_speed_mps"], 8)

    def test_moving_changing_or_distant_tow_cannot_claim_arrival(self):
        for change in (
            {"speed": 1},
            {"lateral_position": 0.2},
            {"lateral_speed": 0.2},
            {"position_on_lane": 130},
            {"position": (-100, 0)},
            {"edge": "other"},
        ):
            self.assertIsNone(reachable_staging(self.item, {**self.car, **change}, False))

    def test_real_stop_and_matching_lane_keep_original_arrival_flow(self):
        self.assertIsNone(reachable_staging(self.item, self.car, True))
        self.assertIsNone(reachable_staging(self.item, {**self.car, "lane_index": 1}, False))
