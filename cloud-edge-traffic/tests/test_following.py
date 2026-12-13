import unittest

from services.edge.following import approach_ceiling, following_clear
from services.edge.reservations import ReservationController
from tests import test_autonomous


class FollowingTests(unittest.TestCase):
    def test_long_road_travel_does_not_jump_a_waiting_conflicting_head(self):
        f = test_autonomous.ReservationIntegrationTests()
        c = ReservationController("J1")

        def report(t, cars, progress=None):
            return {**f.report(t, cars, progress), "reservation_policy": "convoy"}

        a2 = {**f.car("a"), "vehicle_id": "a2", "distance": 200, "lane_head": False}
        c.step(report(0, [a2]))
        progress = [
            {
                "vehicle_id": "a",
                "ticket_id": "existing-a",
                "movement_id": "a",
                "state": "inside",
                "front_progress_m": 20,
                "speed": 5,
                "length": 5,
            }
        ]
        b = f.car("b")
        c.step(report(10, [a2, b], progress))
        progress[0]["state"] = "cleared"
        d = c.step(report(25, [{**a2, "distance": 5, "lane_head": True}, b], progress))
        self.assertEqual({s["vehicle_id"] for s in d["slots"]}, {"b"})

    def test_road_cruise_time_does_not_expire_a_new_conflicting_heads_wait_budget(self):
        f = test_autonomous.ReservationIntegrationTests()
        c = ReservationController("J1")

        def report(t, cars, progress=None):
            return {**f.report(t, cars, progress), "reservation_policy": "convoy"}

        b = {**f.car("b"), "distance": 200}
        c.step(report(0, [b]))
        a = f.car("a")
        c.step(report(20, [a, {**b, "distance": 40}]))
        d = c.step(report(20.5, [a, {**b, "distance": 30}]))
        ticket = next(t for t in d["slots"] if t["vehicle_id"] == "a")
        progress = [
            {
                "vehicle_id": "a",
                "ticket_id": ticket["ticket_id"],
                "movement_id": "a",
                "state": "inside",
                "front_progress_m": 20,
                "speed": 5,
                "length": 5,
            }
        ]
        follower = {**a, "vehicle_id": "a2", "speed": 5}
        c.step(report(21, [follower, {**b, "distance": 30}], progress))
        d = c.step(report(21.5, [follower, {**b, "distance": 30}], progress))
        self.assertEqual(
            next(x for x in d["vehicle_commands"] if x["vehicle_id"] == "a2")["action"], "ENTER"
        )

    def setUp(self):
        self.fixture = test_autonomous.ReservationIntegrationTests()

    def report(self, t, cars, progress=None):
        return {**self.fixture.report(t, cars, progress), "reservation_policy": "convoy"}

    def test_approach_cruises_without_increasing_crossing_speed(self):
        car = {**self.fixture.car("a"), "distance": 280, "road_speed_limit": 13.89}
        self.assertEqual(approach_ceiling(car), 13.89)
        car["distance"] = 30
        self.assertEqual(approach_ceiling(car), 5)

    def test_same_path_requires_measured_gap_and_moving_leader(self):
        car = {**self.fixture.car("a"), "speed": 5}
        leader = {"speed": 5, "length": 5, "front_progress_m": 20}
        self.assertTrue(following_clear(car, leader))
        self.assertFalse(following_clear(car, {**leader, "front_progress_m": 0}))
        self.assertFalse(following_clear(car, {**leader, "speed": 0}))
        self.assertFalse(following_clear(car, {"speed": 5}))

    def test_native_path_limit_and_faster_follower_braking_are_used(self):
        car = {
            **self.fixture.car("a"),
            "distance": 30,
            "road_speed_limit": 13.89,
            "crossing_speed_limit": 9.0,
        }
        self.assertEqual(approach_ceiling(car), 9.0)
        car.update(speed=13.89, distance=5)
        self.assertFalse(following_clear(car, {"speed": 5, "length": 5, "front_progress_m": 20}))
        c = ReservationController("J1")
        r = self.report(0, [self.fixture.car("a")])
        r["reservation_topology"]["movements"]["a"]["speed_limit"] = 9.0
        c.step(r)
        r["simulation_time"] = 0.5
        result = c.step(r)
        self.assertEqual(result["vehicle_commands"][0]["crossing_speed_mps"], 9.0)

    def test_following_retains_crossing_exclusivity_and_actual_clear(self):
        c = ReservationController("J1")
        a = self.fixture.car("a")
        c.step(self.report(0, [a]))
        result = c.step(self.report(0.5, [a]))
        ticket = result["slots"][0]
        p = [
            {
                "vehicle_id": "a",
                "ticket_id": ticket["ticket_id"],
                "movement_id": "a",
                "state": "inside",
                "front_progress_m": 20,
                "speed": 5,
                "length": 5,
            }
        ]
        follow = {**a, "vehicle_id": "a2", "speed": 5}
        b = self.fixture.car("b")
        c.step(self.report(1, [follow, b], p))
        result = c.step(self.report(1.5, [follow, b], p))
        actions = {x["vehicle_id"]: x["action"] for x in result["vehicle_commands"]}
        self.assertEqual(actions, {"a2": "ENTER", "b": "HOLD"})
        self.assertEqual(len([t for t in result["slots"] if t["state"] == "committed"]), 2)
        result = c.step(self.report(100, [b], p))
        self.assertEqual(result["vehicle_commands"][0]["action"], "HOLD")

    def test_waiting_crossing_demand_stops_new_followers(self):
        c = ReservationController("J1")
        a, b = self.fixture.car("a"), self.fixture.car("b")
        c.step(self.report(0, [a, b]))
        result = c.step(self.report(0.5, [a, b]))
        ticket = next(t for t in result["slots"] if t["vehicle_id"] == "a")
        p = [
            {
                "vehicle_id": "a",
                "ticket_id": ticket["ticket_id"],
                "movement_id": "a",
                "state": "inside",
                "front_progress_m": 20,
                "speed": 5,
                "length": 5,
            }
        ]
        follow = {**a, "vehicle_id": "a2", "speed": 5}
        result = c.step(self.report(11, [follow, b], p))
        self.assertTrue(all(x["action"] != "ENTER" for x in result["vehicle_commands"]))
        self.assertGreater(result["metrics"]["hold_yield_to_conflicting_waiter"], 0)


if __name__ == "__main__":
    unittest.main()
