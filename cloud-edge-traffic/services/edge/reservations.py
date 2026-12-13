"""Select a reproducible per-car policy; legacy stays available for paired ablations."""

from services.edge.following import approach_ceiling
from services.edge.reservation_advance import AdvanceController
from services.edge.reservation_following import FollowingController
from services.edge.reservation_hybrid import HybridController
from services.edge.reservation_legacy import ReservationController as LegacyController


class ReservationController:
    def __init__(self, junction, cloud_url=None):
        self.junction, self.cloud_url = junction, cloud_url
        self.controller = None
        self.policy = None
        self.last = {}

    def step(self, report, advisory=None):
        policy = report.get("reservation_policy", "legacy")
        if policy not in ("legacy", "cruise", "convoy", "advance", "hybrid"):
            raise ValueError("unknown reservation policy")
        if self.controller is None:
            cls = (
                HybridController
                if policy == "hybrid"
                else AdvanceController
                if policy == "advance"
                else FollowingController
                if policy == "convoy"
                else LegacyController
            )
            self.controller = cls(self.junction, self.cloud_url)
            self.policy = policy
        elif policy != self.policy:
            raise ValueError("policy changed within active controller")
        result = self.controller.step(report, advisory)
        result["policy"] = policy
        if policy == "cruise":
            cars = {c["vehicle_id"]: c for c in report.get("approaching", [])}
            for command in result["vehicle_commands"]:
                if command["action"] != "ENTER":
                    command["speed_ceiling_mps"] = approach_ceiling(cars[command["vehicle_id"]])
        self.last = self.controller.last
        return result

    def __getattr__(self, name):
        if name.startswith("__") or self.controller is None:
            raise AttributeError(name)
        return getattr(self.controller, name)
