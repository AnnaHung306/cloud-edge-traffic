"""Regional receiving-capacity and arrival-window coordination over real HTTP."""

import argparse
import time
from collections import Counter
from threading import RLock

from services.common_http import JsonHandler, ServiceHTTPServer
from services.edge.reservations import ReservationController
from services.metrics import HttpMetrics
from services.region.signal_policy import signal_decision


class Region:
    def __init__(self, name):
        self.name, self.lock = name, RLock()
        self.run_id = None
        self.controllers, self.topologies, self.last = {}, {}, {}
        self.metrics = HttpMetrics()
        self.consumed = Counter()
        self.epoch = -1

    def configure(self, body):
        with self.lock:
            self.run_id = body["run_id"]
            self.topologies = body["topologies"]
            self.regions = body["regions"]
            self.control_method = body.get("control_method", "reservation")
            self.receiving_policy = body.get("receiving_policy", "quota")
            if self.receiving_policy not in ("quota", "physical"):
                raise ValueError("unknown receiving policy")
            self.controllers = {j: ReservationController(j) for j in self.topologies}
            self.last, self.consumed = {}, Counter()
            return {"region": self.name, "junctions": sorted(self.controllers)}

    def decide(self, body):
        with self.lock:
            started, cpu = time.perf_counter(), time.process_time()
            if body["run_id"] != self.run_id:
                raise ValueError("region run is not configured")
            now = body["simulation_time"]
            mode = body["coordination"]
            states = (
                dict(body["peer_states"])
                if mode == "global" and body.get("cloud_connected")
                else {
                    j: s for j, s in body["peer_states"].items() if self.regions.get(j) == self.name
                }
            )
            states.update({r["intersection_id"]: r for r in body["reports"]})
            if int(now // 2) != self.epoch:
                self.epoch, self.consumed = int(now // 2), Counter()
            decisions, handoffs = {}, []
            for raw in body["reports"]:
                j = raw["intersection_id"]
                report = {**raw, "reservation_topology": self.topologies[j]}
                penalties = {}
                admission_holds = 0
                incident_holds = Counter()
                incident_map = {
                    i["incident_id"]: {
                        "incident_id": i["incident_id"],
                        "avoid_edge": i["edge"],
                        **i,
                    }
                    for state in states.values()
                    for i in state.get("incidents", [])
                    if i["status"] != "cleared"
                }
                for notice in body.get("route_notices", []):
                    if notice["valid_until"] >= now:
                        incident_map.setdefault(notice["incident_id"], notice)
                for route in raw.get("downstream_routes", []):
                    peer = states.get(route["junction"], {})
                    queue = peer.get("incoming_queues", {}).get(route["edge"], 0)
                    if mode != "local":
                        penalties[route["outgoing"]] = queue * 0.5
                        limit = (
                            body.get("receiving_limits", {}).get(route["edge"], 3)
                            if mode == "global"
                            else max(1, 3 - int(queue / 8))
                        )
                        affected = [
                            i
                            for i in incident_map.values()
                            if i["avoid_edge"] in (route["edge"], route["outgoing"])
                        ]
                        lanes = max((i.get("road_lanes", 1) for i in affected), default=1)
                        blocked = len({i.get("lane", i["incident_id"]) for i in affected})
                        available = max(0, lanes - blocked)
                        if affected:
                            limit = max(1, int(limit * available / lanes)) if available else 0
                        for car in report["approaching"]:
                            if (
                                car["outgoing"] == route["outgoing"]
                                and self.receiving_policy == "quota"
                                and (queue >= 12 or self.consumed[route["edge"]] >= limit)
                                and not (car.get("is_tow") and affected)
                            ):
                                car["receiving_space"] = False
                                admission_holds += 1
                                incident_holds.update(i["incident_id"] for i in affected)
                        arrivals = [
                            now
                            + car["distance"] / max(1.0, car["speed"])
                            + self.topologies[j]["movements"][car["movement_id"]]["path_length"] / 5
                            + route.get("travel_seconds", 0)
                            for car in report["approaching"]
                            if car["outgoing"] == route["outgoing"] and car["movement_id"]
                        ]
                        handoffs.append(
                            {
                                "from": j,
                                "to": route["junction"],
                                "receiving_edge": route["edge"],
                                "queue": queue,
                                "quota_per_2s": limit if self.receiving_policy == "quota" else None,
                                "receiving_policy": self.receiving_policy,
                                "consumed": self.consumed[route["edge"]],
                                "incident_ids": [i["incident_id"] for i in affected],
                                "available_lanes": available if affected else None,
                                "estimated_arrival_range": [
                                    round(min(arrivals), 1),
                                    round(max(arrivals), 1),
                                ]
                                if arrivals
                                else None,
                            }
                        )
                source = (
                    "city-region-local"
                    if mode == "local"
                    else "region-coordination"
                    if mode == "regional"
                    else "city-global-region"
                    if body.get("cloud_connected")
                    else "region-cloud-degraded"
                )
                advice = {
                    "source": source,
                    "outgoing_penalties": penalties,
                    "peer_count": len(states),
                    "route_notices": [{**n, "receiver": j} for n in body.get("route_notices", [])],
                }
                decision = (
                    self.controllers[j].step(report, advice)
                    if self.control_method == "reservation"
                    else signal_decision(report, self.control_method, advice)
                )
                for change in decision["changes"]:
                    if change["event"] == "reservation_committed":
                        outgoing = self.topologies[j]["movements"][change["movement_id"]][
                            "outgoing"
                        ]
                        for route in raw.get("downstream_routes", []):
                            if outgoing == route["outgoing"]:
                                self.consumed[route["edge"]] += 1
                decision.update(
                    region=self.name,
                    regional_holds=admission_holds,
                    incident_holds=dict(incident_holds),
                    global_version=body.get("global_version", 0),
                )
                decisions[j] = decision
            self.last = {
                "region": self.name,
                "run_id": self.run_id,
                "simulation_time": now,
                "coordination": mode,
                "global_version": body.get("global_version", 0),
                "junction_count": len(self.controllers),
                "handoffs": handoffs,
                "decisions": decisions,
                "compute_wall_seconds": time.perf_counter() - started,
                "compute_cpu_seconds": time.process_time() - cpu,
            }
            return self.last


def handler(state):
    class Handler(JsonHandler):
        def do_GET(self):
            if self.path == "/health":
                self.send_json(200, {"status": "healthy", "region": state.name})
            elif self.path == "/state":
                self.send_json(200, state.last)
            elif self.path == "/performance":
                self.send_json(200, state.metrics.snapshot())
            else:
                self.send_json(404, {"error": "not_found"})

        def do_POST(self):
            try:
                if self.path == "/configure":
                    self.send_json(200, state.configure(self.read_json()))
                elif self.path == "/batch":
                    self.send_json(200, state.decide(self.read_json()))
                else:
                    self.send_json(404, {"error": "not_found"})
            except (KeyError, TypeError, ValueError) as exc:
                self.send_json(400, {"error": str(exc)})

    return Handler


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--region", required=True)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    state = Region(args.region)
    server = ServiceHTTPServer(("127.0.0.1", args.port), handler(state))
    server.metrics = state.metrics
    server.serve_forever()


if __name__ == "__main__":
    main()
