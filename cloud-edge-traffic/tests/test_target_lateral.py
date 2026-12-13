"""Direction-specific admission preserves longitudinal and moving-body guards."""

import copy
import unittest

from simulation.city.physical import CityPhysical


class TargetLateralTests(unittest.TestCase):
    def scene(self):
        meta = {
            "tapers": [],
            "edge_model": {
                "east": {"source": "a", "target": "b"},
                "west": {"source": "b", "target": "a"},
            },
            "movements": [{"incoming": "west", "outgoing": "next", "lanes": [0]}],
            "lane_shapes": [
                {"id": "east_0", "edge": "east", "width": 3.2, "shape": [(0, -3.2), (200, -3.2)]},
                {"id": "east_1", "edge": "east", "width": 3.2, "shape": [(0, 0), (200, 0)]},
                {"id": "east_2", "edge": "east", "width": 3.2, "shape": [(0, 3.2), (200, 3.2)]},
                {"id": "west_0", "edge": "west", "width": 3.2, "shape": [(200, 6.4), (0, 6.4)]},
            ],
        }
        car = {
            "edge": "east",
            "lane": "east_1",
            "lane_index": 1,
            "position": (100, 0),
            "position_on_lane": 100,
            "speed": 0,
            "length": 5,
            "width": 1.8,
            "lateral_speed": 0,
            "lateral_position": 0,
            "angle": 90,
            "route": ["east", "next"],
            "route_index": 0,
            "accel": 1.8,
        }
        peer = {
            **car,
            "edge": "west",
            "lane": "west_0",
            "lane_index": 0,
            "position": (100, 6.4),
            "angle": 270,
            "route": ["west", "next"],
        }
        meta["edges"] = [{"id": k, **v} for k, v in meta["edge_model"].items()]
        physical = CityPhysical(meta, lambda e: None)
        cars = {"own": car, "peer": peer}
        physical.annotate_admission(cars)
        return physical, car, peer

    def test_away_from_static_legal_opposite_queue_locks_peer(self):
        physical, car, peer = self.scene()
        self.assertFalse(car["lane_change_admitted"])
        self.assertTrue(physical.can_change_lane(car, 0))
        self.assertTrue(peer["lateral_peer_locked"])
        self.assertEqual(physical.lateral_locks["peer"], 4)
        self.assertFalse(physical.can_change_lane(peer, 1))

    def test_toward_opposing_queue_remains_blocked(self):
        physical, car, _ = self.scene()
        self.assertFalse(physical.can_change_lane(car, 2))

    def test_moving_wide_unaligned_pending_and_illegal_opponents_stay_blocked(self):
        for change in (
            {"speed": 0.1},
            {"width": 3},
            {"angle": 268},
            {"manual_lane_request_active": True},
            {"route": ["west", "illegal"]},
            {"distance_to_lane_end": 10},
            {"lateral_speed": 0.1},
        ):
            with self.subTest(change=change):
                physical, car, peer = self.scene()
                peer.update(change)
                self.assertFalse(physical.can_change_lane(car, 0))

    def test_same_direction_and_target_rear_guard_remain(self):
        physical, car, _ = self.scene()
        follower = copy.deepcopy(car)
        follower.update(lane="east_0", lane_index=0, position=(90, -3.2))
        physical.annotate_admission({"own": car, "rear": follower})
        self.assertFalse(physical.can_change_lane(car, 0))
        follower["position"] = (80, -3.2)
        follower["speed"] = 10
        physical.annotate_admission({"own": car, "rear": follower})
        self.assertFalse(physical.can_change_lane(car, 0))
