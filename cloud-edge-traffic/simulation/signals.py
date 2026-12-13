"""Lane-aware protected phases and physical yellow/all-red transitions."""

from services.edge.phases import advance_signal
from shared.signal_phases import movement_phase
from simulation.scenario import POINTS


class SignalController:
    def __init__(self, connection, junction, metadata=None):
        self.connection, self.junction = connection, junction
        self.links = connection.trafficlight.getControlledLinks(junction)
        self.metadata = metadata
        self.lane_info = (
            {
                lane: {
                    "length": connection.lane.getLength(lane),
                    "max_speed": connection.lane.getMaxSpeed(lane),
                }
                for lane in dict.fromkeys(links[0][0] for links in self.links)
            }
            if metadata
            else {}
        )
        self.phase = self.next_phase = 0
        self.stage = "green"
        self.since = self.switches = 0
        self.states = []
        self.phase_names = []
        self.movements = {}
        self.applied_state = None
        if metadata:
            rules = [m for m in metadata["movements"] if m["junction"] == junction]
            count = metadata["profiles"][junction]
            if count == 3:
                self.phase_names = [
                    "東西直行／右轉",
                    "東西保護左轉",
                    "南北直行／右轉",
                    "南北保護左轉",
                ]
            else:
                self.phase_names = [
                    "西側進口全行向",
                    "東側進口全行向",
                    "南側進口全行向",
                    "北側進口全行向",
                ]
            for rule in rules:
                phase = movement_phase(metadata, junction, rule["incoming"], rule["turn"])
                self.movements[(rule["incoming"], rule["outgoing"])] = dict(rule, phase=int(phase))
            for phase in range(4):
                self.states.append(
                    "".join(
                        "G"
                        if self.movements[
                            (links[0][0].rsplit("_", 1)[0], links[0][1].rsplit("_", 1)[0])
                        ]["phase"]
                        == phase
                        else "r"
                        for links in self.links
                    )
                )
        else:
            # Retain the original straight-only controller API for legacy tests.
            self.phase_names = ["東西直行", "南北直行"]
            for axis in (0, 1):
                state = ""
                for links in self.links:
                    source = links[0][0].rsplit("_", 1)[0].split("_")[0]
                    x, y = POINTS[source]
                    jx, jy = POINTS[junction]
                    link_axis = 0 if abs(x - jx) > abs(y - jy) else 1
                    state += "G" if link_axis == axis else "r"
                self.states.append(state)
        self.apply(self.states[0])

    def apply(self, state):
        if state == self.applied_state:
            return
        self.connection.trafficlight.setRedYellowGreenState(self.junction, state)
        self.applied_state = state

    def update(self, now, desired, mode, instruction=None, internal_vehicles=0):
        report = {
            "phase_count": len(self.states),
            "phase": self.phase,
            "stage": self.stage,
            "phase_since": self.since,
            "next_phase": self.next_phase,
            "switches": self.switches,
            "simulation_time": now,
            "internal_vehicles": internal_vehicles,
            "suppress_max_cycle": getattr(self, "suppress_max_cycle", False),
            "minimum_green": getattr(self, "minimum_green", 10),
        }
        plan = advance_signal(report, desired, mode)
        if instruction is not None and plan != instruction:
            raise ValueError("edge signal instruction disagrees with physical state")
        self.phase, self.stage, self.since = plan["phase"], plan["stage"], plan["phase_since"]
        self.next_phase, self.switches = plan["next_phase"], plan["switches"]
        state = self.states[self.phase]
        if self.stage == "yellow":
            state = state.replace("G", "y")
        elif self.stage == "all-red":
            state = "r" * len(self.links)
        self.apply(state)

    def telemetry(self, now, observations):
        rows = observations.current
        options = [
            {"phase": i, "demand": 0, "oldest_wait": 0, "downstream": []}
            for i in range(len(self.states))
        ]
        queues = {}
        lanes = {}
        approaching = []
        for incoming in dict.fromkeys(links[0][0] for links in self.links):
            edge = incoming.rsplit("_", 1)[0]
            ids = observations.lanes.get(incoming, [])
            queued = sum(rows[v]["speed"] < 0.1 for v in ids)
            queues[edge] = queues.get(edge, 0) + queued
            lanes[incoming] = {
                "queued": queued,
                "vehicles": len(ids),
                "length": self.lane_info[incoming]["length"],
            }
            for vid in ids:
                car = rows[vid]
                route = car["route"]
                ri = car["route_index"]
                if ri + 1 >= len(route):
                    continue
                outgoing = route[ri + 1]
                rule = self.movements.get((edge, outgoing))
                if not rule:
                    continue
                option = options[rule["phase"]]
                speed = car["speed"]
                option["demand"] += 1 if speed < 0.1 else 0.25
                option["oldest_wait"] = max(option["oldest_wait"], car["waiting"])
                road = next(e for e in self.metadata["edges"] if e["id"] == outgoing)
                dest = road.get("next_junction")
                if dest in self.metadata["junctions"]:
                    # The road may taper between junctions; report the receiving approach edge.
                    receiving = next(
                        e["id"]
                        for e in self.metadata["edges"]
                        if e["target"] == dest and e["source"] == road["target"]
                    )
                    target = {"junction": dest, "edge": receiving}
                    if target not in option["downstream"]:
                        option["downstream"].append(target)
                distance = self.lane_info[incoming]["length"] - car["position_on_lane"]
                if vid.startswith("v") and distance <= 160:
                    approaching.append(
                        {
                            "vehicle_id": vid,
                            "incoming": edge,
                            "outgoing": outgoing,
                            "lane": incoming,
                            "lane_index": car["lane_index"],
                            "allowed_lanes": rule["lanes"],
                            "movement_phase": rule["phase"],
                            "turn": rule["turn"],
                            "distance": round(distance, 2),
                            "speed": round(speed, 3),
                            "decel": car["decel"],
                            "accel": car["accel"],
                            "max_speed": min(13.89, self.lane_info[incoming]["max_speed"]),
                        }
                    )
        return {
            "intersection_id": self.junction,
            "simulation_time": now,
            "incoming_queues": queues,
            "lane_queues": lanes,
            "options": options,
            "phase": self.phase,
            "phase_count": len(self.states),
            "phase_since": self.since,
            "next_phase": self.next_phase,
            "switches": self.switches,
            "stage": self.stage,
            "phase_name": self.phase_names[self.phase],
            "profile": self.metadata["profiles"][self.junction] if self.metadata else 1,
            "approaching": approaching,
            "internal_vehicles": sum(
                car["edge"].startswith(":" + self.junction + "_") for car in rows.values()
            ),
        }
