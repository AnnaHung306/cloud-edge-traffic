"""A single TraCI subscription update supplies each physical simulation step."""

from collections import defaultdict

import traci.constants as tc

VARIABLES = {
    "speed": tc.VAR_SPEED,
    "edge": tc.VAR_ROAD_ID,
    "lane": tc.VAR_LANE_ID,
    "lane_index": tc.VAR_LANE_INDEX,
    "position_on_lane": tc.VAR_LANEPOSITION,
    "route_index": tc.VAR_ROUTE_INDEX,
    "arrival_position": tc.VAR_ARRIVALPOS,
    "position": tc.VAR_POSITION,
    "angle": tc.VAR_ANGLE,
    "waiting": tc.VAR_WAITING_TIME,
    "acceleration": tc.VAR_ACCELERATION,
    "route": tc.VAR_EDGES,
    "accel": tc.VAR_ACCEL,
    "decel": tc.VAR_DECEL,
    "lateral_position": tc.VAR_LANEPOSITION_LAT,
    "lateral_speed": tc.VAR_SPEED_LAT,
    "length": tc.VAR_LENGTH,
    "width": tc.VAR_WIDTH,
    "fuel_mg_s": tc.VAR_FUELCONSUMPTION,
    "co2_mg_s": tc.VAR_CO2EMISSION,
}


class Observations:
    def __init__(self, connection):
        self.c = connection
        self.subscribed = set()
        self.current = {}
        self.lanes = {}

    def update(self):
        ids = set(self.c.vehicle.getIDList())
        for vid in sorted(ids - self.subscribed):
            self.c.vehicle.subscribe(vid, list(VARIABLES.values()))
        self.subscribed = ids
        results = self.c.vehicle.getAllSubscriptionResults()
        self.current = {
            vid: {key: results[vid][code] for key, code in VARIABLES.items()} for vid in sorted(ids)
        }
        lanes = defaultdict(list)
        for vid, car in self.current.items():
            lanes[car["lane"]].append(vid)
        self.lanes = dict(lanes)
