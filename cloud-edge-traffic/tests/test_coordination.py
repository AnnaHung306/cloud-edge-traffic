import unittest

from services.cloud.coordinator import Coordinator
from services.edge.traffic import TrafficController
from services.metrics import HttpMetrics
from simulation.signals import SignalController


class CoordinationTests(unittest.TestCase):
    def test_downstream_report_changes_actual_recommendation(self):
        c = Coordinator()
        c.report(
            {
                "intersection_id": "J2",
                "simulation_time": 10,
                "incoming_queues": {"J1_J2": 20},
                "options": [],
            }
        )
        report = {
            "intersection_id": "J1",
            "simulation_time": 10,
            "options": [
                {"phase": 0, "demand": 12, "downstream": [{"junction": "J2", "edge": "J1_J2"}]},
                {"phase": 1, "demand": 6},
            ],
        }
        self.assertEqual(TrafficController(None).decide(report)["phase"], 0)
        plan = c.report(report)
        self.assertEqual(plan["phase"], 1)
        self.assertEqual(plan["options"][0]["downstream_queue"], 20)

    def test_stale_peer_is_excluded(self):
        c = Coordinator()
        c.report(
            {
                "intersection_id": "J2",
                "simulation_time": 1,
                "incoming_queues": {"J1_J2": 20},
                "options": [],
            }
        )
        plan = c.report(
            {
                "intersection_id": "J1",
                "simulation_time": 20,
                "options": [
                    {"phase": 0, "demand": 12, "downstream": [{"junction": "J2", "edge": "J1_J2"}]}
                ],
            }
        )
        self.assertEqual(plan["options"][0]["downstream_queue"], 0)

    def test_connection_failure_uses_explicit_local_degradation(self):
        c = TrafficController("http://127.0.0.1:1")
        d = c.decide(
            {
                "intersection_id": "J1",
                "simulation_time": 1,
                "control": "cloud",
                "options": [{"phase": 0, "demand": 1}],
            }
        )
        self.assertEqual(d["source"], "edge-safe-degraded")

    def test_metrics_quantiles_and_histogram(self):
        m = HttpMetrics()
        for t in (0.001, 0.002, 0.1):
            m.observe(t, 200)
        self.assertEqual(m.snapshot()["p95_ms"], 100)
        self.assertIn("http_request_duration_seconds_count 3", m.prometheus())

    def test_signal_enforces_yellow_and_all_red(self):
        class TrafficLight:
            def getControlledLinks(self, j):
                return [(("W1_J1_0", "J1_J2_0", ":x"),), (("S1_J1_0", "J1_J3_0", ":y"),)]

            def setRedYellowGreenState(self, j, s):
                self.state = s

        class Connection:
            trafficlight = TrafficLight()

        conn = Connection()
        controller = SignalController(conn, "J1")
        controller.update(5, 1, "local")
        self.assertEqual(conn.trafficlight.state, "Gr")
        controller.update(10, 1, "local")
        self.assertEqual(conn.trafficlight.state, "yr")
        controller.update(13, 1, "local")
        self.assertEqual(conn.trafficlight.state, "rr")
        controller.update(14, 1, "local")
        self.assertEqual(conn.trafficlight.state, "rG")
