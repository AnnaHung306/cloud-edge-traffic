import tempfile
import unittest
from collections import Counter
from pathlib import Path
from xml.etree.ElementTree import Element

from runtime.replay import ReplayStore
from services.cloud.city import CityPlanner
from shared.city_routing import candidates, shortest
from simulation.city.metrics import finish
from simulation.city.network import catalogue
from simulation.city.physical import CityPhysical


class CityTests(unittest.TestCase):
    def body(self):
        model = {
            key: {
                "length": 100,
                "speed": 10,
                "lanes": 1,
                "target": key,
                "region": "RA",
                "to_region": "RA",
                "next": nxt,
            }
            for key, nxt in (("s", ["a", "b"]), ("a", ["d"]), ("b", ["d"]), ("d", []))
        }
        return {
            "run_id": "test",
            "coordination": "global",
            "edge_model": model,
            "regions": {},
            "trips": [
                {
                    "vehicle_id": f"v{i}",
                    "origin": "O",
                    "destination": "D",
                    "requested_departure": 0,
                    "cohort": "OD:0",
                    "candidates": [
                        {"edges": ["s", "a", "d"], "nodes": ["O", "A", "D"]},
                        {"edges": ["s", "b", "d"], "nodes": ["O", "B", "D"]},
                    ],
                }
                for i in range(6)
            ],
        }

    def test_city_has_24_junctions_four_regions_and_eight_gates(self):
        cat = catalogue()
        self.assertEqual(len(cat["junctions"]), 24)
        self.assertEqual(Counter(cat["profiles"].values()), {3: 4, 2: 12, 1: 8})
        self.assertEqual(Counter(cat["regions"].values()), {r: 6 for r in ("RA", "RB", "RC", "RD")})
        self.assertEqual(len(cat["gates"]), 8)
        for j in cat["junctions"]:
            self.assertEqual(sum(j in pair for pair in cat["pairs"]), 4)

    def test_forecast_assignment_distributes_equal_paths(self):
        planner = CityPlanner()
        plans = planner.initialise(self.body())["assignments"]
        self.assertEqual(len({tuple(p["route"]) for p in plans}), 2)
        body = self.body()
        body["coordination"] = "local"
        local = planner.initialise(body)["assignments"]
        self.assertEqual(len({tuple(p["route"]) for p in local}), 1)

    def test_global_update_retains_first_eta_and_avoids_incident(self):
        planner = CityPlanner()
        first = planner.initialise(self.body())["assignments"][0]["first_eta"]
        update = planner.update(
            {
                "run_id": "test",
                "simulation_time": 10,
                "roads": {},
                "junctions": {},
                "incidents": [
                    {
                        "incident_id": "i",
                        "edge": "a",
                        "status": "reported",
                        "lane": "a_0",
                        "road_lanes": 2,
                    }
                ],
                "vehicles": [
                    {"vehicle_id": "v0", "remaining_route": ["s", "a", "d"], "can_reroute": True}
                ],
            }
        )
        car = update["vehicle_updates"][0]
        self.assertTrue(car["changed"])
        self.assertEqual(car["route"], ["s", "b", "d"])
        self.assertEqual(car["first_eta"], first)
        self.assertGreater(car["latest_eta"], first)

    def test_committed_car_keeps_route(self):
        planner = CityPlanner()
        planner.initialise(self.body())
        update = planner.update(
            {
                "run_id": "test",
                "simulation_time": 10,
                "roads": {},
                "junctions": {},
                "incidents": [
                    {
                        "incident_id": "i",
                        "edge": "a",
                        "status": "reported",
                        "lane": "a_0",
                        "road_lanes": 2,
                    }
                ],
                "vehicles": [
                    {"vehicle_id": "v0", "remaining_route": ["s", "a", "d"], "can_reroute": False}
                ],
            }
        )
        self.assertFalse(update["vehicle_updates"][0]["changed"])

    def test_global_replan_preserves_current_approach_turn(self):
        planner = CityPlanner()
        body = self.body()
        body["regions"] = {"J01": "RA"}
        body["edge_model"]["s"]["target"] = "J01"
        planner.initialise(body)
        update = planner.update(
            {
                "run_id": "test",
                "simulation_time": 10,
                "roads": {},
                "junctions": {},
                "incidents": [
                    {
                        "incident_id": "i",
                        "edge": "a",
                        "status": "reported",
                        "lane": "a_0",
                        "road_lanes": 2,
                    }
                ],
                "vehicles": [
                    {"vehicle_id": "v0", "remaining_route": ["s", "a", "d"], "can_reroute": True}
                ],
            }
        )
        self.assertEqual(update["vehicle_updates"][0]["route"][:2], ["s", "a"])

    def test_arrival_spread_keeps_incomplete_groups_out_of_success_rate(self):
        plans = CityPlanner().initialise(self.body())["assignments"]
        rows = [
            Element("tripinfo", id="v0", depart="0", arrival="100"),
            Element("tripinfo", id="v1", depart="5", arrival="140"),
        ]
        with tempfile.TemporaryDirectory() as d:
            result = finish(Path(d), plans, rows, {})
        self.assertEqual(result["completed_trips"], 2)
        self.assertEqual(result["comparable_cohorts"], 0)
        self.assertEqual(result["incomplete_multi_vehicle_cohorts"], 1)
        self.assertIsNone(result["within_60_rate"])

    def test_edge_routes_use_only_legal_connections(self):
        graph = {"s": ["a", "b"], "a": ["d"], "b": ["d"], "d": []}
        result = shortest(graph, "s", "d", lambda e: 50 if e == "a" else 1)
        self.assertEqual(result[0], ["s", "b", "d"])

    def test_stopped_oblique_car_keeps_neighbour_clear(self):
        physical = CityPhysical(
            {
                "tapers": [],
                "lane_shapes": [
                    {
                        "id": f"road_{i}",
                        "edge": "road",
                        "width": 3.2,
                        "shape": [(0, i * 3.2), (300, i * 3.2)],
                    }
                    for i in range(2)
                ],
            },
            lambda e: None,
        )
        common = {
            "edge": "road",
            "lateral_speed": 0,
            "length": 5,
            "width": 1.8,
            "decel": 4,
            "accel": 1.8,
        }
        cars = {
            "front": {
                **common,
                "lane": "road_0",
                "lane_index": 0,
                "angle": 128.68,
                "position": (284.6, 0),
                "speed": 0,
            },
            "rear": {
                **common,
                "lane": "road_1",
                "lane_index": 1,
                "angle": 90,
                "position": (278.45, 3.2),
                "speed": 1.8,
            },
        }
        self.assertEqual(physical.clearance_caps(cars)["rear"], 0)
        cars["front"]["angle"] = 90
        self.assertNotIn("rear", physical.clearance_caps(cars))

    def test_urban_candidates_never_use_other_gate_as_shortcut(self):
        cat = catalogue()
        meta = {
            **cat,
            "corridors": [
                {"source": a, "target": b, "edges": [a + "_" + b], "time": 20}
                for pair in cat["pairs"]
                for a, b in (pair, pair[::-1])
            ],
        }
        for route in candidates(meta, "W1", "E2"):
            self.assertTrue(all(n in cat["junctions"] for n in route["nodes"][1:-1]))

    def test_replay_seeks_and_refreshes_the_index(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "frames.ndjson"
            path.write_text('{"time":0.5}\n{"time":5}\n', encoding="utf-8")
            store = ReplayStore()
            self.assertEqual(store.read(path, 1), ({"time": 5}, 2))
            with path.open("a", encoding="utf-8") as out:
                out.write('{"time":10}\n')
            self.assertEqual(store.read(path, 2), ({"time": 10}, 3))
            self.assertEqual(len(store.indices[str(path)][1]), 3)


if __name__ == "__main__":
    unittest.main()
