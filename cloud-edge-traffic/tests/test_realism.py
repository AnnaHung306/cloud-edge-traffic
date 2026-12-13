import tempfile
import unittest
from pathlib import Path

from services.cloud.app import CloudState
from services.edge.guidance import service_requests, vehicle_guidance
from services.edge.phases import advance_signal
from services.edge.traffic import TrafficController
from simulation.scenario import allowed_lanes, turn_direction


class RealismTests(unittest.TestCase):
    def test_occupied_junction_keeps_all_red_until_physically_clear(self):
        report = {
            "phase_count": 4,
            "phase": 0,
            "next_phase": 1,
            "switches": 1,
            "stage": "all-red",
            "phase_since": 13,
            "simulation_time": 15,
            "internal_vehicles": 1,
        }
        plan = advance_signal(report, 1, "cloud")
        self.assertEqual(plan["stage"], "all-red")
        report["internal_vehicles"] = 0
        self.assertEqual(advance_signal(report, 1, "cloud")["stage"], "green")

    def report(self):
        return {
            "intersection_id": "J1",
            "simulation_time": 10,
            "phase": 0,
            "stage": "green",
            "approaching": [
                {
                    "vehicle_id": "v1",
                    "incoming": "W1_J1",
                    "lane_index": 0,
                    "allowed_lanes": [2],
                    "movement_phase": 1,
                    "turn": "l",
                    "max_speed": 13.89,
                    "decel": 4,
                    "accel": 1.8,
                    "distance": 3,
                    "speed": 0,
                }
            ],
        }

    def test_left_turn_instruction_selects_dedicated_lane_and_keeps_red_permission(self):
        command = vehicle_guidance(self.report())[0]
        self.assertEqual(command["target_lane"], 2)
        self.assertEqual(command["action"], "CHANGE_LANE")
        self.assertEqual(command["permission"], "yield_stop")
        self.assertEqual(command["speed_ceiling_mps"], 0)
        self.assertEqual(command["valid_until"], 12)

    def test_green_clearance_does_not_implicitly_allow_yellow(self):
        report = self.report()
        report["approaching"][0].update(lane_index=2)
        report["phase"] = 1
        self.assertEqual(vehicle_guidance(report)[0]["action"], "CROSS")
        report["stage"] = "yellow"
        self.assertEqual(vehicle_guidance(report)[0]["action"], "HOLD")

    def test_edge_switch_to_yellow_also_withdraws_vehicle_permission(self):
        report = self.report()
        report.update(
            phase_count=4,
            phase_since=0,
            next_phase=0,
            switches=0,
            control="local",
            options=[{"phase": 0, "demand": 0}, {"phase": 1, "demand": 10}],
        )
        report["approaching"][0].update(movement_phase=0, allowed_lanes=[0])
        result = TrafficController(None).decide(report)
        self.assertEqual(result["signal_instruction"]["stage"], "yellow")
        self.assertEqual(result["vehicle_commands"][0]["permission"], "yield_stop")

    def test_blocked_only_legal_lane_waits_instead_of_illegal_turn(self):
        report = self.report()
        report["incidents"] = [{"lane": "W1_J1_2", "status": "reported"}]
        command = vehicle_guidance(report)[0]
        self.assertEqual(command["allowed_lanes"], [])
        self.assertEqual(command["reason"], "all_legal_lanes_blocked")
        self.assertEqual(command["action"], "HOLD")

    def test_all_junction_sizes_have_explicit_turn_permissions(self):
        self.assertEqual(allowed_lanes(3, "l"), [2])
        self.assertEqual(allowed_lanes(3, "s"), [0, 1])
        self.assertEqual(allowed_lanes(2, "l"), [1])
        for turn in ("l", "s", "r"):
            self.assertEqual(allowed_lanes(1, turn), [0])
        self.assertEqual(turn_direction((0, 0), (1, 0), (1, 1)), "l")
        self.assertEqual(turn_direction((0, 0), (1, 0), (1, -1)), "r")

    def test_rescue_signal_includes_merge_and_remote_detour_policy(self):
        report = self.report()
        report["incidents"] = [
            {
                "incident_id": "i1",
                "intersection_id": "J1",
                "vehicle_id": "v1",
                "edge": "J1_M12",
                "lane": "J1_M12_0",
                "lane_index": 0,
                "road_lanes": 3,
                "position": 60,
                "status": "reported",
            }
        ]
        req = service_requests(report)[0]
        self.assertEqual(req["type"], "tow_dispatch")
        self.assertEqual(req["merge_lanes"], [1, 2])
        self.assertEqual(req["penalty_seconds"], 300)
        report["incidents"][0]["status"] = "braking"
        self.assertEqual(service_requests(report)[0]["type"], "tow_prealert")

    def test_rescue_state_is_persistent_and_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "cloud.db")
            state = CloudState(path, "test")
            report = {
                "run_id": "r1",
                "intersection_id": "J1",
                "simulation_time": 10,
                "options": [],
                "incidents": [{"incident_id": "i1", "status": "reported", "lane": "e_0"}],
            }
            state.traffic_report(report)
            state.traffic_report(report)
            report["incidents"][0]["status"] = "cleared"
            state.traffic_report(report)
            restored = CloudState(path, "test")
            self.assertEqual(len(restored.rescue_requests("r1")), 1)
            self.assertEqual(restored.rescue_requests("r1")[0]["status"], "cleared")
