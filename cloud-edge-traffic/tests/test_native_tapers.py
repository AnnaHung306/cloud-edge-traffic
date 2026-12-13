"""Native queues at disappearing lanes retain body guards and continuous changes."""

import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import sumolib
import traci

from simulation.city.demand import write_demand
from simulation.city.network import build_network
from simulation.city.physical import CityPhysical
from simulation.city.taper_merge import TaperMerge
from simulation.observations import Observations


class NativeTaperTests(unittest.TestCase):
    def test_retry_head_opens_rear_gap_before_safe_continuous_merge(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            meta = build_network(folder)
            meta["safety_profile"] = "merge_safe"
            incoming, outgoing = "J20_M20x21", "M20x21_J21"
            write_demand(
                folder,
                [
                    {
                        "vehicle_id": v,
                        "origin": "J20",
                        "destination": "J21",
                        "requested_departure": 0,
                        "route": [incoming, outgoing],
                    }
                    for v in ("head", "follower", "through")
                ],
                meta,
            )
            tree = ET.parse(folder / "demand.rou.xml")
            for car in tree.findall("vehicle"):
                vid = car.get("id")
                car.set("departLane", "0" if vid == "through" else "1")
                car.set("departPos", {"head": "121", "follower": "113.5", "through": "76"}[vid])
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
                label="native-retry-rear-gap",
            )
            c = traci.getConnection("native-retry-rear-gap")
            try:
                c.simulationStep()
                events, obs = [], Observations(c)
                obs.update()
                merger, physical = (
                    TaperMerge(c, meta, events.append),
                    CityPhysical(meta, events.append),
                )
                merger.retry_holds.add("head")
                merger.yields[incoming] = "head"
                c.vehicle.setStop("through", incoming, pos=76, laneIndex=0, duration=100000.0)
                merger.gates["through"] = {
                    "edge": incoming,
                    "position": 76,
                    "lane": 0,
                    "kind": "yield_gap",
                }
                arrived = 0
                physical.annotate_admission(obs.current)
                self.assertFalse(obs.current["head"]["lane_change_admitted"])
                for _ in range(700):
                    now = c.simulation.getTime()
                    physical.merge_caps = merger.update(now, obs, set())
                    physical.protect(now, obs, {})
                    c.simulationStep()
                    obs.update()
                    physical.annotate_admission(obs.current)
                    physical.update(c.simulation.getTime(), obs)
                    arrived += len(c.simulation.getArrivedIDList())
                    self.assertEqual(c.simulation.getCollidingVehiclesNumber(), 0)
                    if arrived == 3:
                        break
                self.assertEqual(arrived, 3, (obs.current, merger.gates, merger.retry_holds))
                self.assertGreaterEqual(merger.metrics["retry_forward_stages"], 1)
                self.assertEqual(physical.metrics["all_road_body_overlaps"], 0)
                self.assertEqual(physical.metrics["braking_limit_violations"], 0)
                self.assertTrue(
                    any(
                        e["event"] == "taper_merge_lane_completed"
                        and e["vehicle_id"] == "head"
                        and e["time"] - e["started"] >= 3
                        for e in events
                    )
                )
            finally:
                c.close()

    def test_native_unstarted_command_waits_for_next_gap_before_edge_end(self):
        """Deliberately drop one command; a real moving car closes the initial gap."""
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            meta = build_network(folder)
            incoming, outgoing = "J15_M15x21", "M15x21_J21"
            length = float(
                ET.parse(folder / "network.net.xml")
                .find(f"edge[@id='{incoming}']/lane")
                .get("length")
            )
            write_demand(
                folder,
                [
                    {
                        "vehicle_id": v,
                        "origin": "J15",
                        "destination": "J21",
                        "requested_departure": 0,
                        "route": [incoming, outgoing],
                    }
                    for v in (*[f"blocker{i}" for i in range(6)], "merger")
                ],
                meta,
            )
            tree = ET.parse(folder / "demand.rou.xml")
            for car in tree.findall("vehicle"):
                vid = car.get("id")
                car.set("departLane", "1" if vid == "merger" else "0")
                car.set(
                    "departPos", "5" if vid == "merger" else str(length - 40 - 9 * int(vid[-1]))
                )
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
                label="native-taper-unstarted",
            )
            c = traci.getConnection("native-taper-unstarted")
            events, dropped = [], []
            original = c.vehicle.changeLane
            try:
                c.simulationStep()
                length = c.lane.getLength(incoming + "_0")
                c.vehicle.setStop("blocker0", incoming, pos=length - 40, laneIndex=0, duration=50.0)
                c.route.add("retry-route", [incoming, outgoing])

                def first_command_unstarted(vid, target, duration):
                    if vid == "merger" and target == 0 and not dropped:
                        position = c.vehicle.getLanePosition(vid)
                        dropped.append(
                            {"time": c.simulation.getTime(), "distance": length - position}
                        )
                        c.vehicle.add(
                            "gap-cut-in",
                            "retry-route",
                            typeID=c.vehicle.getTypeID(vid),
                            departLane="0",
                            departPos=str(position - 30),
                            departSpeed=str(c.lane.getMaxSpeed(incoming + "_0")),
                        )
                        return
                    return original(vid, target, duration)

                c.vehicle.changeLane = first_command_unstarted
                obs = Observations(c)
                physical, merger = (
                    CityPhysical(meta, events.append),
                    TaperMerge(c, meta, events.append),
                )
                obs.update()
                physical.annotate_admission(obs.current)
                physical.merge_caps = merger.update(c.simulation.getTime(), obs, set())
                physical.protect(c.simulation.getTime(), obs, {})
                arrived = 0
                for _ in range(500):
                    c.simulationStep()
                    now = c.simulation.getTime()
                    obs.update()
                    physical.annotate_admission(obs.current)
                    physical.update(now, obs)
                    physical.merge_caps = merger.update(now, obs, set())
                    physical.protect(now, obs, {})
                    arrived += len(c.simulation.getArrivedIDList())
                    self.assertEqual(c.simulation.getCollidingVehiclesNumber(), 0)
                    if arrived == 8:
                        break
                self.assertTrue(
                    dropped, (arrived, obs.current, merger.gates, merger.changing, events[-8:])
                )
                self.assertLessEqual(dropped[0]["distance"], 31)
                self.assertEqual(
                    arrived, 8, (arrived, dropped, obs.current, merger.changing, merger.gates)
                )
                self.assertEqual(physical.metrics["all_road_body_overlaps"], 0)
                self.assertEqual(physical.metrics["braking_limit_violations"], 0)
                self.assertGreaterEqual(merger.metrics["native_unstarted_retries"], 1)
                self.assertTrue(
                    any(
                        e.get("event") == "taper_merge_lane_completed"
                        and e.get("retry")
                        and e["time"] - e["started"] >= 3
                        for e in events
                    )
                )
            finally:
                c.vehicle.changeLane = original
                c.close()

    def run_taper(self, incoming, outgoing, origin, destination, lanes):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            meta = build_network(folder)
            taper = next(
                t for t in meta["tapers"] if t["incoming"] == incoming and t["outgoing"] == outgoing
            )
            self.assertEqual((taper["from_lanes"], taper["to_lanes"]), (lanes, lanes - 1))
            write_demand(
                folder,
                [
                    {
                        "vehicle_id": f"merge-{i:03}",
                        "origin": origin,
                        "destination": destination,
                        "requested_departure": i // lanes,
                        "route": [incoming, outgoing],
                    }
                    for i in range(18)
                ],
                meta,
            )
            tree = ET.parse(folder / "demand.rou.xml")
            for i, car in enumerate(tree.findall("vehicle")):
                car.set("departLane", str(i % lanes))
                car.set("departPos", "5")
            tree.write(folder / "demand.rou.xml")
            label = "native-safe-taper-" + str(lanes)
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
                    "--lanechange-output",
                    str(folder / "lanechanges.xml"),
                    "--time-to-teleport",
                    "-1",
                    "--no-step-log",
                    "true",
                    "--duration-log.disable",
                    "true",
                    "--log",
                    str(folder / "sumo.log"),
                ],
                label=label,
            )
            c = traci.getConnection(label)
            events = []
            try:
                obs = Observations(c)
                physical = CityPhysical(meta, events.append)
                merger = TaperMerge(c, meta, events.append)
                arrived = teleports = 0
                for _ in range(600):
                    c.simulationStep()
                    now = c.simulation.getTime()
                    obs.update()
                    physical.annotate_admission(obs.current)
                    physical.update(now, obs)
                    physical.merge_caps = merger.update(now, obs, set())
                    physical.protect(now, obs, {})
                    arrived += len(c.simulation.getArrivedIDList())
                    teleports += c.simulation.getStartingTeleportNumber()
                    self.assertEqual(c.simulation.getCollidingVehiclesNumber(), 0)
                    if arrived == 18:
                        break
                self.assertEqual(arrived, 18, (arrived, obs.current))
                self.assertEqual(teleports, 0)
                self.assertEqual(physical.metrics["all_road_body_overlaps"], 0)
                self.assertEqual(physical.metrics["braking_limit_violations"], 0)
                needs_change = len(merger.rules[incoming][1]) < lanes
                if needs_change:
                    self.assertGreater(merger.metrics["completed_lane_changes"], 0)
                self.assertGreater(physical.metrics["merge_passages"], 0)
                self.assertFalse(merger.changing)
            finally:
                c.close()
            requests = [e for e in events if e["event"] == "taper_merge_lane_requested"]
            if needs_change:
                self.assertTrue(requests)
            self.assertTrue(all(e["distance"] >= 25 and e["speed"] <= 3.1 for e in requests))
            changes = ET.parse(folder / "lanechanges.xml").getroot()
            self.assertFalse(any(e.get("from", "").startswith(":M") for e in changes))
            self.assertNotIn(
                "could not finish continuous lane change",
                (folder / "sumo.log").read_text(encoding="utf-8"),
            )

    def test_three_to_two_with_queued_disappearing_lane(self):
        self.run_taper("J11_M11x12", "M11x12_J12", "J11", "J12", 3)

    def test_two_to_one_with_waiting_through_traffic(self):
        self.run_taper("J15_M15x21", "M15x21_J21", "J15", "J21", 2)


if __name__ == "__main__":
    unittest.main()
