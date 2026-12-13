"""Resolve a stopped wrong-lane head through a legal detour, retaining its destination."""

from shared.city_routing import shortest


class LaneRecovery:
    def __init__(self, model, rows, arterial_vehicles=()):
        self.model, self.rows = model, rows
        self.arterial_vehicles = set(arterial_vehicles)
        self.graph = {edge: row["next"] for edge, row in model.items()}
        self.since, self.attempted, self.used = {}, {}, set()

    def apply(
        self,
        now,
        observations,
        connection,
        incoming,
        lengths,
        disabled,
        blocked_edges,
        before_change=None,
    ):
        cars = observations.current
        changes = []
        for lane, ids in observations.lanes.items():
            if not ids:
                continue
            vid = max(ids, key=lambda v: cars[v]["position_on_lane"])
            car = cars[vid]
            if car["edge"] not in incoming:
                continue
            proposal = self.propose(
                now,
                {**car, "vehicle_id": vid, "distance": lengths[lane] - car["position_on_lane"]},
                True,
                vid in disabled,
                blocked_edges,
            )
            if proposal:
                if before_change:
                    before_change(vid)
                connection.vehicle.setRoute(vid, proposal["after"])
                car["route"] = tuple(connection.vehicle.getRoute(vid))
                car["route_index"] = connection.vehicle.getRouteIndex(vid)
                changes.append(proposal)
        return changes

    def propose(self, now, car, is_head, disabled, blocked_edges):
        vid, edge = car["vehicle_id"], car["edge"]
        key = vid, edge
        route = list(car["route"][car["route_index"] :])
        current = [row for row in self.rows.values() if row["incoming_lane"] == car["lane"]]
        valid = any(row["outgoing"] == route[1] for row in current) if len(route) >= 2 else True
        if valid or not is_head or disabled or car["speed"] > 0.1 or car["distance"] > 30:
            self.since.pop(key, None)
            return None
        self.since.setdefault(key, now)
        if (
            now - self.since[key] < 10
            or key in self.used
            or now - self.attempted.get(key, -100) < 10
        ):
            return None
        self.attempted[key] = now
        candidates = []
        for row in current:
            first = row["outgoing"]
            if vid in self.arterial_vehicles and not self.model[first].get("arterial", False):
                continue
            if first in blocked_edges:
                continue
            forbidden = {(src, edge) for src in self.graph}
            forbidden.update(
                (src, dst) for src in self.graph for dst in self.graph[src] if dst in blocked_edges
            )
            if vid in self.arterial_vehicles:
                forbidden.update(
                    (src, dst)
                    for src in self.graph
                    for dst in self.graph[src]
                    if not self.model[dst].get("arterial", False)
                )
            result = shortest(
                self.graph,
                first,
                route[-1],
                lambda e: self.model[e]["length"] / self.model[e]["speed"],
                forbidden,
            )
            if result:
                rest, cost = result
                candidates.append(
                    (cost + self.model[first]["length"] / self.model[first]["speed"], [edge, *rest])
                )
        if not candidates:
            return None
        _, proposed = min(candidates)
        assert proposed[-1] == route[-1] and proposed[0] == edge
        self.used.add(key)
        return {
            "vehicle_id": vid,
            "before": route,
            "after": proposed,
            "lane": car["lane"],
            "reason": "stopped_wrong_lane_head_legal_detour",
            "blocked_since": self.since[key],
            "wait_seconds": now - self.since[key],
        }
