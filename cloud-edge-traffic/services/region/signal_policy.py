"""Protected fixed and demand-actuated signals; runs unchanged at edge or cloud."""

from services.edge.guidance import service_requests


def signal_decision(report, mode, advice):
    options = report["options"]
    phase = report["phase"]
    scored = [
        {
            **o,
            "score": o["demand"]
            + 0.1 * o["oldest_wait"]
            - sum(
                float(advice.get("outgoing_penalties", {}).get(t["edge"], 0))
                for t in o.get("downstream", [])
            ),
        }
        for o in options
    ]
    competitors = [o for o in scored if o["phase"] != phase and o["demand"] > 0]
    current = scored[phase]
    desired = phase
    if mode != "fixed" and competitors:
        best = max(competitors, key=lambda o: (o["oldest_wait"] >= 60, o["score"], -o["phase"]))
        age = report["simulation_time"] - report["phase_since"]
        if (
            current["demand"] == 0
            or age >= 45
            or best["oldest_wait"] >= 60
            or best["score"] > current["score"] + 2
        ):
            desired = best["phase"]
    return {
        "kind": "signal",
        "source": "fixed-cycle" if mode == "fixed" else "demand-actuated",
        "desired_phase": desired,
        "competing_demand": bool(competitors),
        "vehicle_commands": [],
        "slots": [],
        "changes": [],
        "service_requests": service_requests(report),
        "route_notices": advice.get("route_notices", []),
        "metrics": {"phase_scores": scored},
    }
