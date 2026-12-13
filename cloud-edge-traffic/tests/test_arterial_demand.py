import copy
import json
import unittest
from pathlib import Path

from services.cloud.city import CityPlanner
from simulation.city.arterial_demand import arterial_edges
from simulation.city.demand import requests
from tests import test_city as fixture


class ArterialDemandTests(unittest.TestCase):
    def test_surge_retains_exact_normal_community_stream_and_excludes_shortcuts(self):
        meta = json.loads(Path("work/city-network/metadata.json").read_text(encoding="utf-8"))
        base = {
            "seed": 74,
            "demand_plan": "arterial_city",
            "vehicles": 480,
            "demand_profile": "commute_day",
            "demand_seconds": 900,
        }
        ordinary = requests(copy.deepcopy(meta), base)
        surge = requests(
            meta, {**base, "vehicles": 1440, "demand_profile": "spillback", "demand_seconds": 600}
        )
        self.assertEqual(ordinary[:96], surge[:96])
        self.assertEqual(sum(t["route_scope"] == "community" for t in surge), 96)
        allowed = arterial_edges(meta)
        for trip in surge[96:]:
            for route in trip["candidates"]:
                self.assertTrue(set(route["edges"]) <= allowed)
        self.assertEqual(len(surge), 1440)

    def test_global_congestion_replan_keeps_arterial_constraint(self):
        body = fixture.CityTests().body()
        body["trips"] = body["trips"][:1]
        body["trips"][0]["route_scope"] = "arterial"
        for key, row in body["edge_model"].items():
            row["arterial"] = key != "b"
        planner = CityPlanner()
        planner.initialise(body)
        result = planner.update(
            {
                "run_id": "test",
                "simulation_time": 40,
                "roads": {"a": {"queue": 100, "mean_speed": 0}},
                "junctions": {},
                "incidents": [],
                "vehicles": [
                    {"vehicle_id": "v0", "remaining_route": ["s", "a", "d"], "can_reroute": True}
                ],
            }
        )
        self.assertEqual(result["vehicle_updates"][0]["route"], ["s", "a", "d"])
