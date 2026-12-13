"""Queue pressure coordination. Simulation clock is explicit; no wall-time mixing."""

from threading import RLock


class Coordinator:
    def __init__(self):
        self.lock = RLock()
        self.states = {}
        self.version = 0
        self.run_id = None

    def report(self, report):
        required = ("intersection_id", "simulation_time", "options")
        if any(k not in report for k in required) or not isinstance(report["options"], list):
            raise ValueError("intersection_id, simulation_time and options required")
        with self.lock:
            if report.get("run_id") != self.run_id:
                self.states.clear()
                self.run_id = report.get("run_id")
            self.states[report["intersection_id"]] = report
            self.version += 1
            options = []
            now = float(report["simulation_time"])
            for option in report["options"]:
                # Downstream queue feedback is obtained from OTHER junction reports.
                downstream = 0.0
                for target in option.get("downstream", []):
                    peer = self.states.get(target["junction"])
                    if peer and 0 <= now - float(peer["simulation_time"]) <= 10:
                        downstream += float(peer.get("incoming_queues", {}).get(target["edge"], 0))
                score = (
                    float(option["demand"])
                    + 0.15 * float(option.get("oldest_wait", 0))
                    - 0.8 * downstream
                )
                options.append({**option, "score": round(score, 3), "downstream_queue": downstream})
            selected = max(options, key=lambda x: (x["score"], -x["phase"])) if options else None
            return {
                "version": self.version,
                "source": "city-cloud-pressure",
                "intersection_id": report["intersection_id"],
                "simulation_time": now,
                "valid_until": now + 8,
                "phase": selected["phase"] if selected else 0,
                "options": options,
                "peer_count": len(self.states),
                "regional_incidents": [
                    i
                    for state in self.states.values()
                    for i in state.get("incidents", [])
                    if i["status"] != "cleared" and 0 <= now - float(state["simulation_time"]) <= 10
                ],
            }

    def snapshot(self):
        with self.lock:
            return {"version": self.version, "junctions": dict(self.states)}

    def reservation_report(self, report):
        with self.lock:
            if report["run_id"] != self.run_id:
                self.states.clear()
                self.run_id = report["run_id"]
            now = float(report["simulation_time"])
            self.states[report["intersection_id"]] = report
            self.version += 1
            penalties = {}
            for route in report.get("downstream_routes", []):
                peer = self.states.get(route["junction"])
                if peer and 0 <= now - float(peer["simulation_time"]) <= 10:
                    penalties[route["outgoing"]] = 0.5 * float(
                        peer.get("incoming_queues", {}).get(route["edge"], 0)
                    )
            notices = [
                {
                    "incident_id": i["incident_id"],
                    "avoid_edge": i["edge"],
                    "penalty_seconds": 300,
                    "valid_until": now + 5,
                    "receiver": report["intersection_id"],
                    "source": "city-cloud-incident",
                }
                for state in self.states.values()
                if 0 <= now - float(state["simulation_time"]) <= 10
                for i in state.get("incidents", [])
                if i["status"] != "cleared"
            ]
            return {
                "source": "city-cloud-reservation",
                "version": self.version,
                "intersection_id": report["intersection_id"],
                "valid_until": now + 5,
                "peer_count": len(self.states),
                "outgoing_penalties": penalties,
                "route_notices": notices,
            }
