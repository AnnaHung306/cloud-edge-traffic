"""Shared protected movement grouping for native network and runtime signals."""


def movement_phase(metadata, junction, incoming, turn):
    source = metadata["points"][incoming.split("_")[0]]
    x, y = metadata["points"][junction]
    dx, dy = source[0] - x, source[1] - y
    if metadata["profiles"][junction] == 3:
        return (0 if abs(dx) > abs(dy) else 2) + int(turn == "l")
    return 0 if dx < 0 else 1 if dx > 0 else 2 if dy < 0 else 3
