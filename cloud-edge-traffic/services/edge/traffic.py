"""Real SUMO telemetry enters through HTTP; cloud policy stays advisory."""

import json
import time
import urllib.error
import urllib.request

from services.edge.guidance import service_requests, vehicle_guidance
from services.edge.phases import advance_signal
from shared.cloud_auth import cloud_headers


class TrafficController:
    def __init__(self, cloud_url):
        self.cloud_url = cloud_url
        self.last = {}

    def decide(self, report):
        options = report.get("options", [])
        if not options:
            raise ValueError("nonempty options required")
        local = max(
            options, key=lambda o: float(o["demand"]) + 0.15 * float(o.get("oldest_wait", 0))
        )
        decision = {"phase": local["phase"], "source": "edge-local", "version": 0, "peer_count": 0}
        if report.get("control") == "cloud":
            if report.get("cloud_outage"):
                decision["source"] = "edge-safe-degraded"
            elif self.cloud_url:
                start = time.perf_counter()
                try:
                    req = urllib.request.Request(
                        self.cloud_url.rstrip("/") + "/traffic/report",
                        data=json.dumps(
                            {k: v for k, v in report.items() if k != "approaching"}
                        ).encode(),
                        headers={"Content-Type": "application/json", **cloud_headers()},
                    )
                    with urllib.request.urlopen(req, timeout=0.8) as response:
                        remote = json.load(response)
                    now = float(report["simulation_time"])
                    if (
                        remote.get("intersection_id") != report["intersection_id"]
                        or not now <= remote["valid_until"] <= now + 10
                        or remote["phase"] not in [o["phase"] for o in options]
                    ):
                        raise ValueError("invalid cloud plan")
                    decision = remote
                except (OSError, ValueError, KeyError, urllib.error.URLError):
                    decision["source"] = "edge-safe-degraded"
                decision["cloud_roundtrip_ms"] = round((time.perf_counter() - start) * 1000, 3)
        signal = (
            advance_signal(report, int(decision["phase"]), report.get("control", "local"))
            if "phase_count" in report
            else None
        )
        decision["signal_instruction"] = signal
        decision["vehicle_commands"] = vehicle_guidance({**report, **(signal or {})})
        decision["service_requests"] = service_requests(report)
        decision["route_notices"] = [
            {
                "incident_id": item["incident_id"],
                "avoid_edge": item["edge"],
                "penalty_seconds": 300,
                "valid_until": float(report["simulation_time"]) + 5,
                "source": "city-cloud-incident",
                "receiver": report["intersection_id"],
            }
            for item in decision.get("regional_incidents", [])
            if item["status"] in ("braking", "reported", "dispatched", "on_scene")
        ]
        self.last = {"report": report, "decision": decision}
        return decision
