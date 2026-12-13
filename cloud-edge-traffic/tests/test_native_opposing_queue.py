"""Real continuous lane changes beside a stopped reverse-direction queue."""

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


class NativeOpposingQueueTests(unittest.TestCase):
    def test_junction_right_turn_aligns_away_from_opposing_queue(self):
        self.run_case(False)

    def test_disappearing_lane_merges_away_from_opposing_queue(self):
        self.run_case(True)

    def test_equal_width_connector_has_native_legal_lanes_for_peer(self):
        self.run_case(False, straight=True)

    def run_case(self, taper, straight=False):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory)
            meta = build_network(p)
            meta["safety_profile"] = "merge_safe"
            east, west = "M07x08_J08", "J08_M07x08"
            own_route = (
                [west, "M07x08_J07", "J07_W1"] if taper else [east, "J08_M08x14", "M08x14_J14"]
            )
            peer_route = (
                [east, "J08_M08x09", "M08x09_J09"] if taper else [west, "M07x08_J07", "J07_W1"]
            )
            if straight:
                east, west = "M11x17_J11", "J11_M11x17"
                own_route = [east, "J11_M11x12", "M11x12_J12"]
                peer_route = [west, "M11x17_J17", "J17_M17x23", "M17x23_J23"]
            write_demand(
                p,
                [
                    {
                        "vehicle_id": vid,
                        "origin": "J08",
                        "destination": "J14",
                        "requested_departure": 0,
                        "route": route,
                    }
                    for vid, route in (("own", own_route), ("peer", peer_route))
                ],
                meta,
            )
            tree = ET.parse(p / "demand.rou.xml")
            for v in tree.findall("vehicle"):
                own = v.get("id") == "own"
                lane = (2 if taper else 1) if own else 1
                pos = (132.4 if taper else 82.4) if own else (50 if taper else 100)
                if straight:
                    lane = 2 if own else 0
                    length = next(e["length"] for e in meta["edges"] if e["id"] == east)
                    pos = length - 135 if own else 135
                v.set("departLane", str(lane))
                v.set("departPos", str(pos))
                v.set("departSpeed", "0")
                if not own:
                    ET.SubElement(
                        v,
                        "stop",
                        lane=f"{peer_route[0]}_{lane}",
                        endPos=str(pos),
                        duration="100000",
                    )
            tree.write(p / "demand.rou.xml")
            label = "opposing-queue-" + str(taper)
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
                label=label,
            )
            c = traci.getConnection(label)
            try:
                obs, events = Observations(c), []
                physical = CityPhysical(meta, events.append)
                cls = TaperMerge if taper else ApproachAlignment
                controller = cls(c, meta, events.append, physical.can_change_lane)
                broad_blocked, requested, complete = False, None, None
                for _ in range(100):
                    c.simulationStep()
                    now = c.simulation.getTime()
                    obs.update()
                    physical.annotate_admission(obs.current)
                    physical.update(now, obs)
                    if "own" in obs.current:
                        broad_blocked |= not obs.current["own"]["lane_change_admitted"]
                    physical.merge_caps = controller.update(now, obs, set() if taper else [])
                    physical.protect(now, obs, {})
                    for e in events:
                        if e.get("vehicle_id") == "own" and e["event"].endswith("lane_requested"):
                            requested = e
                        if e.get("vehicle_id") == "own" and e["event"].endswith("lane_completed"):
                            complete = e
                    if complete:
                        break
                self.assertTrue(broad_blocked)
                self.assertIsNotNone(requested, (obs.current, events))
                self.assertIsNotNone(complete, (obs.current, events))
                self.assertGreaterEqual(complete["time"] - complete["started"], 3)
                self.assertGreaterEqual(requested["distance"] + 1e-6, 25 if taper else 65)
                self.assertEqual(c.simulation.getCollidingVehiclesNumber(), 0)
                self.assertEqual(physical.metrics["all_road_body_overlaps"], 0)
                self.assertEqual(physical.metrics["braking_limit_violations"], 0)
                self.assertAlmostEqual(
                    c.vehicle.getLanePosition("peer"),
                    135 if straight else 50 if taper else 100,
                    places=2,
                )
            finally:
                c.close()
