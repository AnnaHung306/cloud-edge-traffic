"""Real turn queues align upstream while native body and braking checks stay active."""

import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import sumolib
import traci

from simulation.city.approach_alignment import ApproachAlignment
from simulation.city.demand import write_demand
from simulation.city.network import build_network
from simulation.city.physical import CityPhysical
from simulation.city.taper_merge import TaperMerge
from simulation.observations import Observations
from simulation.owned_stop import insert_stop, remove_stop


class NativeAlignmentTests(unittest.TestCase):
    def test_opposite_lane_requests_keep_followers_back_and_finish_before_50m(self):
        edge = "M17x18_J18"
        self.run_alignment(
            edge,
            {
                "a_left": [edge, "J18_M12x18", "M12x18_J12", "J12_E1"],
                "b_right": [edge, "J18_M18x24", "M18x24_J24"],
                "c_follower": [edge, "J18_E2"],
            },
            {"a_left": 1, "b_right": 0},
            2,
        )

    def test_three_lane_left_turn_keeps_preparation_across_two_adjacent_changes(self):
        edge = "M13x14_J14"
        self.run_alignment(
            edge,
            {
                "a_left": [edge, "J14_M08x14", "M08x14_J08"],
                "c_follower": [edge, "J14_M14x15", "M14x15_J15"],
            },
            {"a_left": 2},
            2,
        )

    def test_second_lane_change_keeps_upstream_stop_until_real_gap_opens(self):
        edge = "M13x14_J14"
        self.run_alignment(
            edge,
            {
                "a_left": [edge, "J14_M08x14", "M08x14_J08"],
                "b_obstacle": [edge, "J14_M08x14", "M08x14_J08"],
                "c_follower": [edge, "J14_M14x15", "M14x15_J15"],
            },
            {"a_left": 2},
            2,
        )

    def test_unstarted_command_remains_at_zero_speed_until_native_retry(self):
        edge = "M13x14_J14"
        self.run_alignment(
            edge,
            {
                "a_left": [edge, "J14_M08x14", "M08x14_J08"],
                "c_follower": [edge, "J14_M14x15", "M14x15_J15"],
            },
            {"a_left": 2},
            2,
            defer_first=True,
        )

    def test_staged_owner_opens_real_rear_gap_before_lateral_request(self):
        edge = "M16x17_J16"
        self.run_alignment(
            edge,
            {
                "b_right": [edge, "J16_M10x16", "M10x16_J10"],
                "d_ahead": [edge, "J16_M15x16", "M15x16_J15"],
                "c_follower": [edge, "J16_M15x16", "M15x16_J15"],
            },
            {"b_right": 0},
            1,
        )

    def test_dense_neighbor_queue_keeps_room_for_both_adjacent_changes(self):
        edge = "M13x14_J14"
        routes = {"a_left": [edge, "J14_M08x14", "M08x14_J08"]}
        routes.update({f"block-{i}": [edge, "J14_M14x15", "M14x15_J15"] for i in range(16)})
        self.run_alignment(edge, routes, {"a_left": 2}, 2)

    def test_close_target_neighbours_pass_before_far_followers_yield(self):
        edge = "M16x17_J16"
        routes = {
            "b_right": [edge, "J16_M10x16", "M10x16_J10"],
            "c_follower": [edge, "J16_M15x16", "M15x16_J15"],
        }
        routes.update({f"queue-{i}": [edge, "J16_M15x16", "M15x16_J15"] for i in range(16)})
        self.run_alignment(edge, routes, {"b_right": 0}, 1)

    def test_delayed_first_change_reserves_space_for_the_second_change(self):
        edge = "M13x14_J14"
        self.run_alignment(
            edge,
            {
                "a_left": [edge, "J14_M08x14", "M08x14_J08"],
                "c_follower": [edge, "J14_M14x15", "M14x15_J15"],
            },
            {"a_left": 2},
            2,
            delay_admission=True,
        )

    def test_deferred_boundary_command_keeps_room_to_brake_and_retry(self):
        edge = "M17x18_J18"
        self.run_alignment(
            edge,
            {"a_left": [edge, "J18_M12x18", "M12x18_J12", "J12_E1"]},
            {"a_left": 1},
            1,
            defer_first=True,
            boundary=True,
        )

    def run_alignment(
        self,
        edge,
        routes,
        targets,
        changes,
        defer_first=False,
        delay_admission=False,
        boundary=False,
    ):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory)
            meta = build_network(p)
            meta["safety_profile"] = "merge_safe"
            write_demand(
                p,
                [
                    {
                        "vehicle_id": v,
                        "origin": "J17",
                        "destination": "E2"
                        if v == "c_follower"
                        else "E1"
                        if v == "a_left"
                        else "J24",
                        "requested_departure": 0,
                        "route": route,
                    }
                    for v, route in routes.items()
                ],
                meta,
            )
            tree = ET.parse(p / "demand.rou.xml")
            for v in tree.findall("vehicle"):
                vid = v.get("id")
                v.set("departLane", "1" if vid == "b_right" else "0")
                v.set("departPos", "32.5" if vid == "c_follower" else "40")
                if vid == "b_obstacle":
                    v.set("departLane", "2")
                    v.set("departPos", "128")
                    ET.SubElement(v, "stop", lane=edge + "_2", endPos="128", duration="100")
                if vid == "d_ahead":
                    length = next(r["length"] for r in meta["edges"] if r["id"] == edge)
                    v.set("departPos", str(length - 87))
                    ET.SubElement(
                        v, "stop", lane=edge + "_0", endPos=str(length - 87), duration="100"
                    )
                if vid == "b_right" and "d_ahead" in routes:
                    length = next(r["length"] for r in meta["edges"] if r["id"] == edge)
                    v.set("departPos", str(length - 100))
                if vid.startswith("block-"):
                    length = next(r["length"] for r in meta["edges"] if r["id"] == edge)
                    position = length - (5 + 8 * int(vid.split("-")[1]))
                    v.set("departLane", "1")
                    v.set("departPos", str(position))
                    ET.SubElement(v, "stop", lane=edge + "_1", endPos=str(position), duration="100")
                if vid.startswith("queue-"):
                    length = next(r["length"] for r in meta["edges"] if r["id"] == edge)
                    v.set("departLane", "0")
                    v.set("departPos", str(length - (5 + 8 * int(vid.split("-")[1]))))
                if vid == "c_follower" and any(k.startswith("queue-") for k in routes):
                    v.set("departLane", "1")
                    v.set("departPos", "20")
            tree.write(p / "demand.rou.xml")
            traci.start(
                [
                    sumolib.checkBinary("sumo"),
                    "-n",
                    str(p / "network.net.xml"),
                    "-r",
                    str(p / "demand.rou.xml"),
                    "--step-length",
                    ".5",
                    "--lanechange.duration",
                    "3",
                    "--time-to-teleport",
                    "-1",
                    "--no-step-log",
                    "true",
                    "--duration-log.disable",
                    "true",
                ],
                label="native-approach-alignment",
            )
            c = traci.getConnection("native-approach-alignment")
            try:
                deferred = []
                if defer_first:
                    original_change = c.vehicle.changeLane

                    def defer_once(vid, target, duration):
                        # Test-only command deferral; the production app always
                        # uses the real TraCI method. Actual retry moves in SUMO.
                        if vid == "a_left" and duration and not deferred:
                            deferred.append(vid)
                            return
                        return original_change(vid, target, duration)

                    c.vehicle.changeLane = defer_once
                events = []
                obs = Observations(c)
                align = ApproachAlignment(c, meta, events.append)
                physical = CityPhysical(meta, events.append)
                arrived = 0
                previous = {}
                released_queue = set()
                for _ in range(1600):
                    c.simulationStep()
                    obs.update()
                    physical.annotate_admission(obs.current)
                    now = c.simulation.getTime()
                    physical.update(now, obs)
                    if boundary and not deferred and "a_left" in obs.current:
                        car = obs.current["a_left"]
                        distance = car["distance_to_lane_end"]
                        car["lane_change_admitted"] = distance <= 69 or (
                            car["speed"] <= 0.1 and distance <= 70.1
                        )
                    if delay_admission and now < 100 and "a_left" in obs.current:
                        # Test-only temporary unavailability of lateral space.
                        # All movement and both lane changes still run in SUMO.
                        obs.current["a_left"]["lane_change_admitted"] = False
                    for vid, car in obs.current.items():
                        if vid in previous:
                            self.assertLessEqual(
                                car["speed"] - previous[vid], car["accel"] * 0.5 + 0.001
                            )
                        previous[vid] = car["speed"]
                        if car["edge"] == edge and vid in targets:
                            target = targets[vid]
                            if car["lane_index"] != target or abs(car["lateral_position"]) > 0.05:
                                self.assertGreater(car["distance_to_lane_end"], 50)
                    physical.merge_caps = align.update(now, obs, [])
                    physical.protect(now, obs, {})
                    for vid in obs.current:
                        if vid.startswith("queue-"):
                            if now < 100:
                                c.vehicle.setSpeed(vid, 0)
                            elif vid not in released_queue:
                                c.vehicle.setSpeed(vid, -1)
                                released_queue.add(vid)
                    arrived += len(c.simulation.getArrivedIDList())
                    self.assertEqual(c.simulation.getCollidingVehiclesNumber(), 0)
                    if arrived == len(routes):
                        break
                self.assertEqual(
                    arrived,
                    len(routes),
                    (obs.current, align.owners, align.gates, align.upstream, align.retry_holds),
                )
                self.assertEqual(physical.metrics["all_road_body_overlaps"], 0)
                self.assertEqual(physical.metrics["braking_limit_violations"], 0)
                self.assertEqual(align.metrics["late_approaches"], 0)
                completed = [e for e in events if e["event"] == "approach_alignment_lane_completed"]
                self.assertGreaterEqual(len(completed), changes)
                self.assertTrue(all(e["time"] - e["started"] >= 3 for e in completed))
                if "c_follower" in routes:
                    self.assertGreater(align.metrics["cooperative_yield_steps"], 0)
                if defer_first:
                    self.assertTrue(deferred)
                    self.assertGreater(align.metrics["native_unstarted_retries"], 0)
                if delay_admission:
                    first = next(
                        e
                        for e in events
                        if e["event"] == "approach_alignment_lane_requested"
                        and e["vehicle_id"] == "a_left"
                    )
                    self.assertGreaterEqual(first["distance"] + 1e-6, 95)
                if "d_ahead" in routes:
                    self.assertGreater(align.metrics["gap_opening_stages"], 0)
                    self.assertTrue(
                        any(
                            e["event"] == "approach_alignment_lane_requested" and e["time"] < 100
                            for e in events
                        )
                    )
            finally:
                c.close()

    def test_owned_stop_removal_preserves_another_controllers_stop(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory)
            meta = build_network(p)
            write_demand(
                p,
                [
                    {
                        "vehicle_id": "probe",
                        "origin": "J17",
                        "destination": "E2",
                        "requested_departure": 0,
                        "route": ["M17x18_J18", "J18_E2"],
                    }
                ],
                meta,
            )
            traci.start(
                [
                    sumolib.checkBinary("sumo"),
                    "-n",
                    str(p / "network.net.xml"),
                    "-r",
                    str(p / "demand.rou.xml"),
                    "--step-length",
                    ".5",
                    "--no-step-log",
                    "true",
                    "--duration-log.disable",
                    "true",
                ],
                label="native-owned-stops",
            )
            c = traci.getConnection("native-owned-stops")
            try:
                c.simulationStep()
                insert_stop(c, "probe", "M17x18_J18", 90, 0, 10000)
                for _ in range(100):
                    c.simulationStep()
                    if c.vehicle.isStopped("probe"):
                        break
                self.assertTrue(c.vehicle.isStopped("probe"))
                insert_stop(c, "probe", "M17x18_J18", 175, 0, 10000)
                self.assertEqual([s.endPos for s in c.vehicle.getStops("probe")], [90, 175])
                self.assertTrue(remove_stop(c, "probe", "M17x18_J18", 175, 0))
                self.assertEqual([s.endPos for s in c.vehicle.getStops("probe")], [90])
                self.assertTrue(c.vehicle.isStopped("probe"))
                insert_stop(c, "probe", "M17x18_J18", 175, 0, 10000)
                # The native stop must stay owned even while this live car is
                # excluded from the current alignment-candidate subset.
                from types import SimpleNamespace

                keeper = ApproachAlignment(c, meta, lambda e: None)
                keeper.current = {"probe": {}}
                keeper.gates["probe"] = {
                    "edge": "M17x18_J18",
                    "position": 90,
                    "lane": 0,
                    "kind": "merge_stage",
                }
                TaperMerge.update(
                    keeper, 0, SimpleNamespace(current={}, lanes={}), set(), present_ids={"probe"}
                )
                self.assertIn("probe", keeper.gates)
                keeper.remove_gate("probe")
                self.assertEqual([s.endPos for s in c.vehicle.getStops("probe")], [175])
                c.simulationStep()
                self.assertGreater(c.vehicle.getSpeed("probe"), 0)
                self.assertTrue(remove_stop(c, "probe", "M17x18_J18", 175, 0))
                self.assertEqual(c.vehicle.getStops("probe"), ())
                insert_stop(c, "probe", "J18_E2", 100, 0, 10000)
                insert_stop(c, "probe", "M17x18_J18", 175, 0, 10000)
                self.assertEqual(
                    [s.lane for s in c.vehicle.getStops("probe")], ["M17x18_J18_0", "J18_E2_0"]
                )
            finally:
                c.close()
