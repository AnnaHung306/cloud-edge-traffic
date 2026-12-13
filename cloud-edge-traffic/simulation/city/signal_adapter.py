"""Real SUMO signal baseline on the exact reservation-network lane geometry."""

import xml.etree.ElementTree as ET
from collections import Counter

from shared.signal_phases import movement_phase
from simulation.city.lane_recovery import LaneRecovery
from simulation.rescue_access import fully_blocked_edges
from simulation.scenario import write_xml
from simulation.signals import SignalController


def enable_signals(folder, meta):
    path = folder / "network.net.xml"
    root = ET.parse(path).getroot()
    edges = {e["id"]: e for e in meta["edges"]}
    for j in meta["junctions"]:
        root.find(f"junction[@id='{j}']").set("type", "traffic_light")
        links = [
            c
            for c in root.findall("connection")
            if c.get("from") in edges and edges[c.get("from")]["target"] == j
        ]
        logic = ET.Element("tlLogic", id=j, type="static", programID="research", offset="0")
        rules = {(m["incoming"], m["outgoing"]): m for m in meta["movements"] if m["junction"] == j}
        groups = [
            movement_phase(
                meta, j, link.get("from"), rules[link.get("from"), link.get("to")]["turn"]
            )
            for link in links
        ]
        for phase in range(4):
            state = "".join("G" if group == phase else "r" for group in groups)
            ET.SubElement(logic, "phase", duration="30", state=state)
            ET.SubElement(logic, "phase", duration="3", state=state.replace("G", "y"))
            ET.SubElement(logic, "phase", duration="1", state="r" * len(links))
        root.insert(1, logic)
        for index, link in enumerate(links):
            link.set("tl", j)
            link.set("linkIndex", str(index))
    write_xml(path, root)
    meta["signal_free"] = False
    meta["schema"] = "city24-signals-v1"


class NativeSignalAdapter(SignalController):
    def __init__(self, c, junction, metadata, topology, observations, emit, mode):
        super().__init__(c, junction, metadata)
        self.obs, self.emit, self.mode, self.topology = observations, emit, mode, topology
        self.leases, self.gates, self.speed_cache, self.last = {}, {}, {}, {}
        self.metrics = Counter()
        self.rows = topology["movements"]
        self.signal_indices = {(links[0][0], links[0][1]): i for i, links in enumerate(self.links)}
        self.recovery = (
            LaneRecovery(metadata["edge_model"], self.rows, metadata.get("arterial_vehicles", ()))
            if metadata.get("lane_recovery") == "legal_detour"
            else None
        )
        self.recovery_lengths = {
            lane["id"]: c.lane.getLength(lane["id"])
            for lane in metadata["lane_shapes"]
            if not lane["edge"].startswith(":")
        }
        self.recovery_incoming = {row["incoming"] for row in self.rows.values()}

    def remove_gate(self, vid):
        if vid in self.gates:
            raise RuntimeError("Native signal vehicle unexpectedly acquired a reservation gate")
        return False

    def report(self, now, run_id, incidents):
        if self.recovery:
            changes = self.recovery.apply(
                now,
                self.obs,
                self.connection,
                self.recovery_incoming,
                self.recovery_lengths,
                {i["vehicle_id"] for i in incidents if i["status"] != "cleared"},
                fully_blocked_edges(incidents),
            )
            for proposal in changes:
                self.metrics["lane_route_recoveries"] += 1
                self.emit(
                    {
                        "event": "lane_route_replanned",
                        "time": now,
                        "intersection_id": self.junction,
                        **proposal,
                    }
                )
        report = self.telemetry(now, self.obs)
        report.update(
            run_id=run_id,
            control="signal",
            progress=[],
            incidents=[i for i in incidents if i["intersection_id"] == self.junction],
            downstream_routes=[],
        )
        for car in report["approaching"]:
            car["movement_id"] = next(
                (
                    key
                    for key, row in self.rows.items()
                    if row["incoming_lane"] == car["lane"] and row["outgoing"] == car["outgoing"]
                ),
                None,
            )
        return report

    def apply_decision(self, now, decision):
        internal = sum(
            car["edge"].startswith(":" + self.junction + "_") for car in self.obs.current.values()
        )
        self.suppress_max_cycle = self.mode != "fixed" and not decision.get("competing_demand")
        self.minimum_green = 10 if self.mode == "fixed" else 5
        self.update(
            now, decision.get("desired_phase", self.phase), self.mode, internal_vehicles=internal
        )
        self.last = decision

    def check_entry(self, now, vid, movement):
        row = self.rows[movement]
        index = self.signal_indices[row["incoming_lane"], row["outgoing_lane"]]
        state = self.applied_state[index]
        if state not in "Ggy":
            self.metrics["unauthorized_entries"] += 1
            raise RuntimeError(f"Native signal red entry {self.junction} {vid} {state}")
        self.metrics["verified_entries"] += 1
        self.emit(
            {
                "event": "signal_entry",
                "time": now,
                "intersection_id": self.junction,
                "vehicle_id": vid,
                "movement_id": movement,
                "light": state,
            }
        )
