import unittest
from unittest.mock import patch

from services.cloud.city import CityPlanner
from shared.city_routing import shortest


class CityPlannerWorkTests(unittest.TestCase):
    def planner(self, mode="global"):
        planner = CityPlanner()
        planner.initialise(
            {
                "run_id": "work",
                "coordination": mode,
                "regions": {},
                "edge_model": {
                    edge: {
                        "length": 100,
                        "speed": 10,
                        "lanes": 1,
                        "target": edge,
                        "region": "RA",
                        "to_region": "RA",
                        "next": following,
                    }
                    for edge, following in (
                        ("s", ["a", "b"]),
                        ("a", ["d"]),
                        ("b", ["d"]),
                        ("d", []),
                    )
                },
                "trips": [
                    {
                        "vehicle_id": "v",
                        "requested_departure": 0,
                        "candidates": [{"edges": ["s", "a", "d"], "nodes": []}],
                    }
                ],
            }
        )
        return planner

    def report(self, now=10, reroute=True):
        return {
            "run_id": "work",
            "simulation_time": now,
            "roads": {},
            "junctions": {},
            "incidents": [],
            "vehicles": [
                {"vehicle_id": "v", "remaining_route": ["s", "a", "d"], "can_reroute": reroute}
            ],
        }

    def test_committed_vehicle_updates_eta_without_route_search(self):
        planner = self.planner()
        with patch("services.cloud.city.shortest", side_effect=AssertionError("unused search")):
            result = planner.update(self.report(reroute=False))["vehicle_updates"][0]
        self.assertFalse(result["changed"])
        self.assertEqual(result["latest_eta"], 40)
        self.assertEqual(result["route"], ["s", "a", "d"])

    def test_local_and_regional_modes_never_search_unused_alternatives(self):
        for mode in ("local", "regional"):
            with self.subTest(mode=mode):
                planner = self.planner(mode)
                with patch(
                    "services.cloud.city.shortest", side_effect=AssertionError("unused search")
                ):
                    result = planner.update(self.report())["vehicle_updates"][0]
                self.assertEqual(result["latest_eta"], 40)
                self.assertFalse(result["changed"])

    def test_cooldown_skips_search_but_boundary_still_allows_it(self):
        planner = self.planner()
        planner.trips["v"]["last_replan"] = 5
        with patch("services.cloud.city.shortest", side_effect=AssertionError("unused search")):
            planner.update(self.report(now=34.5))
        with patch("services.cloud.city.shortest", wraps=shortest) as search:
            planner.update(self.report(now=35))
        self.assertEqual(search.call_count, 1)
