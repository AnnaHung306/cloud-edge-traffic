"""A mathematically reached preparation point must survive floating point conversion."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from simulation.city.taper_merge import TaperMerge


class AlignmentBoundaryTests(unittest.TestCase):
    def decision(self, offset):
        vehicle = Mock()
        vehicle.getIDList.return_value = ["v"]
        vehicle.isStopped.return_value = True
        events = []
        merge = TaperMerge(SimpleNamespace(vehicle=vehicle), {"tapers": []}, events.append)
        merge.HOLD_DISTANCE, merge.STAGE_DISTANCE, merge.MIN_CHANGE_DISTANCE = 100, 80, 65
        merge.rules = {"road": ("exit", [1])}
        merge.lengths = {"road_0": 165 + offset}
        merge.gates["v"] = {"edge": "road", "position": 100, "lane": 0, "kind": "merge_stage"}
        car = {
            "edge": "road",
            "route": ["road", "exit"],
            "route_index": 0,
            "lane": "road_0",
            "lane_index": 0,
            "position_on_lane": 100,
            "speed": 0,
            "decel": 4,
            "lateral_speed": 0,
            "lateral_position": 0,
            "lane_change_admitted": True,
        }
        merge.update(0, SimpleNamespace(current={"v": car}, lanes={"road_0": ["v"]}), set())
        return vehicle, merge, events

    def test_rounding_below_65m_does_not_freeze_a_clear_prepared_head(self):
        vehicle, merge, events = self.decision(-1e-9)
        vehicle.changeLane.assert_called_once_with("v", 1, 3)
        self.assertEqual(merge.metrics["rounding_boundary_admissions"], 1)
        self.assertTrue(any(e["event"] == "taper_merge_rounding_boundary" for e in events))

    def test_real_distance_inside_boundary_remains_rejected(self):
        vehicle, _, _ = self.decision(-0.001)
        vehicle.changeLane.assert_not_called()

    def test_live_excluded_candidate_keeps_native_stop_ownership(self):
        merge = TaperMerge(SimpleNamespace(vehicle=Mock()), {"tapers": []}, lambda e: None)
        gate = {"edge": "road", "position": 80, "lane": 0, "kind": "merge_stage"}
        merge.gates = {"live": gate, "departed": dict(gate)}
        merge.update(0, SimpleNamespace(current={}, lanes={}), set(), present_ids={"live"})
        self.assertEqual(merge.gates, {"live": gate})

    def test_default_candidates_remain_the_presence_set_for_normal_tapers(self):
        merge = TaperMerge(SimpleNamespace(vehicle=Mock()), {"tapers": []}, lambda e: None)
        merge.gates = {
            "departed": {"edge": "road", "position": 80, "lane": 0, "kind": "merge_stage"}
        }
        merge.update(0, SimpleNamespace(current={}, lanes={}), set())
        self.assertEqual(merge.gates, {})
