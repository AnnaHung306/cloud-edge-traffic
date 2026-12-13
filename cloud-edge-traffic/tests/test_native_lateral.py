"""Native SUMO regression: entry buffer clears before continuous lane changing."""

import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import sumolib
import traci

from services.edge.reservations import ReservationController
from simulation.city.demand import write_demand
from simulation.city.network import build_network
from simulation.city.physical import CityPhysical
from simulation.city.signal_adapter import NativeSignalAdapter, enable_signals
from simulation.observations import Observations
from simulation.reservation_adapter import ReservationAdapter
from simulation.reservation_geometry import build_topologies


class NativeLateralTests(unittest.TestCase):
    def test_native_speed_gain_change_does_not_begin_inside_mid_connector(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            meta = build_network(folder)
            write_demand(
                folder,
                [
                    {
                        "vehicle_id": v,
                        "origin": "J07",
                        "destination": "J08",
                        "requested_departure": 0,
                        "route": ["J07_M07x08", "M07x08_J08"],
                    }
                    for v in ("lead", "rear")
                ],
                meta,
            )
            tree = ET.parse(folder / "demand.rou.xml")
            for car in tree.findall("vehicle"):
                car.set("departLane", "0")
                car.set("departPos", "150" if car.get("id") == "lead" else "125")
            tree.write(folder / "demand.rou.xml")
            label = "native-preempt-mid-change"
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
                    "--no-step-log",
                    "true",
                    "--duration-log.disable",
                    "true",
                ],
                label=label,
            )
            c = traci.getConnection(label)
            try:
                obs = Observations(c)
                physical = CityPhysical(meta, lambda e: None)
                for _ in range(240):
                    c.simulationStep()
                    obs.update()
                    now = c.simulation.getTime()
                    if "lead" in obs.current:
                        c.vehicle.setSpeed("lead", 2)
                    physical.annotate_admission(obs.current)
                    physical.update(now, obs)
                    physical.protect(now, obs, {})
                    self.assertEqual(c.simulation.getCollidingVehiclesNumber(), 0)
                self.assertEqual(physical.metrics["all_road_body_overlaps"], 0)
                self.assertEqual(physical.metrics["braking_limit_violations"], 0)
            finally:
                c.close()
            changes = ET.parse(folder / "lanechanges.xml").getroot()
            self.assertFalse(any(row.get("from", "").startswith(":M") for row in changes))

    def test_two_native_parallel_cars_cross_with_distinct_leases_and_body_checks(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            meta = build_network(folder)
            meta["reservation_policy"] = "convoy"
            topologies = build_topologies(folder / "network.net.xml", meta)
            self.assertEqual(
                sum(
                    len(r["parallel_straight"])
                    for t in topologies.values()
                    for r in t["movements"].values()
                )
                // 2,
                64,
            )
            write_demand(
                folder,
                [
                    {
                        "vehicle_id": vid,
                        "origin": "W1",
                        "destination": "J08",
                        "requested_departure": 0,
                        "route": ["W1_J07", "J07_M07x08", "M07x08_J08"],
                    }
                    for vid in ("v1", "v2")
                ],
                meta,
            )
            tree = ET.parse(folder / "demand.rou.xml")
            for index, car in enumerate(tree.findall("vehicle")):
                car.set("departPos", "260")
                car.set("departLane", str(index))
            tree.write(folder / "demand.rou.xml")
            label = "native-certified-parallel"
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
                    "--no-step-log",
                    "true",
                    "--duration-log.disable",
                    "true",
                    "--collision.check-junctions",
                    "true",
                ],
                label=label,
            )
            c = traci.getConnection(label)
            try:
                obs = Observations(c)
                events = []
                adapter = ReservationAdapter(c, "J07", meta, topologies["J07"], obs, events.append)
                controller = ReservationController("J07")
                physical = CityPhysical(meta, events.append)
                parallel = False
                arrived = 0
                for _ in range(100):
                    c.simulationStep()
                    now = c.simulation.getTime()
                    obs.update()
                    for vid in obs.current:
                        c.vehicle.setLaneChangeMode(vid, 512)
                    physical.annotate_admission(obs.current)
                    physical.update(now, obs)
                    decision = controller.step(adapter.report(now, "native-parallel", []))
                    adapter.apply(now, decision)
                    physical.protect(now, obs, {"J07": adapter})
                    parallel = parallel or len(adapter.leases) == 2
                    arrived += c.simulation.getArrivedNumber()
                    self.assertEqual(c.simulation.getCollidingVehiclesNumber(), 0)
                self.assertTrue(parallel)
                self.assertEqual(arrived, 2)
                self.assertEqual(physical.metrics["all_road_body_overlaps"], 0)
                self.assertEqual(physical.metrics["braking_limit_violations"], 0)
            finally:
                c.close()

    def test_native_signal_report_runs_the_shared_lane_recovery(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            meta = build_network(folder)
            meta["lane_recovery"] = "legal_detour"
            enable_signals(folder, meta)
            topology = build_topologies(folder / "network.net.xml", meta)
            write_demand(folder, [], meta)
            label = "native-common-driver-signals"
            traci.start(
                [
                    sumolib.checkBinary("sumo"),
                    "-n",
                    str(folder / "network.net.xml"),
                    "-r",
                    str(folder / "demand.rou.xml"),
                    "--step-length",
                    ".5",
                    "--no-step-log",
                    "true",
                    "--duration-log.disable",
                    "true",
                ],
                label=label,
            )
            c = traci.getConnection(label)
            try:
                obs = Observations(c)
                adapter = NativeSignalAdapter(
                    c, "J08", meta, topology["J08"], obs, lambda e: None, "fixed"
                )
                c.simulationStep()
                obs.update()
                report = adapter.report(0.5, "shared-driver-native", [])
                self.assertEqual(report["control"], "signal")
                self.assertIsNotNone(adapter.recovery)
            finally:
                c.close()

    def test_brakes_during_native_lane_change_before_angled_target_lane_tail(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            meta = build_network(folder)
            edge = "M02x08_J08"
            write_demand(
                folder,
                [
                    {
                        "vehicle_id": vid,
                        "origin": "J02",
                        "destination": "J08",
                        "requested_departure": 12 if vid == "rear" else 0,
                        "route": [edge],
                    }
                    for vid in ("lead", "front", "rear")
                ],
                meta,
            )
            demand = ET.parse(folder / "demand.rou.xml")
            for row in demand.findall("vehicle"):
                vid = row.get("id")
                row.set("departPos", {"lead": "85", "front": "46", "rear": "50"}[vid])
                row.set("departLane", "2" if vid == "lead" else "0")
                row.set("departSpeed", {"lead": "0", "front": "8", "rear": "11"}[vid])
            demand.write(folder / "demand.rou.xml")
            label = "native-target-lane-tail"
            traci.start(
                [
                    sumolib.checkBinary("sumo"),
                    "-n",
                    str(folder / "network.net.xml"),
                    "-r",
                    str(folder / "demand.rou.xml"),
                    "--step-length",
                    "0.5",
                    "--lanechange.duration",
                    "3",
                    "--no-step-log",
                    "true",
                    "--duration-log.disable",
                    "true",
                ],
                label=label,
            )
            c = traci.getConnection(label)
            try:
                c.simulationStep()
                for vid in ("lead", "front"):
                    c.vehicle.setLaneChangeMode(vid, 512)
                c.vehicle.setSpeed("lead", 0)
                c.vehicle.setSpeed("front", 8)
                c.vehicle.changeLane("front", 1, 3)
                for _ in range(6):
                    c.simulationStep()
                c.vehicle.setSpeed("front", 2.7)
                c.vehicle.changeLane("front", 2, 3)
                while "rear" not in c.vehicle.getIDList():
                    c.simulationStep()
                # The angled stopped pose comes from real native continuous lane changing.
                self.assertLess(c.vehicle.getAngle("front"), 163)
                c.vehicle.setLaneChangeMode("rear", 512)
                c.vehicle.changeLane("rear", 1, 3)
                obs = Observations(c)
                physical = CityPhysical(meta, lambda event: None)
                caps_seen = 0
                speeds = []
                for _ in range(30):
                    c.simulationStep()
                    obs.update()
                    if "rear" not in obs.current:
                        break
                    physical.update(c.simulation.getTime(), obs)
                    physical.annotate_admission(obs.current)
                    caps_seen += "rear" in physical.clearance_caps(obs.current)
                    physical.protect(c.simulation.getTime(), obs, {})
                    c.vehicle.setLaneChangeMode("rear", 512)
                    speeds.append(obs.current["rear"]["speed"])
                self.assertGreater(caps_seen, 0)
                self.assertLess(min(speeds), 8)
                self.assertEqual(physical.metrics["all_road_body_overlaps"], 0)
                self.assertEqual(physical.metrics["braking_limit_violations"], 0)
            finally:
                c.close()

    def test_queued_cars_wait_for_body_sweep_clearance_before_new_lane_change(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            meta = build_network(folder)
            write_demand(
                folder,
                [
                    {
                        "vehicle_id": vid,
                        "origin": "S1",
                        "destination": "J14",
                        "requested_departure": 0,
                        "route": ["S1_J20", "J20_M14x20", "M14x20_J14"],
                    }
                    for vid in ("front", "rear")
                ],
                meta,
            )
            demand = ET.parse(folder / "demand.rou.xml")
            for row in demand.findall("vehicle"):
                row.set("departPos", "110" if row.get("id") == "front" else "100")
                row.set("departLane", "0" if row.get("id") == "front" else "1")
            demand.write(folder / "demand.rou.xml")
            label = "native-queued-sweep"
            traci.start(
                [
                    sumolib.checkBinary("sumo"),
                    "-n",
                    str(folder / "network.net.xml"),
                    "-r",
                    str(folder / "demand.rou.xml"),
                    "--step-length",
                    "0.5",
                    "--lanechange.duration",
                    "3",
                    "--no-step-log",
                    "true",
                    "--duration-log.disable",
                    "true",
                ],
                label=label,
            )
            c = traci.getConnection(label)
            try:
                c.simulationStep()
                obs = Observations(c)
                physical = CityPhysical(meta, lambda event: None)
                for vid in ("front", "rear"):
                    c.vehicle.setSpeed(vid, 0)
                    c.vehicle.setLaneChangeMode(vid, 512)
                for _ in range(6):
                    c.simulationStep()
                    obs.update()
                    physical.annotate_admission(obs.current)
                    physical.protect(c.simulation.getTime(), obs, {})
                    physical.update(c.simulation.getTime(), obs)
                    self.assertFalse(obs.current["rear"]["lane_change_admitted"])
                    self.assertEqual(c.vehicle.getLaneChangeMode("rear"), 512)
                c.vehicle.setSpeed("front", 5)
                for _ in range(30):
                    c.simulationStep()
                    obs.update()
                    physical.annotate_admission(obs.current)
                    physical.protect(c.simulation.getTime(), obs, {})
                    physical.update(c.simulation.getTime(), obs)
                    if obs.current["rear"]["lane_change_admitted"]:
                        break
                self.assertTrue(obs.current["rear"]["lane_change_admitted"])
                self.assertEqual(c.vehicle.getLaneChangeMode("rear"), 1621)
                self.assertGreater(physical.metrics["lane_change_clearance_restricted_steps"], 0)
            finally:
                c.close()

    def test_late_lane_change_finishes_before_entering_junction(self):
        self._late_lane_change_case()

    def test_lane_change_finishes_before_arriving_at_destination(self):
        self._late_lane_change_case(final_destination=True)

    def _late_lane_change_case(self, final_destination=False):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            meta = build_network(folder)
            write_demand(
                folder,
                [
                    {
                        "vehicle_id": "late-car",
                        "origin": "S1",
                        "destination": "J20" if final_destination else "J14",
                        "requested_departure": 0,
                        "route": ["S1_J20"]
                        if final_destination
                        else ["S1_J20", "J20_M14x20", "M14x20_J14"],
                    }
                ],
                meta,
            )
            lane = ET.parse(folder / "network.net.xml").find("edge[@id='S1_J20']/lane")
            demand = ET.parse(folder / "demand.rou.xml")
            endpoint = (
                float(demand.find("vehicle").get("arrivalPos"))
                if final_destination
                else float(lane.get("length"))
            )
            demand.find("vehicle").set("departPos", str(endpoint - 8))
            demand.find("vehicle").set("departLane", "0")
            demand.write(folder / "demand.rou.xml")
            label = "native-late-lane-change"
            traci.start(
                [
                    sumolib.checkBinary("sumo"),
                    "-n",
                    str(folder / "network.net.xml"),
                    "-r",
                    str(folder / "demand.rou.xml"),
                    "--step-length",
                    "0.5",
                    "--lanechange.duration",
                    "3",
                    "--no-step-log",
                    "true",
                    "--duration-log.disable",
                    "true",
                    "--log",
                    str(folder / "sumo.log"),
                ],
                label=label,
            )
            connection = traci.getConnection(label)
            try:
                connection.simulationStep()
                observations = Observations(connection)
                physical = CityPhysical(meta, lambda event: None)
                vehicle = connection.vehicle
                vehicle.setLaneChangeMode("late-car", 512)
                vehicle.setSpeed("late-car", 2.7)
                for _ in range(3):
                    connection.simulationStep()
                start = connection.simulation.getTime()
                vehicle.changeLane("late-car", 1, 10)
                complete = None
                entered = False
                for _ in range(30):
                    connection.simulationStep()
                    observations.update()
                    if final_destination and "late-car" in connection.simulation.getArrivedIDList():
                        entered = True
                        self.assertIsNotNone(complete)
                        break
                    car = observations.current["late-car"]
                    if car["edge"] != "S1_J20":
                        entered = True
                        self.assertIsNotNone(complete)
                        physical.protect(connection.simulation.getTime(), observations, {})
                        self.assertEqual(vehicle.getLaneChangeMode("late-car"), 512)
                        break
                    if car["lane_index"] == 1 and abs(car["lateral_position"]) < 0.01:
                        complete = connection.simulation.getTime()
                    physical.protect(connection.simulation.getTime(), observations, {})
                self.assertTrue(entered)
                self.assertGreaterEqual(complete - start, 3)
                self.assertGreater(physical.metrics["lane_end_clearance_holds"], 0)
            finally:
                connection.close()
            self.assertNotIn(
                "could not finish continuous lane change",
                (folder / "sumo.log").read_text(encoding="utf-8"),
            )

    def test_entry_straight_buffer_and_native_three_second_lane_change(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            meta = build_network(folder)
            write_demand(
                folder,
                [
                    {
                        "vehicle_id": "kinematic-car",
                        "origin": "S1",
                        "destination": "E2",
                        "requested_departure": 0,
                        "route": [
                            "S1_J20",
                            "J20_M14x20",
                            "M14x20_J14",
                            "J14_M14x15",
                            "M14x15_J15",
                            "J15_M15x16",
                            "M15x16_J16",
                            "J16_M16x17",
                            "M16x17_J17",
                            "J17_M17x18",
                            "M17x18_J18",
                            "J18_E2",
                        ],
                    }
                ],
                meta,
            )
            label = "native-lateral-regression"
            traci.start(
                [
                    sumolib.checkBinary("sumo"),
                    "-n",
                    str(folder / "network.net.xml"),
                    "-r",
                    str(folder / "demand.rou.xml"),
                    "--step-length",
                    "0.5",
                    "--lanechange.duration",
                    "3",
                    "--no-step-log",
                    "true",
                    "--duration-log.disable",
                    "true",
                ],
                label=label,
            )
            connection = traci.getConnection(label)
            try:
                connection.simulationStep()
                vehicle = connection.vehicle
                observations = Observations(connection)
                observations.update()
                self.assertGreater(observations.current["kinematic-car"]["arrival_position"], 0)
                events = []
                physical = CityPhysical(meta, events.append)
                physical.protect(connection.simulation.getTime(), observations, {})
                vehicle.setSpeed("kinematic-car", 0)
                x_start = vehicle.getPosition("kinematic-car")[0]
                for _ in range(6):
                    connection.simulationStep()
                    observations.update()
                    physical.protect(connection.simulation.getTime(), observations, {})
                    self.assertEqual(vehicle.getLaneChangeMode("kinematic-car"), 512)
                    self.assertAlmostEqual(vehicle.getPosition("kinematic-car")[0], x_start)
                vehicle.setSpeed("kinematic-car", 5)
                for _ in range(40):
                    connection.simulationStep()
                    observations.update()
                    physical.protect(connection.simulation.getTime(), observations, {})
                    if vehicle.getLanePosition("kinematic-car") >= 35:
                        break
                self.assertGreaterEqual(vehicle.getLanePosition("kinematic-car"), 35)
                self.assertEqual(vehicle.getLaneChangeMode("kinematic-car"), 1621)
                self.assertGreater(physical.metrics["entry_lane_change_restricted_steps"], 6)
                started = connection.simulation.getTime()
                vehicle.setSpeed("kinematic-car", 1.8)
                vehicle.changeLane("kinematic-car", 1, 30)
                positions = []
                for _ in range(20):
                    connection.simulationStep()
                    positions.append(vehicle.getPosition("kinematic-car")[0])
                    if (
                        vehicle.getLaneIndex("kinematic-car") == 1
                        and abs(vehicle.getLateralLanePosition("kinematic-car")) < 0.01
                    ):
                        break
                self.assertEqual(vehicle.getLaneIndex("kinematic-car"), 1)
                self.assertLess(positions[-1], x_start - 3)
                self.assertGreaterEqual(connection.simulation.getTime() - started, 3)
                self.assertTrue(
                    all(abs(a - b) <= 0.54 for a, b in zip([x_start] + positions, positions))
                )
            finally:
                connection.close()


if __name__ == "__main__":
    unittest.main()
