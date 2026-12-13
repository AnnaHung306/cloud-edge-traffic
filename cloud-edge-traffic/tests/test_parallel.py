import math
import unittest

from services.edge.following import parallel_clear
from services.edge.reservations import ReservationController
from simulation.reservation_geometry import overlaps, parallel_straight, rectangle
from tests import test_autonomous


class ParallelTests(unittest.TestCase):
    def test_maximum_certified_body_and_pose_keep_positive_parallel_clearance(self):
        for a_yaw in (-1, 0, 1):
            for b_yaw in (-1, 0, 1):
                a = rectangle((0, 0.049), math.radians(a_yaw), length=7.8, half_width=1.3)
                for i in range(-18, 19):
                    b = rectangle(
                        (i * 0.5, 3.2 - 0.049), math.radians(b_yaw), length=7.8, half_width=1.3
                    )
                    self.assertFalse(overlaps(a, b))

    def test_certificate_excludes_merges_crossings_curves_and_close_lanes(self):
        a = {
            "turn": "s",
            "incoming": "in",
            "outgoing": "out",
            "incoming_lane": "in_0",
            "outgoing_lane": "out_0",
            "shape": [(0, 0), (30, 0)],
        }
        b = {**a, "incoming_lane": "in_1", "outgoing_lane": "out_1", "shape": [(0, 3.2), (30, 3.2)]}
        self.assertTrue(parallel_straight(a, b))
        for changes in (
            {"turn": "l"},
            {"outgoing_lane": "out_0"},
            {"shape": [(0, 3), (30, 3)]},
            {"shape": [(0, 3.2), (15, 3.4), (30, 3.2)]},
            {"shape": [(30, 3.2), (0, 3.2)]},
        ):
            self.assertFalse(parallel_straight(a, {**b, **changes}))

    def test_parallel_admission_requires_measured_alignment_and_size_bounds(self):
        rows = {"a": {"parallel_straight": ["b"]}, "b": {"parallel_straight": ["a"]}}
        car = {
            "parallel_ready": True,
            "parallel_pose": {"yaw_error_deg": 0, "lateral_position": 0, "lateral_speed": 0},
            "width": 1.8,
            "length": 5,
        }
        self.assertTrue(parallel_clear("a", "b", car, car, rows))
        for bad in (
            {"width": 2.7},
            {"length": 8},
            {"parallel_pose": {}},
            {"parallel_pose": {"yaw_error_deg": 2, "lateral_position": 0, "lateral_speed": 0}},
            {"parallel_ready": False},
        ):
            self.assertFalse(parallel_clear("a", "b", car, {**car, **bad}, rows))

    def test_each_parallel_car_keeps_its_own_lease(self):
        f = test_autonomous.ReservationIntegrationTests()
        cars = [
            {
                **f.car(k),
                "length": 5,
                "width": 1.8,
                "parallel_ready": True,
                "parallel_pose": {"yaw_error_deg": 0, "lateral_position": 0, "lateral_speed": 0},
            }
            for k in ("a", "b")
        ]
        report = {**f.report(0, cars), "reservation_policy": "convoy"}
        for a, b in (("a", "b"), ("b", "a")):
            report["reservation_topology"]["movements"][a]["parallel_straight"] = [b]
        controller = ReservationController("J1")
        for t in (0, 0.5, 1):
            report["simulation_time"] = t
            decision = controller.step(report)
        self.assertEqual({c["action"] for c in decision["vehicle_commands"]}, {"ENTER"})
        self.assertEqual(len({t["ticket_id"] for t in decision["slots"]}), 2)


if __name__ == "__main__":
    unittest.main()
