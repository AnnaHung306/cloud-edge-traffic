import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from simulation.city.demand import requests
from simulation.city.junction_metrics import JunctionMetrics


class JunctionMetricsTests(unittest.TestCase):
    def test_tail_clearance_completed_and_cutoff_approach_are_separate(self):
        with TemporaryDirectory() as temp:
            meta = {
                "edges": [{"id": "in", "target": "J1"}],
                "junctions": ["J1"],
                "profiles": {"J1": 1},
            }
            metric = JunctionMetrics(Path(temp), meta)
            car = {
                "edge": "in",
                "route_index": 0,
                "route": ["in", "out"],
                "speed": 4,
                "position_on_lane": 20,
                "length": 5,
            }
            metric.update(0.5, SimpleNamespace(current={"v1": car}))
            metric.update(1, SimpleNamespace(current={"v1": {**car, "speed": 0}}))
            metric.update(1.5, SimpleNamespace(current={"v1": {**car, "edge": ":J1_0"}}))
            metric.update(
                2, SimpleNamespace(current={"v1": {**car, "edge": "out", "position_on_lane": 6}})
            )
            self.assertEqual(len(metric.active), 1)
            metric.update(
                2.5,
                SimpleNamespace(
                    current={"v1": {**car, "edge": "out", "position_on_lane": 8}, "v2": car}
                ),
            )
            result = metric.finish(3)
            self.assertEqual(result["1"]["completed_passes"], 1)
            self.assertEqual(result["1"]["unfinished_approaches"], 1)
            self.assertEqual(result["1"]["mean_approach_stop_seconds"], 0.5)
            self.assertEqual(result["1"]["stop_free_passes"], 0)

    def test_ending_trip_does_not_count_as_crossing(self):
        with TemporaryDirectory() as temp:
            meta = {
                "edges": [{"id": "in", "target": "J1"}],
                "junctions": ["J1"],
                "profiles": {"J1": 1},
            }
            metric = JunctionMetrics(Path(temp), meta)
            metric.update(
                0.5,
                SimpleNamespace(current={"v1": {"edge": "in", "route_index": 0, "route": ["in"]}}),
            )
            self.assertEqual(metric.finish(1)["1"]["observed_passes"], 0)

    def test_coverage_demand_keeps_od_and_times_identical_between_controls(self):
        meta = json.loads(Path("work/city-network/metadata.json").read_text(encoding="utf-8"))
        base = {
            "seed": 71,
            "origin": "W1",
            "destination": "E2",
            "vehicles": 48,
            "demand_profile": "offpeak",
            "demand_seconds": 900,
            "coverage_mix": True,
        }
        rows = [
            requests(meta, {**base, "mode": mode}) for mode in ("fixed", "local", "reservation")
        ]
        self.assertEqual(rows[0], rows[1])
        self.assertEqual(rows[0], rows[2])
        self.assertEqual(sum(t["trip_type"] == "small_junction_coverage" for t in rows[0]), 10)
