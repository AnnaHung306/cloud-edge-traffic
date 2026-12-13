import unittest
from itertools import pairwise

from services.region.app import Region
from simulation.incident_policy import RandomIncidents, prepare_incidents


class IncidentTests(unittest.TestCase):
    def sequence(self, seed, step=0.5):
        config = prepare_incidents(
            {"incident_mode": "random", "incident_seed": seed, "max_incidents": 3}
        )
        policy = RandomIncidents(config, step)
        candidates = [(f"v{i}", f"e{i}", 50) for i in range(20)]
        events, rows = [], []
        for i in range(int(20000 / step)):
            now = i * step
            chosen = policy.choose(candidates, now, rows)
            if chosen:
                events.append((now, chosen))
                rows.append({"vehicle_id": chosen[0], "edge": chosen[1], "status": "reported"})
                if len(rows) == 3:
                    break
        return events

    def test_independent_automatic_seed_is_saved_without_changing_traffic_seed(self):
        a = prepare_incidents({"seed": 42})
        b = prepare_incidents({"seed": 42})
        self.assertEqual(a["seed"], b["seed"])
        self.assertNotEqual(a["incident_seed"], b["incident_seed"])
        self.assertEqual(a["incident_seed_source"], "automatic")
        self.assertEqual(prepare_incidents(a), a)

    def test_random_timeline_replays_and_changes_with_event_seed(self):
        a = self.sequence(123)
        self.assertEqual(len(a), 3)
        self.assertEqual(a, self.sequence(123))
        self.assertNotEqual(a, self.sequence(124))
        self.assertTrue(all(b[0] - a[0] >= 30 for a, b in pairwise(a)))
        self.assertEqual(len({e[1][1] for e in a}), 3)

    def test_zero_probability_does_not_force_an_event(self):
        config = prepare_incidents(
            {"incident_mode": "random", "incident_seed": 1, "breakdown_rate": 0}
        )
        policy = RandomIncidents(config, 0.5)
        self.assertTrue(all(policy.choose([("v", "e", 50)], t, []) is None for t in range(300)))
        self.assertEqual(policy.trials, 300)

    def test_invalid_seed_and_limit_are_rejected(self):
        for config in ({"incident_seed": -1}, {"incident_seed": 2**32}, {"max_incidents": 6}):
            with self.assertRaises(ValueError):
                prepare_incidents(config)

    def region_body(self, road_lanes=1, active=True):
        incident = {
            "incident_id": "i1",
            "edge": "down",
            "lane": "down_0",
            "road_lanes": road_lanes,
            "status": "reported" if active else "cleared",
        }
        car = {
            "vehicle_id": "v",
            "movement_id": "m",
            "outgoing": "out",
            "waiting": 0,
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
        report = {
            "intersection_id": "J1",
            "run_id": "r",
            "simulation_time": 1,
            "approaching": [car],
            "progress": [],
            "incidents": [],
            "downstream_routes": [{"junction": "J2", "edge": "down", "outgoing": "out"}],
        }
        return {
            "run_id": "r",
            "simulation_time": 1,
            "coordination": "regional",
            "reports": [report],
            "peer_states": {"J2": {"incidents": [incident], "incoming_queues": {}}},
            "cloud_connected": False,
        }

    def region(self):
        region = Region("RA")
        region.configure(
            {
                "run_id": "r",
                "regions": {"J1": "RA", "J2": "RA"},
                "topologies": {
                    "J1": {
                        "movements": {"m": {"zones": ["x"], "path_length": 30, "outgoing": "out"}}
                    }
                },
            }
        )
        return region

    def test_single_lane_incident_stops_upstream_and_clearance_restores_capacity(self):
        region = self.region()
        result = region.decide(self.region_body())
        self.assertEqual(result["handoffs"][0]["quota_per_2s"], 0)
        self.assertEqual(result["decisions"]["J1"]["slots"], [])
        self.assertEqual(result["decisions"]["J1"]["incident_holds"], {"i1": 1})
        body = self.region_body(active=False)
        body["simulation_time"] = body["reports"][0]["simulation_time"] = 2
        result = region.decide(body)
        self.assertEqual(result["handoffs"][0]["quota_per_2s"], 3)
        self.assertEqual(len(result["decisions"]["J1"]["slots"]), 1)

    def test_partial_lane_incident_reduces_receiving_capacity(self):
        result = self.region().decide(self.region_body(road_lanes=3))
        self.assertEqual(result["handoffs"][0]["available_lanes"], 2)
        self.assertEqual(result["handoffs"][0]["quota_per_2s"], 2)
        self.assertEqual(len(result["decisions"]["J1"]["slots"]), 1)

    def test_repair_vehicle_can_reach_a_closed_lane_but_still_needs_physical_space(self):
        body = self.region_body()
        body["reports"][0]["approaching"][0]["is_tow"] = True
        self.assertEqual(len(self.region().decide(body)["decisions"]["J1"]["slots"]), 1)
        body = self.region_body()
        body["reports"][0]["approaching"][0].update(is_tow=True, receiving_space=False)
        self.assertEqual(self.region().decide(body)["decisions"]["J1"]["slots"], [])
