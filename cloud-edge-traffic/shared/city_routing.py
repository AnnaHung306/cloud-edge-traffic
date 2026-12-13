"""Deterministic loop-free candidate paths and legal edge-graph shortest paths."""

import heapq
from itertools import pairwise


def shortest(graph, source, destination, costs, forbidden=frozenset()):
    queue, best = [(0.0, source, (source,))], {source: 0.0}
    while queue:
        cost, node, path = heapq.heappop(queue)
        if cost > best[node]:
            continue
        if node == destination:
            return list(path), cost
        for nxt in sorted(graph.get(node, ())):
            if (node, nxt) in forbidden or nxt in path:
                continue
            value = cost + costs(nxt)
            if value < best.get(nxt, float("inf")):
                best[nxt] = value
                heapq.heappush(queue, (value, nxt, (*path, nxt)))
    return None


def candidates(meta, origin, destination, count=4, allowed_edges=None):
    corridors = {(c["source"], c["target"]): c for c in meta["corridors"]}
    graph = {n: [] for n in meta["points"] if not n.startswith("M")}
    for a, b in corridors:
        if allowed_edges is not None and not set(corridors[a, b]["edges"]) <= allowed_edges:
            continue
        if b in meta["junctions"] or b == destination:
            graph[a].append(b)

    def solve(forbidden=frozenset()):
        queue, best = [(0.0, origin, (origin,))], {origin: 0.0}
        while queue:
            cost, node, path = heapq.heappop(queue)
            if cost > best[node]:
                continue
            if node == destination:
                edges = [e for a, b in pairwise(path) for e in corridors[a, b]["edges"]]
                return {"nodes": list(path), "edges": edges, "free_seconds": round(cost, 3)}
            for nxt in sorted(graph[node]):
                if (node, nxt) in forbidden or nxt in path:
                    continue
                value = (
                    cost
                    + corridors[node, nxt]["time"]
                    + (16 if nxt in meta["junctions"] and nxt != destination else 0)
                )
                if value < best.get(nxt, float("inf")):
                    best[nxt] = value
                    heapq.heappush(queue, (value, nxt, (*path, nxt)))
        return None

    first = solve()
    if not first:
        raise ValueError(f"No legal city route: {origin} -> {destination}")
    options = {tuple(first["edges"]): first}
    for a, b in pairwise(first["nodes"]):
        alt = solve({(a, b)})
        if alt:
            options[tuple(alt["edges"])] = alt
    return sorted(options.values(), key=lambda r: (r["free_seconds"], r["edges"]))[:count]
