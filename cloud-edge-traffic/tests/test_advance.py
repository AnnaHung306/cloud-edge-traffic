import unittest

from services.edge.advance_trajectory import earliest, pace, travel_seconds
from services.edge.reservations import ReservationController
from tests import test_autonomous


class AdvanceTests(unittest.TestCase):
    def car(self, key="a", **kwargs):
        return {
            **test_autonomous.ReservationIntegrationTests().car(key),
            "lane": key + "_0",
            "road_speed_limit": 13.89,
            "crossing_speed_limit": 5,
            "length": 5,
            "speed": 10,
            "distance": 180,
            **kwargs,
        }

    def report(self, cars, time=0, progress=None):
        return {
            **test_autonomous.ReservationIntegrationTests().report(time, cars, progress),
            "reservation_policy": "advance",
        }

    def test_distant_moving_car_has_appointment_but_no_entry_authority(self):
        d = ReservationController("J1").step(self.report([self.car()]))
        cmd = d["vehicle_commands"][0]
        self.assertEqual(cmd["action"], "GUIDE")
        self.assertEqual(cmd["appointment"]["first_booking_distance_m"], 180)
        self.assertEqual(cmd["reservation"]["state"], "planned")
        self.assertGreater(cmd["speed_ceiling_mps"], 5)

    def test_conflicting_calendar_separates_and_lane_queue_is_fifo(self):
        cars = [self.car(), self.car("b"), self.car(vehicle_id="a2", distance=200, lane_head=False)]
        plans = ReservationController("J1").step(self.report(cars))["slots"]
        p = {x["vehicle_id"]: x for x in plans}
        self.assertGreater(p["a2"]["entry_target_ms"], p["a"]["entry_target_ms"])
        self.assertTrue(
            p["b"]["slot_start_ms"] >= p["a"]["slot_end_ms"]
            or p["a"]["slot_start_ms"] >= p["b"]["slot_end_ms"]
        )

    def test_wrong_lane_can_plan_without_entering(self):
        car = self.car(movement_id=None, planned_movement_id="a", lane_ready=False)
        cmd = ReservationController("J1").step(self.report([car]))["vehicle_commands"][0]
        self.assertEqual(cmd["action"], "CHANGE_LANE")
        self.assertEqual(cmd["appointment"]["movement_id"], "a")

    def test_physical_occupancy_blocks_even_after_predicted_time(self):
        c = ReservationController("J1")
        p = [
            {
                "vehicle_id": "x",
                "ticket_id": "active",
                "movement_id": "a",
                "state": "inside",
                "front_progress_m": 10,
                "speed": 0,
                "length": 5,
            }
        ]
        for time in (0, 500):
            cmd = c.step(self.report([self.car("b", distance=10)], time, p))["vehicle_commands"][0]
            self.assertNotEqual(cmd["action"], "ENTER")

    def test_rollout_speed_bounds_and_stop_start_acceleration(self):
        car = self.car(speed=0)
        self.assertGreater(earliest(car), 180 / 13.89)
        self.assertLess(earliest(car), 180 / 5 + 5)
        self.assertLess(pace(car, earliest(car) + 10), pace(car, earliest(car)))
        self.assertGreater(travel_seconds(3, 0, 1.8, 4, 13.89, 5), 1)
        self.assertAlmostEqual(travel_seconds(3, 0, 1.8, 4, 13.89, 5), (6 / 1.8) ** 0.5)

    def test_unused_future_capacity_is_reclaimed_without_revoking_a_lease(self):
        c = ReservationController("J1")
        before = c.step(self.report([self.car(), self.car("b")]))
        late = next(x for x in before["slots"] if x["vehicle_id"] == "b")["entry_target_ms"]
        after = c.step(self.report([self.car("b")], 0.5))
        early = after["slots"][0]["entry_target_ms"]
        self.assertLess(early, late)
        self.assertEqual(after["slots"][0]["state"], "planned")

    def test_clear_near_approach_is_released_while_still_moving(self):
        command = ReservationController("J1").step(self.report([self.car(distance=40)]))[
            "vehicle_commands"
        ][0]
        self.assertEqual(command["action"], "ENTER")
        self.assertEqual(command["reservation"]["state"], "committed")
        self.assertLessEqual(command["reservation"]["release_at_ms"], 0)

    def test_commit_log_and_vehicle_instruction_have_the_same_final_target(self):
        result = ReservationController("J1").step(self.report([self.car(distance=40)]))
        command = result["vehicle_commands"][0]
        committed = next(e for e in result["changes"] if e["event"] == "reservation_committed")
        self.assertEqual(committed["entry_target_ms"], command["reservation"]["entry_target_ms"])
        self.assertEqual(committed["advance_appointment"], command["appointment"])


if __name__ == "__main__":
    unittest.main()
