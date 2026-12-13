"""Order and remove controller-owned SUMO stops without disturbing another gate."""


def insert_stop(connection, vehicle_id, edge, position, lane_index, duration):
    """Keep reached upstream stops before a new gate, and future-road stops after it."""
    index = 0
    for stop in connection.vehicle.getStops(vehicle_id):
        if stop.lane.rsplit("_", 1)[0] != edge or stop.endPos > position + 0.01:
            break
        index += 1
    connection.vehicle.insertStop(
        vehicle_id, index, edge, pos=position, laneIndex=lane_index, duration=duration
    )


def remove_stop(connection, vehicle_id, edge, position, lane_index):
    lane = f"{edge}_{lane_index}"
    for index, stop in enumerate(connection.vehicle.getStops(vehicle_id)):
        if stop.lane == lane and abs(stop.endPos - position) < 0.01:
            connection.vehicle.replaceStop(vehicle_id, index, "")
            return True
    return False
