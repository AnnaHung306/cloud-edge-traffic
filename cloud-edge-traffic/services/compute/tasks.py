"""Use the exact native city route planner for independent compute tasks."""

from services.cloud.city import CityPlanner


def execute(task, value):
    if task != "initial_route_plan":
        raise ValueError("unsupported task")
    return CityPlanner().initialise(value)
