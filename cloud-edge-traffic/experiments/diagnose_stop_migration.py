"""Reproduce a native stop moving lanes; preserve the other owned stop."""

import json
import tempfile
from pathlib import Path

import sumolib
import traci

from simulation.city.demand import write_demand
from simulation.city.network import build_network
from simulation.owned_stop import insert_stop, remove_stop


def main():
    with tempfile.TemporaryDirectory() as directory:
        p = Path(directory)
        meta = build_network(p)
        edge = "M17x18_J18"
        write_demand(
            p,
            [
                {
                    "vehicle_id": "probe",
                    "origin": "J17",
                    "destination": "E2",
                    "requested_departure": 0,
                    "route": [edge, "J18_E2"],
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
                "--lanechange.duration",
                "3",
                "--no-step-log",
                "true",
                "--duration-log.disable",
                "true",
            ],
            label="stop-migration",
        )
        c = traci.getConnection("stop-migration")
        try:
            c.simulationStep()
            insert_stop(c, "probe", edge, 140, 0, 10000)
            before = [repr(s) for s in c.vehicle.getStops("probe")]
            c.vehicle.setLaneChangeMode("probe", 512)
            c.vehicle.changeLane("probe", 1, 3)
            for _ in range(8):
                c.simulationStep()
            after = [repr(s) for s in c.vehicle.getStops("probe")]
            result = {
                "before": before,
                "after": after,
                "lane": c.vehicle.getLaneID("probe"),
                "removed": remove_stop(c, "probe", edge, 140, 0),
                "remaining": [repr(s) for s in c.vehicle.getStops("probe")],
            }
            print(json.dumps(result, indent=2))
        finally:
            c.close()


if __name__ == "__main__":
    main()
