"""Reproduce a real tow stopping on the wrong lane inside the protected end zone."""

import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import sumolib
import traci

from simulation.city.demand import write_demand
from simulation.city.network import build_network
from simulation.city.physical import CityPhysical
from simulation.incidents import IncidentManager
from simulation.observations import Observations


class NativeRescueTests(unittest.TestCase):
    def test_multi_lane_stationary_queue_uses_actual_tow_lane_and_walk_time(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            meta = build_network(folder)
            meta["safety_profile"] = "merge_safe"
            edge = "J08_M08x14"
            positions = {
                "v-fault": 104.65,
                "block1": 97.15,
                "block2": 89.65,
                "block3": 82.15,
                "block4": 74.65,
                "tow-fixture": 66.65,
            }
            write_demand(
                folder,
                [
                    {
                        "vehicle_id": v,
                        "origin": "J08",
                        "destination": "M08x14",
                        "requested_departure": 0,
                        "route": [edge],
                    }
                    for v in positions
                ],
                meta,
            )
            tree = ET.parse(folder / "demand.rou.xml")
            for car in tree.findall("vehicle"):
                vid = car.get("id")
                tow = vid == "tow-fixture"
                car.set("type", "tow" if tow else "car")
                car.set("departPos", str(positions[vid]))
                car.set("departLane", "2" if tow else "1")
            tree.write(folder / "demand.rou.xml")
            traci.start(
                [
                    sumolib.checkBinary("sumo"),
                    "-n",
                    str(folder / "network.net.xml"),
                    "-r",
                    str(folder / "demand.rou.xml"),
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
                label="native-multilane-rescue",
            )
            c = traci.getConnection("native-multilane-rescue")
            try:
                c.simulationStep()
                for vid, pos in positions.items():
                    c.vehicle.setLaneChangeMode(vid, 512)
                    c.vehicle.setStop(
                        vid,
                        edge,
                        pos=92.65 if vid == "tow-fixture" else pos,
                        laneIndex=2 if vid == "tow-fixture" else 1,
                        duration=100000.0,
                    )
                c.vehicle.setSpeed("tow-fixture", 0)
                obs = Observations(c)
                obs.update()
                events = []
                manager = IncidentManager(
                    c, meta, {"incident_mode": "off", "incident_seed": 1}, events.append, obs
                )
                x, y = c.vehicle.getPosition("v-fault")
                item = {
                    "incident_id": "queue-regression",
                    "vehicle_id": "v-fault",
                    "tow_id": "tow-fixture",
                    "status": "dispatched",
                    "edge": edge,
                    "lane": edge + "_1",
                    "lane_index": 1,
                    "road_lanes": 3,
                    "position": 104.65,
                    "tow_stop_position": 92.65,
                    "tow_target_lane": 2,
                    "x": x,
                    "y": y,
                }
                manager.items = [item]
                physical = CityPhysical(meta, events.append)
                released = False
                restored = False
                arrived = 0
                for _ in range(500):
                    c.simulationStep()
                    obs.update()
                    physical.annotate_admission(obs.current)
                    physical.update(c.simulation.getTime(), obs)
                    manager.update(c.simulation.getTime())
                    if item.get("tow_staging_position") and not restored:
                        c.vehicle.setSpeed("tow-fixture", -1)
                        restored = True
                    if item["status"] == "cleared" and not released:
                        for vid in ("block1", "block2", "block3", "block4"):
                            if c.vehicle.isStopped(vid):
                                c.vehicle.resume(vid)
                        released = True
                    arrived += len(c.simulation.getArrivedIDList())
                    self.assertEqual(c.simulation.getCollidingVehiclesNumber(), 0)
                    self.assertEqual(c.simulation.getStartingTeleportNumber(), 0)
                    if arrived == 6:
                        break
                self.assertEqual(item["status"], "cleared")
                self.assertEqual(item["tow_actual_staging_lane"], 2)
                self.assertAlmostEqual(item["tow_staging_position"], 66.65, places=2)
                self.assertGreater(item["crew_walk_distance_m"], 38)
                self.assertGreaterEqual(
                    item["cleared_at"] - item["crew_departed_at"],
                    20 + item["crew_walk_distance_m"] / 1.4,
                )
                self.assertEqual(arrived, 6)
                self.assertEqual(physical.metrics["all_road_body_overlaps"], 0)
                self.assertEqual(physical.metrics["braking_limit_violations"], 0)
            finally:
                c.close()

    def test_real_tow_stages_without_unlocking_lane_changes_and_walks_before_repair(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            meta = build_network(folder)
            edge = "J16_M16x17"
            write_demand(
                folder,
                [
                    {
                        "vehicle_id": vid,
                        "origin": "J16",
                        "destination": "M16x17",
                        "requested_departure": 0,
                        "route": [edge],
                    }
                    for vid in ("v-fault", "tow-fixture")
                ],
                meta,
            )
            tree = ET.parse(folder / "demand.rou.xml")
            for car in tree.findall("vehicle"):
                tow = car.get("id") == "tow-fixture"
                car.set("type", "tow" if tow else "car")
                car.set("departPos", "100" if tow else "148.92")
                car.set("departLane", "0")
            tree.write(folder / "demand.rou.xml")
            traci.start(
                [
                    sumolib.checkBinary("sumo"),
                    "-n",
                    str(folder / "network.net.xml"),
                    "-r",
                    str(folder / "demand.rou.xml"),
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
                label="native-rescue-staging",
            )
            c = traci.getConnection("native-rescue-staging")
            events, missed = [], False
            try:
                c.simulationStep()
                c.vehicle.setStop("v-fault", edge, pos=148.92, laneIndex=0, duration=100000.0)
                c.vehicle.setStop("tow-fixture", edge, pos=136.92, laneIndex=1, duration=100000.0)
                c.vehicle.setLaneChangeMode("tow-fixture", 512)
                c.vehicle.setMaxSpeed("tow-fixture", 5)
                obs = Observations(c)
                obs.update()
                manager = IncidentManager(
                    c, meta, {"incident_mode": "off", "incident_seed": 1}, events.append, obs
                )
                x, y = c.vehicle.getPosition("v-fault")
                item = {
                    "incident_id": "regression-only",
                    "vehicle_id": "v-fault",
                    "tow_id": "tow-fixture",
                    "status": "dispatched",
                    "edge": edge,
                    "lane": edge + "_0",
                    "lane_index": 0,
                    "road_lanes": 2,
                    "position": 148.92,
                    "tow_stop_position": 136.92,
                    "tow_target_lane": 1,
                    "x": x,
                    "y": y,
                }
                manager.items = [item]
                for _ in range(240):
                    c.simulationStep()
                    obs.update()
                    car = obs.current.get("tow-fixture")
                    if car and car["speed"] < 0.1 and abs(car["position_on_lane"] - 136.92) < 1:
                        missed |= not c.vehicle.isStopped("tow-fixture")
                    manager.update(c.simulation.getTime())
                    self.assertEqual(c.simulation.getCollidingVehiclesNumber(), 0)
                    self.assertEqual(c.simulation.getStartingTeleportNumber(), 0)
                    if item["status"] == "cleared":
                        break
                self.assertTrue(missed, "The native missed stop must be reproduced")
                self.assertEqual(item["status"], "cleared")
                self.assertEqual(item["rescue_access"], "park_and_walk")
                self.assertEqual(item["tow_actual_staging_lane"], 0)
                self.assertGreaterEqual(
                    item["cleared_at"] - item["crew_departed_at"],
                    20 + item["crew_walk_distance_m"] / 1.4,
                )
                self.assertTrue(any(e["event"] == "tow_reachable_staging_planned" for e in events))
            finally:
                c.close()
