from __future__ import annotations

import argparse
import json
import os
import threading
import time
import urllib.error
import urllib.request

from services.common_http import JsonHandler, ServiceHTTPServer
from services.edge.reservation_cloud import ReservationCloud
from services.edge.reservations import ReservationController
from services.edge.scheduler import IntersectionScheduler
from services.edge.traffic import TrafficController
from services.metrics import HttpMetrics
from shared.cloud_auth import cloud_headers
from shared.protocol import ReservationRequest


class EdgeState:
    def __init__(self, intersection_id: str, cloud_url: str | None, secret: str) -> None:
        self.intersection_id = intersection_id
        self.cloud_url = cloud_url
        self.scheduler = IntersectionScheduler(intersection_id, emergency_secret=secret)
        self.cloud_connected = False
        self.started_at = time.time()
        self.metrics = HttpMetrics()
        self.traffic = TrafficController(cloud_url)
        self.autonomous = ReservationController(intersection_id, cloud_url)
        self.active_kind = "signal"
        self.reservation_cloud = ReservationCloud(intersection_id, cloud_url)

    def heartbeat(self) -> None:
        if not self.cloud_url:
            return
        payload = json.dumps(
            {
                "intersection_id": self.intersection_id,
                "edge_url": os.getenv("PUBLIC_EDGE_URL", "unknown"),
                "status": "healthy",
                "timestamp_ms": int(time.time() * 1000),
            }
        ).encode()
        request = urllib.request.Request(
            f"{self.cloud_url.rstrip('/')}/intersections/heartbeat",
            data=payload,
            headers={"Content-Type": "application/json", **cloud_headers()},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=1.0):
                self.cloud_connected = True
        except (urllib.error.URLError, TimeoutError):
            self.cloud_connected = False


def build_handler(state: EdgeState):
    class Handler(JsonHandler):
        def do_GET(self) -> None:
            if self.path == "/health":
                self.send_json(
                    200,
                    {
                        "service": "edge-intersection",
                        "intersection_id": state.intersection_id,
                        "status": "healthy",
                        "cloud_connected": state.cloud_connected,
                        "mode": "cloud-edge" if state.cloud_connected else "edge-safe-degraded",
                        "uptime_seconds": round(time.time() - state.started_at, 3),
                    },
                )
            elif self.path == "/state":
                self.send_json(200, state.scheduler.snapshot())
            elif self.path == "/traffic/state":
                self.send_json(
                    200,
                    state.autonomous.last
                    if state.active_kind == "reservation"
                    else state.traffic.last,
                )
            elif self.path == "/reservations/state":
                self.send_json(200, state.autonomous.last)
            elif self.path == "/performance":
                self.send_json(200, state.metrics.snapshot())
            elif self.path == "/metrics":
                metrics = state.scheduler.metrics
                lines = [
                    f'edge_vehicle_reservations_granted_total{{intersection="{state.intersection_id}"}} {getattr(state.autonomous, "metrics", {}).get("granted", 0)}',
                    f'edge_vehicle_reservations_committed_total{{intersection="{state.intersection_id}"}} {getattr(state.autonomous, "metrics", {}).get("committed", 0)}',
                    f'edge_requests_total{{intersection="{state.intersection_id}"}} {metrics["requests_total"]}',
                    f'edge_reservations_accepted_total{{intersection="{state.intersection_id}"}} {metrics["accepted_total"]}',
                    f'edge_reservations_rejected_total{{intersection="{state.intersection_id}"}} {metrics["rejected_total"]}',
                    f'edge_emergency_requests_total{{intersection="{state.intersection_id}"}} {metrics["emergency_total"]}',
                    f'edge_cloud_connected{{intersection="{state.intersection_id}"}} {1 if state.cloud_connected else 0}',
                ]
                self.send_text(
                    200,
                    "\n".join(lines) + "\n" + state.metrics.prometheus(),
                    "text/plain; version=0.0.4",
                )
            else:
                self.send_json(404, {"error": "not_found"})

        def do_POST(self) -> None:
            if self.path == "/traffic":
                try:
                    report = self.read_json()
                    if report.get("intersection_id") != state.intersection_id:
                        raise ValueError("wrong intersection")
                    if report.get("control") == "reservation":
                        state.active_kind = "reservation"
                        advisory = state.reservation_cloud.advise(report)
                        self.send_json(200, state.autonomous.step(report, advisory))
                    else:
                        state.active_kind = "signal"
                        self.send_json(200, state.traffic.decide(report))
                except (KeyError, TypeError, ValueError) as exc:
                    self.send_json(400, {"error": str(exc)})
                return
            if self.path != "/reserve":
                self.send_json(404, {"error": "not_found"})
                return
            try:
                reservation = ReservationRequest.from_dict(self.read_json())
                mode = "cloud-edge" if state.cloud_connected else "edge-safe-degraded"
                decision = state.scheduler.reserve(reservation, int(time.time() * 1000), mode)
                self.send_json(200 if decision.accepted else 409, decision.to_dict())
            except (ValueError, TypeError, json.JSONDecodeError) as exc:
                self.send_json(400, {"error": "invalid_request", "detail": str(exc)})

    return Handler


def heartbeat_loop(state: EdgeState, interval: float = 2.0) -> None:
    while True:
        state.heartbeat()
        time.sleep(interval)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "8101")))
    parser.add_argument("--host", default=os.getenv("BIND_HOST", "127.0.0.1"))
    parser.add_argument("--intersection-id", default=os.getenv("INTERSECTION_ID", "TW-TPE-001"))
    parser.add_argument("--cloud-url", default=os.getenv("CLOUD_URL"))
    parser.add_argument("--secret", default=os.getenv("EMERGENCY_SECRET", "research-only-secret"))
    args = parser.parse_args()
    state = EdgeState(args.intersection_id, args.cloud_url, args.secret)
    if args.cloud_url:
        thread = threading.Thread(target=heartbeat_loop, args=(state,), daemon=True)
        thread.start()
    server = ServiceHTTPServer((args.host, args.port), build_handler(state))
    server.metrics = state.metrics
    print(f"edge {args.intersection_id} listening on {args.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
