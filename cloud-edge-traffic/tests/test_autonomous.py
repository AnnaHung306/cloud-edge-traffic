import unittest

from services.edge.reservations import ReservationController
from services.edge.trajectory import arrival_seconds, arrival_speed


class ReservationIntegrationTests(unittest.TestCase):
    def report(self, t=0, cars=None, progress=None, run="r1"):
        rows = {
            key: {"id": key, "zones": zones, "path_length": 30}
            for key, zones in [("a", ["x"]), ("b", ["x"]), ("c", ["c"])]
        }
        return {
            "run_id": run,
            "intersection_id": "J1",
            "simulation_time": t,
            "control": "reservation",
            "reservation_topology": {"movements": rows},
            "approaching": cars
            if cars is not None
            else [self.car("a"), self.car("b"), self.car("c")],
            "progress": progress or [],
        }

    def car(self, key):
        return {
            "vehicle_id": key,
            "movement_id": key,
            "waiting": 5,
            "outgoing": "out",
            "lane_head": True,
            "lane_ready": True,
            "distance": 5,
            "receiving_space": True,
            "accel": 1.8,
            "decel": 4,
            "speed": 0,
            "target_lane": 0,
            "allowed_lanes": [0],
            "turn": "s",
        }

    def test_conflicts_separate_compatible_vehicles_are_simultaneous(self):
        c = ReservationController("J1")
        d = c.step(self.report())
        self.assertNotIn("phase", d)
        self.assertEqual({s["vehicle_id"] for s in d["slots"]}, {"a", "c"})
        self.assertEqual(d["slots"][0]["slot_start_ms"], d["slots"][1]["slot_start_ms"])
        go = c.step(self.report(0.5))
        self.assertEqual(
            {x["vehicle_id"] for x in go["vehicle_commands"] if x["action"] == "ENTER"}, {"a", "c"}
        )

    def test_actual_occupancy_survives_estimated_end(self):
        c = ReservationController("J1")
        c.step(self.report(cars=[self.car("a")]))
        d = c.step(self.report(0.5, cars=[self.car("a")]))
        ticket = d["slots"][0]
        progress = [
            {
                "vehicle_id": "a",
                "ticket_id": ticket["ticket_id"],
                "movement_id": "a",
                "state": "inside",
            }
        ]
        for t in (100, 101, 102, 110):
            result = c.step(self.report(t, cars=[self.car("b")], progress=progress))
            self.assertFalse(any(x["action"] == "ENTER" for x in result["vehicle_commands"]))
        self.assertGreater(result["metrics"]["extensions"], 0)
        progress[0]["state"] = "cleared"
        result = c.step(self.report(111, cars=[self.car("b")], progress=progress))
        self.assertIn(ticket["ticket_id"], result["acknowledged_clears"])
        for i in range(1, 30):
            result = c.step(self.report(111 + i * 0.5, cars=[self.car("b")]))
            if result["vehicle_commands"][0]["action"] == "ENTER":
                break
        else:
            self.fail("Blocked vehicle did not recover after actual clearance")

    def test_wrong_lane_and_blocked_receiving_lane_do_not_get_granted(self):
        c = ReservationController("J1")
        a = self.car("a")
        a["lane_ready"] = False
        b = self.car("b")
        b["receiving_space"] = False
        d = c.step(self.report(cars=[a, b]))
        self.assertEqual(d["slots"], [])

    def test_duplicate_step_keeps_the_same_ticket(self):
        c = ReservationController("J1")
        a = c.step(self.report())
        b = c.step(self.report())
        self.assertEqual([x["ticket_id"] for x in a["slots"]], [x["ticket_id"] for x in b["slots"]])

    def test_clearance_blocked_car_does_not_own_the_conflict_resource(self):
        c = ReservationController("J1")
        rear, oblique_front = self.car("a"), self.car("b")
        rear["local_clearance_ready"] = False
        d = c.step(self.report(cars=[rear, oblique_front]))
        self.assertEqual({s["vehicle_id"] for s in d["slots"]}, {"b"})

    def test_recovery_of_in_progress_lease_blocks_conflicts(self):
        c = ReservationController("J1")
        p = [
            {
                "vehicle_id": "a",
                "ticket_id": "previous-process-lease",
                "movement_id": "a",
                "state": "inside",
            }
        ]
        d = c.step(self.report(100, cars=[self.car("b")], progress=p))
        self.assertEqual(d["metrics"]["recovered_occupancy"], 1)
        d = c.step(self.report(101, cars=[self.car("b")], progress=p))
        self.assertFalse(any(x["action"] == "ENTER" for x in d["vehicle_commands"]))

    def test_old_epoch_and_old_time_are_rejected(self):
        c = ReservationController("J1")
        c.step(self.report(10))
        with self.assertRaises(ValueError):
            c.step(self.report(9))
        c.step(self.report(0, run="r2"))
        with self.assertRaises(ValueError):
            c.step(self.report(11))

    def test_missed_uncommitted_window_gets_replanned(self):
        c = ReservationController("J1")
        d = c.step(self.report(cars=[self.car("a")]))
        old = d["slots"][0]["ticket_id"]
        d = c.step(self.report(10, cars=[self.car("a")]))
        self.assertNotEqual(d["slots"][0]["ticket_id"], old)
        self.assertEqual(d["vehicle_commands"][0]["action"], "HOLD")

    def test_acceleration_is_part_of_arrival_time(self):
        self.assertAlmostEqual(arrival_seconds(5, 0, 1.8, 4), (10 / 1.8) ** 0.5)
        self.assertGreater(arrival_seconds(10, 0, 1.8, 4), arrival_seconds(10, 5, 1.8, 4))
        self.assertTrue(0 < arrival_speed(10, 0, 4, 1.8, 4) <= 5)
