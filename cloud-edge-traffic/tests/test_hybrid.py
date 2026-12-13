import unittest

from services.edge.reservations import ReservationController
from tests import test_advance as fixture


class HybridTests(unittest.TestCase):
    def report(self, cars, time=0, progress=None):
        report = fixture.AdvanceTests().report(cars, time, progress)
        report.update(reservation_policy="hybrid", profile=2)
        shapes = {"a": [[0, 0], [1, 0]], "b": [[0, 0], [0, 1]], "c": [[1, 0], [0, 0]]}
        for key, row in report["reservation_topology"]["movements"].items():
            row.update(shape=shapes[key], turn="s")
        return report

    def queue(self, key):
        return [
            fixture.AdvanceTests().car(
                key, vehicle_id=key + str(i), lane_head=i == 0, distance=5 + 8 * i, speed=0
            )
            for i in range(6)
        ]

    def test_light_moving_demand_retains_advance_guidance(self):
        result = ReservationController("J1").step(self.report([fixture.AdvanceTests().car()]))
        self.assertEqual(result["adaptive"]["strategy"], "advance")
        self.assertEqual(result["vehicle_commands"][0]["action"], "GUIDE")

    def test_dense_queue_switches_to_platoon_without_signals(self):
        result = ReservationController("J1").step(self.report(self.queue("a")))
        self.assertEqual(result["kind"], "reservation")
        self.assertEqual(result["adaptive"]["strategy"], "platoon")
        self.assertEqual(result["vehicle_commands"][0]["action"], "ENTER")
        self.assertTrue(any(e["event"] == "strategy_changed" for e in result["changes"]))

    def test_dense_group_defers_physical_occupation_until_ten_metres(self):
        cars = self.queue("a")
        for car in cars:
            car["distance"] += 35
        controller = ReservationController("J1")
        result = controller.step(self.report(cars))
        self.assertEqual(result["adaptive"]["entry_radius_m"], 10)
        self.assertEqual(result["adaptive"]["selector"], "demand-actuated")
        self.assertFalse(any(c["action"] == "ENTER" for c in result["vehicle_commands"]))
        cars[0]["distance"] = 9
        result = controller.step(self.report(cars, 1))
        self.assertEqual(result["vehicle_commands"][0]["action"], "ENTER")

    def test_switch_waits_for_physical_tail_clearance(self):
        control = ReservationController("J1")
        a, b = self.queue("a"), self.queue("b")
        first = control.step(self.report(a + b))
        ticket = next(t for t in first["slots"] if t["vehicle_id"] == "a0")
        progress = [{**ticket, "state": "inside", "front_progress_m": 10, "speed": 0, "length": 5}]
        for time in (10, 50, 100):
            result = control.step(self.report(b, time, progress))
            self.assertFalse(any(c["action"] == "ENTER" for c in result["vehicle_commands"]))
        progress[0]["state"] = "cleared"
        result = control.step(self.report(b, 101, progress))
        self.assertEqual(result["vehicle_commands"][0]["action"], "ENTER")
        self.assertEqual(result["adaptive"]["minimum_service_seconds"], 20)
        self.assertEqual(result["metrics"]["platoon_clearing_ms"], 91000)

    def test_competing_queue_does_not_churn_groups_before_service_quantum(self):
        control = ReservationController("J1")
        a, b = self.queue("a"), self.queue("b")
        control.step(self.report(a + b))
        b += [dict(b[-1], vehicle_id="extra" + str(i)) for i in range(4)]
        early = control.step(self.report(a + b, 6))
        self.assertEqual(early["adaptive"]["group"], 0)
        self.assertIsNone(early["adaptive"]["pending_group"])
        later = control.step(self.report(a + b, 11))
        self.assertEqual(later["adaptive"]["group"], 2)

    def test_aged_competitor_is_served_after_current_service_quantum(self):
        control = ReservationController("J1")
        a, b = self.queue("a"), self.queue("b")
        control.step(self.report(a + b))
        control.controller.clearance_ewma = 30
        control.controller.phase_since = 59
        result = control.step(self.report(a + b, 61))
        self.assertEqual(result["adaptive"]["group"], 0)
        result = control.step(self.report(a + b, 80))
        self.assertEqual(result["adaptive"]["group"], 2)

    def test_dense_demand_keeps_receiving_and_lane_safety(self):
        cars = self.queue("a")
        cars[0]["receiving_space"] = False
        result = ReservationController("J1").step(self.report(cars))
        self.assertFalse(any(c["action"] == "ENTER" for c in result["vehicle_commands"]))

    def test_stationary_blocked_outside_lease_releases_group_without_faking_clearance(self):
        control = ReservationController("J1")
        a, b = self.queue("a"), self.queue("b")
        first = control.step(self.report(a))
        ticket = next(t for t in first["slots"] if t["vehicle_id"] == "a0")
        progress = [
            {
                **ticket,
                "state": "released",
                "front_progress_m": -0.101,
                "speed": 0,
                "parallel_ready": True,
                "length": 5,
            }
        ]
        a[0].update(receiving_space=False, distance=0.101)
        for t in (1, 2, 3):
            result = control.step(self.report(a + b, t, progress))
            self.assertFalse(result["withdrawn_leases"])
        result = control.step(self.report(a + b, 4, progress))
        self.assertEqual(result["withdrawn_leases"][0]["ticket_id"], ticket["ticket_id"])
        self.assertNotIn(ticket["ticket_id"], result["acknowledged_clears"])
        self.assertTrue(
            any(
                c["action"] == "ENTER" and c["vehicle_id"] == "b0"
                for c in result["vehicle_commands"]
            )
        )
        held = next(c for c in result["vehicle_commands"] if c["vehicle_id"] == "a0")
        self.assertEqual((held["action"], held["speed_ceiling_mps"]), ("HOLD", 0))

    def test_moving_or_entered_or_unaligned_body_cannot_withdraw(self):
        for change in (
            {"speed": 1},
            {"state": "inside"},
            {"front_progress_m": 0.01},
            {"parallel_ready": False},
        ):
            with self.subTest(change=change):
                control = ReservationController("J1")
                a, b = self.queue("a"), self.queue("b")
                first = control.step(self.report(a))
                ticket = first["slots"][0]
                progress = [
                    {
                        **ticket,
                        "state": "released",
                        "front_progress_m": -0.101,
                        "speed": 0,
                        "parallel_ready": True,
                        **change,
                    }
                ]
                a[0].update(receiving_space=False, distance=0.101)
                for t in (1, 10):
                    result = control.step(self.report(a + b, t, progress))
                    self.assertFalse(result["withdrawn_leases"])

    def test_stationary_hold_keeps_zero_ceiling_until_a_new_grant(self):
        control = ReservationController("J1")
        car = fixture.AdvanceTests().car(
            distance=0.101, speed=0, receiving_space=False, stationary_entry_hold=True
        )
        result = control.step(self.report([car]))
        self.assertEqual(result["vehicle_commands"][0]["speed_ceiling_mps"], 0)
        car["receiving_space"] = True
        result = control.step(self.report([car], 1))
        self.assertEqual(result["vehicle_commands"][0]["action"], "ENTER")

    def test_quiet_period_returns_to_advance_with_hysteresis(self):
        control = ReservationController("J1")
        control.step(self.report(self.queue("a")))
        for t in (1, 10, 20):
            self.assertEqual(control.step(self.report([], t))["adaptive"]["strategy"], "platoon")
        self.assertEqual(control.step(self.report([], 21))["adaptive"]["strategy"], "advance")


class CalendarLivenessTests(unittest.TestCase):
    def test_upstream_alignment_forecast_does_not_block_ready_crossing(self):
        f = fixture.AdvanceTests()
        control = ReservationController("J1")
        wrong = f.car(
            movement_id=None, planned_movement_id="a", lane_ready=False, speed=0, distance=80
        )
        control.step(f.report([wrong]))
        result = control.step(f.report([wrong, f.car("b", distance=40, speed=5)], 10))
        self.assertEqual(
            next(c for c in result["vehicle_commands"] if c["vehicle_id"] == "b")["action"], "ENTER"
        )

    def test_unaligned_stopped_head_cannot_starve_ready_crossing(self):
        f = fixture.AdvanceTests()
        control = ReservationController("J1")
        wrong = f.car(
            movement_id=None, planned_movement_id="a", lane_ready=False, speed=0, distance=5
        )
        control.step(f.report([wrong]))
        for t in (10, 20):
            result = control.step(f.report([wrong, f.car("b", distance=5, speed=0)], t))
            command = next(c for c in result["vehicle_commands"] if c["vehicle_id"] == "b")
            self.assertEqual(command["action"], "ENTER")
            self.assertNotEqual(result["vehicle_commands"][0]["action"], "ENTER")
