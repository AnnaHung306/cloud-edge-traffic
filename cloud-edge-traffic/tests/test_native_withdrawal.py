"""Native stationary withdrawal must fence the car and preserve smooth restart."""

import tempfile
import unittest
from pathlib import Path

import sumolib
import traci

from simulation.city.demand import write_demand
from simulation.city.network import build_network
from simulation.city.physical import CityPhysical
from simulation.observations import Observations
from simulation.owned_stop import insert_stop, remove_stop
from simulation.reservation_adapter import ReservationAdapter
from simulation.reservation_geometry import build_topologies


class NativeWithdrawalTests(unittest.TestCase):
    def test_real_car_stays_outside_then_restarts_only_with_new_permission(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            meta = build_network(folder)
            meta["reservation_policy"] = "hybrid"
            edge, outgoing = "M17x18_J18", "J18_E2"
            write_demand(
                folder,
                [
                    {
                        "vehicle_id": "probe",
                        "origin": "J17",
                        "destination": "E2",
                        "requested_departure": 0,
                        "route": [edge, outgoing],
                    }
                ],
                meta,
            )
            topology = build_topologies(folder / "network.net.xml", meta)["J18"]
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
                label="native-stationary-withdrawal",
            )
            c = traci.getConnection("native-stationary-withdrawal")
            try:
                c.simulationStep()
                lane = c.vehicle.getLaneID("probe")
                lane_index = c.vehicle.getLaneIndex("probe")
                position = c.lane.getLength(lane) - 0.101
                insert_stop(c, "probe", edge, position, lane_index, 10000)
                for _ in range(300):
                    c.simulationStep()
                    if c.vehicle.isStopped("probe") and c.vehicle.getSpeed("probe") <= 0.001:
                        break
                self.assertTrue(c.vehicle.isStopped("probe"))
                self.assertTrue(remove_stop(c, "probe", edge, position, lane_index))
                obs = Observations(c)
                obs.update()
                events = []
                adapter = ReservationAdapter(c, "J18", meta, topology, obs, events.append)
                physical = CityPhysical(meta, events.append)
                key = next(
                    k
                    for k, r in adapter.rows.items()
                    if r["incoming_lane"] == lane and r["outgoing"] == outgoing
                )
                car = obs.current["probe"]
                self.assertLessEqual(car["speed"], 0.01, car)
                self.assertLessEqual(
                    adapter.physical_progress(car, adapter.rows[key])["front_progress_m"], -0.1, car
                )
                self.assertTrue(
                    adapter.parallel_ready(car, adapter.rows[key]),
                    adapter.parallel_pose(car, adapter.rows[key]),
                )
                adapter.leases["probe"] = {
                    "ticket_id": "old",
                    "vehicle_id": "probe",
                    "movement_id": key,
                    "physical_state": "released",
                }
                now = c.simulation.getTime()
                hold = {
                    "vehicle_id": "probe",
                    "valid_until": now + 100,
                    "action": "HOLD",
                    "speed_ceiling_mps": 5,
                }
                adapter.apply(
                    now,
                    {
                        "withdrawn_leases": [{"vehicle_id": "probe", "ticket_id": "old"}],
                        "vehicle_commands": [hold],
                    },
                )
                self.assertNotIn("probe", adapter.leases)
                self.assertEqual(adapter.gates["probe"]["kind"], "stationary_hold")
                self.assertEqual(c.vehicle.getStops("probe"), ())
                for _ in range(20):
                    c.simulationStep()
                    obs.update()
                    adapter.report(c.simulation.getTime(), "native-test", [])
                    adapter.apply(c.simulation.getTime(), {"vehicle_commands": [hold]})
                    physical.annotate_admission(obs.current)
                    physical.update(c.simulation.getTime(), obs)
                    physical.protect(c.simulation.getTime(), obs, {"J18": adapter})
                    self.assertAlmostEqual(c.vehicle.getSpeed("probe"), 0)
                    self.assertAlmostEqual(c.vehicle.getLanePosition("probe"), position, places=3)
                    self.assertEqual(c.simulation.getCollidingVehiclesNumber(), 0)
                now = c.simulation.getTime()
                ticket = {
                    "ticket_id": "new",
                    "vehicle_id": "probe",
                    "movement_id": key,
                    "slot_start_ms": round(now * 1000),
                    "crossing_speed_mps": 5,
                }
                adapter.apply(
                    now, {"vehicle_commands": [{**hold, "action": "ENTER", "reservation": ticket}]}
                )
                c.simulationStep()
                obs.update()
                self.assertGreater(c.vehicle.getSpeed("probe"), 0)
                self.assertLessEqual(c.vehicle.getSpeed("probe"), 0.901)
                with self.assertRaisesRegex(RuntimeError, "Unsafe moving or entered"):
                    adapter.apply(
                        c.simulation.getTime(),
                        {"withdrawn_leases": [{"vehicle_id": "probe", "ticket_id": "new"}]},
                    )
                self.assertEqual(adapter.leases["probe"]["ticket_id"], "new")
                self.assertEqual(adapter.metrics["stationary_leases_withdrawn"], 1)
                self.assertEqual(physical.metrics["all_road_body_overlaps"], 0)
                self.assertEqual(physical.metrics["braking_limit_violations"], 0)
            finally:
                c.close()
