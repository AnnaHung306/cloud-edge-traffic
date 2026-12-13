"""Global predictive route assignment, immutable first ETA and measured-road replanning."""

import math
from collections import Counter
from threading import RLock

from shared.city_routing import shortest


class CityPlanner:
    def __init__(self):
        self.lock = RLock()
        self.run_id = None
        self.version = 0
        self.last = {}

    def initialise(self, body):
        with self.lock:
            self.run_id = body["run_id"]
            self.model = body["edge_model"]
            self.regions = body["regions"]
            self.mode = body.get("coordination", "global")
            self.trips, self.assigned = {}, {}
            self.version = 1
            forecast = Counter()
            for trip in sorted(
                body["trips"], key=lambda t: (t["requested_departure"], t["vehicle_id"])
            ):
                choices = []
                for candidate in trip["candidates"]:
                    elapsed = 0
                    for edge in candidate["edges"]:
                        row = self.model[edge]
                        load = forecast[edge, int((trip["requested_departure"] + elapsed) // 30)]
                        elapsed += row["length"] / row["speed"] + (
                            16 if row["target"] in self.regions else 0
                        )
                        if self.mode == "global":
                            elapsed += load * 5 / row["lanes"]
                    choices.append((elapsed, candidate))
                duration, route = min(choices, key=lambda c: (c[0], c[1]["edges"]))
                elapsed = 0
                for edge in route["edges"]:
                    row = self.model[edge]
                    forecast[edge, int((trip["requested_departure"] + elapsed) // 30)] += 1
                    elapsed += row["length"] / row["speed"] + (
                        16 if row["target"] in self.regions else 0
                    )
                target = round(trip["requested_departure"] + duration, 3)
                plan = {
                    **{k: v for k, v in trip.items() if k != "candidates"},
                    "route": route["edges"],
                    "route_nodes": route["nodes"],
                    "first_eta": target,
                    "eta_lower": max(trip["requested_departure"], target - 30),
                    "eta_upper": target + 30,
                    "latest_eta": target,
                    "plan_version": 1,
                    "revisions": 0,
                    "last_replan": -100,
                    "forecast_capacity_assignment": self.mode == "global",
                }
                self.trips[trip["vehicle_id"]] = plan
                self.assigned[trip["vehicle_id"]] = route["edges"]
            self.last = {
                "run_id": self.run_id,
                "version": self.version,
                "assignments": list(self.trips.values()),
            }
            return self.last

    def update(self, body):
        with self.lock:
            if body["run_id"] != self.run_id:
                raise ValueError("city run is not initialised")
            now = float(body["simulation_time"])
            self.version += 1
            roads, junctions = body["roads"], body["junctions"]
            incidents = [i for i in body.get("incidents", []) if i["status"] != "cleared"]
            blocked = {i["edge"] for i in incidents}
            demand = Counter()
            updates = []
            boundaries = Counter()
            graph = {e: row["next"] for e, row in self.model.items()}

            def travel(edge):
                row, observed = self.model[edge], roads.get(edge, {})
                speed = max(2.0, min(row["speed"], float(observed.get("mean_speed", row["speed"]))))
                queue = float(observed.get("queue", 0))
                # Predicted assigned inflow affects later vehicles in this same update.
                return (
                    row["length"] / speed
                    + queue * 5 / row["lanes"]
                    + demand[edge] * 3 / row["lanes"]
                    + (180 if edge in blocked else 0)
                    + (14 if row["target"] in self.regions else 0)
                )

            for car in sorted(body.get("vehicles", []), key=lambda v: v["vehicle_id"]):
                vid = car["vehicle_id"]
                if vid not in self.trips:
                    continue
                plan = self.trips[vid]
                route = car["remaining_route"]
                if not route or route[0] not in self.model:
                    continue
                chosen = route
                reason = "observed_progress"
                if (
                    self.mode == "global"
                    and plan.get("route_scope") != "community"
                    and car["can_reroute"]
                    and now - plan["last_replan"] >= 30
                ):
                    # Search only when this result can actually be used. ETA updates,
                    # demand accumulation and all eligibility rules remain unchanged.
                    current_cost = sum(travel(e) for e in route)
                    forbidden = {
                        (src, dst)
                        for src in graph
                        for dst in graph[src]
                        if plan.get("route_scope") == "arterial"
                        and not self.model[dst].get("arterial", False)
                    }
                    proposed = shortest(graph, route[0], route[-1], travel, forbidden)
                    if len(route) > 1 and self.model[route[0]]["target"] in self.regions:
                        # Preserve the next turn on a junction approach.
                        tail = shortest(graph, route[1], route[-1], travel, forbidden)
                        proposed = (
                            ([route[0], *tail[0]], tail[1] + travel(route[1])) if tail else None
                        )
                    if proposed:
                        candidate, cost = proposed
                        if candidate != route and (
                            current_cost - (cost + travel(route[0])) > 20
                            or any(e in blocked for e in route[1:])
                        ):
                            chosen, reason = (
                                candidate,
                                "incident"
                                if any(e in blocked for e in route[1:])
                                else "predicted_congestion",
                            )
                            plan["last_replan"] = now
                            plan["revisions"] += 1
                prediction = round(now + sum(travel(e) for e in chosen), 3)
                plan.update(latest_eta=prediction, plan_version=self.version)
                for edge in chosen[1:]:
                    demand[edge] += 1
                    row = self.model[edge]
                    if row.get("to_region") and row["region"] != row["to_region"]:
                        boundaries[row["region"], row["to_region"]] += 1
                updates.append(
                    {
                        "vehicle_id": vid,
                        "route": chosen,
                        "changed": chosen != route,
                        "reason": reason,
                        "incident_ids": [
                            i["incident_id"]
                            for i in incidents
                            if i["edge"] in route[1:] and i["edge"] not in chosen[1:]
                        ],
                        "first_eta": plan["first_eta"],
                        "eta_lower": plan["eta_lower"],
                        "eta_upper": plan["eta_upper"],
                        "latest_eta": prediction,
                        "plan_version": self.version,
                    }
                )
            penalties = {}
            limits = {}
            for state in junctions.values():
                for edge, queue in state.get("incoming_queues", {}).items():
                    penalties[edge] = float(queue) * 0.5
                    limits[edge] = max(
                        1, math.ceil(self.model[edge]["lanes"] * 3 / (1 + float(queue) / 8))
                    )
            notices = [
                {
                    "incident_id": i["incident_id"],
                    "avoid_edge": i["edge"],
                    "penalty_seconds": 300,
                    "valid_until": now + 15,
                    "source": "city-cloud-incident",
                    "lane": i["lane"],
                    "road_lanes": i["road_lanes"],
                }
                for i in incidents
            ]
            self.last = {
                "run_id": self.run_id,
                "version": self.version,
                "simulation_time": now,
                "valid_until": now + 15,
                "source": "city-global",
                "vehicle_updates": updates,
                "edge_penalties": penalties,
                "receiving_limits": limits,
                "regional_states": junctions,
                "route_notices": notices,
                "predicted_corridor_demand": dict(demand),
                "cross_region_quotas": [
                    {"from": a, "to": b, "assigned_vehicles": n} for (a, b), n in boundaries.items()
                ],
            }
            return self.last

    def snapshot(self):
        with self.lock:
            return self.last

    def install_initial(self, body, result):
        """Install a completed worker result without recomputing its assignment."""
        with self.lock:
            if result["run_id"] != body["run_id"] or {
                p["vehicle_id"] for p in result["assignments"]
            } != {p["vehicle_id"] for p in body["trips"]}:
                raise ValueError("worker result does not match city demand")
            self.run_id, self.model, self.regions = (
                body["run_id"],
                body["edge_model"],
                body["regions"],
            )
            self.mode, self.version = body.get("coordination", "global"), result["version"]
            self.trips = {p["vehicle_id"]: p for p in result["assignments"]}
            self.assigned = {p["vehicle_id"]: p["route"] for p in result["assignments"]}
            self.last = result
            return result
