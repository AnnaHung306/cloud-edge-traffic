import random
import unittest
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree.ElementTree import Element, SubElement

from services.edge.phases import advance_signal
from services.region.app import Region
from services.region.signal_policy import signal_decision
from simulation.city.demand_profiles import RESIDENTIAL, sample
from simulation.city.flow_metrics import FlowMetrics
from simulation.city.physical import CityPhysical


class PeakTests(unittest.TestCase):
    def test_lane_change_braking_checks_remaining_target_corridor(self):
        physical = CityPhysical(
            {
                "tapers": [],
                "lane_shapes": [
                    {
                        "id": f"e_{i}",
                        "edge": "e",
                        "width": 3.2,
                        "shape": [(0, i * 3.2), (200, i * 3.2)],
                    }
                    for i in range(3)
                ],
            },
            lambda event: None,
        )
        changing = {
            "edge": "e",
            "lane": "e_0",
            "lane_index": 0,
            "position": (0, 0.533333),
            "angle": 84,
            "speed": 11,
            "lateral_position": 0.533333,
            "lateral_speed": 1.066667,
            "accel": 1.8,
            "decel": 4,
            "length": 5,
            "width": 1.8,
            "route_index": 0,
            "route": ["e", "next"],
            "position_on_lane": 50,
        }
        angled = {
            **changing,
            "lane": "e_2",
            "lane_index": 2,
            "position": (35, 6.4),
            "angle": 71,
            "speed": 0,
            "lateral_position": 0,
            "lateral_speed": 0,
        }
        caps = physical.clearance_caps({"changing": changing, "angled": angled})
        self.assertLess(caps["changing"], changing["speed"])
        straight = {**angled, "position": (35, 3.2), "angle": 90, "lane": "e_1"}
        self.assertIn(
            "changing", physical.clearance_caps({"changing": changing, "straight": straight})
        )
        changing.update(angle=90, lateral_position=0, lateral_speed=0, position=(0, 0))
        self.assertNotIn(
            "changing", physical.clearance_caps({"changing": changing, "angled": angled})
        )

    def test_angled_tail_remains_protected_after_front_enters_internal_lane(self):
        physical = CityPhysical(
            {
                "tapers": [],
                "lane_shapes": [
                    {
                        "id": "approach_1",
                        "edge": "approach",
                        "width": 3.2,
                        "shape": [(0, 0), (300, 0)],
                    }
                ],
            },
            lambda event: None,
        )
        follower = {
            "edge": "approach",
            "lane": "approach_1",
            "lane_index": 1,
            "position": (0, 0),
            "angle": 90,
            "lateral_speed": 0,
            "speed": 5.55,
            "accel": 1.8,
            "decel": 4,
            "length": 5,
            "width": 1.8,
        }
        tail = {
            **follower,
            "edge": ":J07_13",
            "lane": ":J07_13_0",
            "lane_index": 0,
            "position": (12, -3.2),
            "angle": 116.8875,
            "speed": 0.98,
        }
        caps = physical.clearance_caps({"rear": follower, "turning": tail})
        self.assertIn("rear", caps)
        self.assertLess(caps["rear"], follower["speed"])
        tail["angle"] = 90
        self.assertNotIn("rear", physical.clearance_caps({"rear": follower, "turning": tail}))

    def test_angled_stopped_car_is_detected_before_following_braking_limit(self):
        # Regression for the high-density native-signal failure at 620.5 seconds.
        meta = {
            "tapers": [],
            "lane_shapes": [
                {"id": "e_0", "edge": "e", "width": 3.2, "shape": [(0, 0), (200, 0)]},
                {"id": "e_1", "edge": "e", "width": 3.2, "shape": [(0, 3.2), (200, 3.2)]},
            ],
        }
        physical = CityPhysical(meta, lambda event: None)
        follower = {
            "edge": "e",
            "lane": "e_1",
            "lane_index": 1,
            "position": (0, 3.2),
            "angle": 90,
            "lateral_speed": 0,
            "speed": 13.284,
            "accel": 1.8,
            "decel": 4,
            "length": 5,
            "width": 1.8,
        }
        stopped = {
            **follower,
            "lane": "e_0",
            "lane_index": 0,
            "position": (54, 0),
            "angle": 117,
            "speed": 0,
        }
        caps = physical.clearance_caps({"follower": follower, "stopped": stopped})
        self.assertIn("follower", caps)
        safe = caps["follower"]
        self.assertAlmostEqual(1.5 * safe + safe * safe / (2 * 4), 54 - 5 - 3)

    def test_commute_has_two_peaks_and_directional_residential_flow(self):
        rng = random.Random(71)
        rows = [sample(rng, "commute_day", 900) for _ in range(10000)]
        counts = Counter(r[3] for r in rows)
        self.assertGreater(counts["am_peak"] / 216, 4 * counts["interpeak"] / 171)
        self.assertGreater(counts["pm_peak"] / 225, 5 * counts["night"] / 108)
        self.assertTrue(
            all(a in RESIDENTIAL for a, b, t, p, k in rows if k == "residential_to_work")
        )
        self.assertTrue(
            all(b in RESIDENTIAL for a, b, t, p, k in rows if k == "work_to_residential")
        )
        rng = random.Random(71)
        self.assertEqual(rows[:10], [sample(rng, "commute_day", 900) for _ in range(10)])

    def test_actuated_skips_empty_phase_and_keeps_idle_green(self):
        report = {
            "phase": 0,
            "phase_since": 0,
            "simulation_time": 50,
            "intersection_id": "J01",
            "options": [{"phase": i, "demand": 0, "oldest_wait": 0} for i in range(4)],
        }
        result = signal_decision(report, "local", {})
        self.assertEqual(result["desired_phase"], 0)
        self.assertFalse(result["competing_demand"])
        report["options"][2]["demand"] = 1
        self.assertEqual(signal_decision(report, "local", {})["desired_phase"], 2)
        state = {
            **report,
            "stage": "green",
            "phase_count": 4,
            "next_phase": 0,
            "switches": 0,
            "suppress_max_cycle": True,
            "minimum_green": 5,
        }
        self.assertEqual(advance_signal(state, 0, "local")["stage"], "green")
        self.assertEqual(advance_signal(state, 2, "local")["stage"], "yellow")
        state.update(stage="all-red", phase_since=45, internal_vehicles=1, next_phase=2)
        self.assertEqual(advance_signal(state, 2, "local")["stage"], "all-red")

    def test_cloud_and_edge_execute_identical_signal_policy(self):
        configure = {
            "run_id": "x",
            "control_method": "local",
            "topologies": {"J01": {}},
            "regions": {"J01": "RA"},
        }
        report = {
            "run_id": "x",
            "intersection_id": "J01",
            "simulation_time": 10,
            "phase": 0,
            "phase_since": 0,
            "approaching": [],
            "incidents": [],
            "options": [{"phase": i, "demand": int(i == 2), "oldest_wait": 0} for i in range(4)],
        }
        body = {
            "run_id": "x",
            "simulation_time": 10,
            "coordination": "local",
            "reports": [report],
            "peer_states": {},
        }
        a, b = Region("RA"), Region("RA")
        a.configure(configure)
        b.configure(configure)
        self.assertEqual(a.decide(body)["decisions"], b.decide(body)["decisions"])

    def test_spillback_requires_continuous_chain_and_counts_scheduled_stops(self):
        meta = {
            "junctions": {"A": [], "B": []},
            "corridors": [{"source": "A", "target": "B", "edges": ["a", "b"]}],
            "edge_model": {"a": {"length": 200}, "b": {"length": 200}},
        }
        config = {"vehicles": 25, "demand_seconds": 600, "demand_profile": "offpeak"}
        with TemporaryDirectory() as temp:
            f = FlowMetrics(Path(temp), meta, config)
            f.assignments = [
                {"vehicle_id": f"v{i}", "requested_departure": 0 if i < 20 else 500}
                for i in range(25)
            ]
            cars = {
                f"v{i}": {
                    "speed": 0,
                    "edge": "a" if pos < 200 else "b",
                    "position_on_lane": pos if pos < 200 else pos - 200,
                    "length": 5,
                    "fuel_mg_s": 10,
                    "co2_mg_s": 20,
                }
                for i, pos in enumerate(range(5, 386, 20))
            }
            obs = SimpleNamespace(current=cars)
            f.update(1, obs, 20, 0, "peak", Counter())
            self.assertEqual(f.latest["due_not_inserted"], 0)
            self.assertEqual(f.latest["future_demand"], 5)
            self.assertEqual(f.latest["spillback_corridors"], ["A>B"])
            self.assertEqual(sum(f.stopped.values()), 10)
            cars.clear()
            f.update(1.5, obs, 20, 0, "eco", Counter())
            self.assertFalse(f.latest["spillback_corridors"])
            f.file.close()

    def test_native_emissions_totals_include_unfinished_and_delay_is_censored(self):
        meta = {"junctions": {}, "corridors": []}
        with TemporaryDirectory() as temp:
            f = FlowMetrics(Path(temp), meta, {"vehicles": 2, "demand_seconds": 60})
            f.assignments = [
                {"vehicle_id": "v0", "requested_departure": 0},
                {"vehicle_id": "v1", "requested_departure": 0},
            ]
            rows = []
            for vid, arrival in (("v0", "10"), ("v1", "-1")):
                row = Element("tripinfo", id=vid, arrival=arrival)
                SubElement(row, "emissions", fuel_abs="1000", CO2_abs="2000")
                rows.append(row)
            result = f.finish(rows, 20, 0)
            self.assertEqual(result["restricted_mean_requested_elapsed_seconds"], 15)
            self.assertEqual(result["modeled_fuel_g"], 2)
            self.assertEqual(result["modeled_co2_g"], 4)

    def test_idle_clock_wakes_immediately_for_new_demand(self):
        # Real session scheduling with HTTP calls intercepted; checks the wake boundary.
        from simulation.city.session import CitySession

        with TemporaryDirectory() as temp:
            c = CitySession(
                Path(temp),
                {"mode": "reservation", "coordination": "local", "scheduling": "demand_aware"},
                {
                    "RA": "http://edge",
                    "RB": "http://edge",
                    "RC": "http://edge",
                    "RD": "http://edge",
                },
            )
            c.meta = {"regions": {"J01": "RA"}}
            report = {
                "intersection_id": "J01",
                "incoming_queues": {},
                "approaching": [],
                "progress": [],
                "internal_vehicles": 0,
            }

            def reply(url, body):
                return {
                    "decisions": {"J01": {"regional_holds": 0}},
                    "compute_cpu_seconds": 0,
                    "compute_wall_seconds": 0,
                }, 0

            try:
                with patch.object(c, "request", side_effect=reply) as send:
                    c.decide(0, [report])
                    self.assertEqual(send.call_count, 1)
                    c.decide(0.5, [report])
                    self.assertEqual(send.call_count, 1)
                    c.decide(1, [{**report, "approaching": [{"vehicle_id": "v0"}]}])
                    self.assertEqual(send.call_count, 2)
            finally:
                c.close()


if __name__ == "__main__":
    unittest.main()
