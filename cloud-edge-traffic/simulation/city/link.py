"""Causal cloud-response delay in simulation time, quantised to the SUMO step."""

import heapq
import math


class PlanLink:
    def __init__(self, delay=0, step=0.5):
        self.delay, self.step, self.pending = delay, step, []

    def send(self, now, plan, measured_seconds=0):
        arrival = math.ceil((now + self.delay + measured_seconds) / self.step - 1e-8) * self.step
        heapq.heappush(self.pending, (arrival, plan["version"], plan))

    def receive(self, now):
        ready, expired = [], []
        while self.pending and self.pending[0][0] <= now:
            _, _, plan = heapq.heappop(self.pending)
            (expired if plan["valid_until"] < now else ready).append(plan)
        return ready, expired
