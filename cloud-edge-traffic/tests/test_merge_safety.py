import unittest

from simulation.city.maneuvers import lane_change_locked
from simulation.city.physical import CityPhysical


class MergeSafetyTests(unittest.TestCase):
    def test_new_lane_change_is_locked_before_native_connector_entry(self):
        meta = {
            "regions": {"J": "R"},
            "tapers": [],
            "lane_shapes": [{"id": "e_0", "edge": "e", "width": 3.2, "shape": [(0, 0), (200, 0)]}],
        }
        car = {
            "edge": "e",
            "lane": "e_0",
            "position": (160, 0),
            "position_on_lane": 160,
            "lateral_speed": 0,
            "length": 5,
            "width": 1.8,
            "speed": 5,
        }
        physical = CityPhysical(meta, lambda e: None)
        physical.annotate_admission({"v": car})
        self.assertEqual(car["distance_to_lane_end"], 40)
        self.assertTrue(lane_change_locked(car, meta))
        self.assertFalse(lane_change_locked(car, {**meta, "safety_profile": "v5"}))
        self.assertFalse(lane_change_locked({**car, "distance_to_lane_end": 51}, meta))

    def test_native_mid_connector_is_not_skipped_by_angled_tail_braking(self):
        meta = {
            "tapers": [],
            "lane_shapes": [
                {
                    "id": ":M07x08_2_0",
                    "edge": ":M07x08_2",
                    "width": 3.2,
                    "shape": [(496, 1095.2), (504, 1092)],
                },
                {"id": "out_0", "edge": "out", "width": 3.2, "shape": [(504, 1092), (690, 1092)]},
                {
                    "id": "out_1",
                    "edge": "out",
                    "width": 3.2,
                    "shape": [(504, 1095.2), (690, 1095.2)],
                },
            ],
        }
        base = {
            "lane_index": 0,
            "route_index": 0,
            "route": ["in", "out"],
            "arrival_position": 170,
            "accel": 1.8,
            "decel": 4,
            "lateral_position": 0,
            "lateral_speed": 0,
            "length": 5,
            "width": 1.8,
        }
        rear = {
            **base,
            "edge": ":M07x08_2",
            "lane": ":M07x08_2_0",
            "position": (500, 1093.5),
            "position_on_lane": 5,
            "angle": 107.63,
            "speed": 5,
        }
        leader = {
            **base,
            "edge": "out",
            "lane": "out_1",
            "position": (508.36, 1095.2),
            "position_on_lane": 4.36,
            "angle": 68.04,
            "speed": 0,
        }
        physical = CityPhysical(meta, lambda e: None)
        self.assertIn("rear", physical.clearance_caps({"rear": rear, "leader": leader}))
        old = CityPhysical({**meta, "safety_profile": "v5"}, lambda e: None)
        self.assertNotIn("rear", old.clearance_caps({"rear": rear, "leader": leader}))


if __name__ == "__main__":
    unittest.main()
