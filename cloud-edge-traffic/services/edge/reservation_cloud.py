"""Aggregate cloud telemetry at 2 simulated seconds; immediate incident transitions."""

import json
import time
import urllib.request

from shared.cloud_auth import cloud_headers


class ReservationCloud:
    def __init__(self, junction, url):
        self.junction, self.url = junction, url
        self.run = None
        self.next_update = 0
        self.cached = None
        self.signature = None

    def advise(self, report):
        now = float(report["simulation_time"])
        if self.run != report["run_id"]:
            self.run = report["run_id"]
            self.next_update = 0
            self.cached = None
            self.signature = None
        signature = tuple((i["incident_id"], i["status"]) for i in report.get("incidents", []))
        if signature != self.signature:
            self.next_update = 0
            self.signature = signature
        if self.cached and now < self.next_update and self.cached.get("valid_until", now) >= now:
            return {**self.cached, "cached": True}
        if not self.url:
            return {"source": "edge-reservation", "peer_count": 0}
        payload = {
            k: v
            for k, v in report.items()
            if k not in ("approaching", "progress", "reservation_topology")
        }
        req = urllib.request.Request(
            self.url.rstrip("/") + "/traffic/report",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json", **cloud_headers()},
        )
        start = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=0.8) as response:
                advice = json.load(response)
            if (
                advice.get("intersection_id") != self.junction
                or not now <= advice.get("valid_until", -1) <= now + 10
            ):
                raise ValueError("invalid cloud advisory")
        except (OSError, ValueError) as exc:
            advice = {
                "source": "edge-safe-degraded",
                "peer_count": 0,
                "valid_until": now + 2,
                "cloud_error": str(exc),
            }
        advice.update(
            cached=False,
            telemetry_time=now,
            cloud_roundtrip_ms=round((time.perf_counter() - start) * 1000, 3),
        )
        self.cached = advice
        self.next_update = now + 2
        return advice
