from __future__ import annotations

# Each movement is represented by the conflict zones it occupies.  The model is
# intentionally small and inspectable; SUMO can later provide calibrated traversal times.
MOVEMENT_ZONES: dict[str, frozenset[str]] = {
    "N_S": frozenset({"NW", "C", "SE"}),
    "S_N": frozenset({"SE", "C", "NW"}),
    "E_W": frozenset({"NE", "C", "SW"}),
    "W_E": frozenset({"SW", "C", "NE"}),
    "N_E": frozenset({"NW"}),
    "E_S": frozenset({"NE"}),
    "S_W": frozenset({"SE"}),
    "W_N": frozenset({"SW"}),
    "N_W": frozenset({"NW", "C", "SW"}),
    "W_S": frozenset({"SW", "C", "SE"}),
    "S_E": frozenset({"SE", "C", "NE"}),
    "E_N": frozenset({"NE", "C", "NW"}),
}


def zones_for(movement: str) -> frozenset[str]:
    try:
        return MOVEMENT_ZONES[movement]
    except KeyError as exc:
        raise ValueError(f"unsupported movement: {movement}") from exc


def movements_conflict(first: str, second: str) -> bool:
    return bool(zones_for(first) & zones_for(second))
