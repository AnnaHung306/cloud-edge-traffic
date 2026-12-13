import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from simulation.incidents import IncidentManager


class IncidentRouteOwnerTests(unittest.TestCase):
    def manager(self, schema, car):
        connection = SimpleNamespace(
            vehicle=Mock(), lane=SimpleNamespace(getLength=lambda lane: 200)
        )
        metadata = {"schema": schema, "regions": {"J1": "RA"}, "edges": [], "movements": []}
        observations = SimpleNamespace(current={"v1": car})
        manager = IncidentManager(
            connection,
            metadata,
            {"coordination": "global", "mode": "local", "incident_mode": "off", "incident_seed": 1},
            lambda event: None,
            observations,
        )
        manager.plans["i1"] = {"merge_lanes": [1]}
        return manager, connection

    def test_city_global_routing_preserves_current_turn_in_both_network_schemas(self):
        car = {"edge": "approach", "route": ("approach", "fault", "destination"), "route_index": 0}
        for schema in ("city24-reservation-v1", "city24-signals-v1"):
            with self.subTest(schema=schema):
                manager, connection = self.manager(schema, car)
                manager.divert(10, {"incident_id": "i1", "vehicle_id": "broken", "edge": "fault"})
                connection.vehicle.rerouteTraveltime.assert_not_called()
                connection.vehicle.setAdaptedTraveltime.assert_not_called()

    def test_local_safe_merge_still_runs_before_global_route_ownership_check(self):
        car = {
            "edge": "fault",
            "route": ("fault", "destination"),
            "route_index": 0,
            "lane": "fault_0",
            "lane_index": 0,
            "position_on_lane": 50,
            "distance_to_lane_end": 150,
            "lane_change_admitted": True,
        }
        manager, connection = self.manager("city24-signals-v1", car)
        item = {
            "incident_id": "i1",
            "vehicle_id": "broken",
            "edge": "fault",
            "lane": "fault_0",
            "position": 150,
            "local_merge_requests": 0,
        }
        manager.divert(10, item)
        connection.vehicle.changeLane.assert_called_once_with("v1", 1, 5)

    def test_near_turn_fault_merge_preserves_legal_next_lane(self):
        car = {
            "edge": "fault",
            "route": ("fault", "destination"),
            "route_index": 0,
            "lane": "fault_0",
            "lane_index": 0,
            "position_on_lane": 90,
            "distance_to_lane_end": 110,
            "lane_change_admitted": True,
        }
        manager, connection = self.manager("city24-signals-v1", car)
        manager.metadata["movements"] = [
            {"incoming": "fault", "outgoing": "destination", "lanes": [0]}
        ]
        manager.divert(
            10,
            {
                "incident_id": "i1",
                "vehicle_id": "broken",
                "edge": "fault",
                "lane": "fault_0",
                "position": 150,
                "local_merge_requests": 0,
            },
        )
        connection.vehicle.changeLane.assert_not_called()
