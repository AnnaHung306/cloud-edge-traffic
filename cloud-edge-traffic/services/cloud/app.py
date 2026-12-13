from __future__ import annotations

import argparse
import hmac
import json
import os
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from services.cloud.city import CityPlanner
from services.cloud.coordinator import Coordinator
from services.cloud.jobs import JobConflict, JobStore
from services.common_http import JsonHandler, ServiceHTTPServer
from services.metrics import HttpMetrics
from services.region.app import Region
from shared.security import issue_emergency_token


class CloudState:
    def __init__(self, database_path: str, secret: str) -> None:
        Path(database_path).parent.mkdir(parents=True, exist_ok=True)
        self.database_path = database_path
        self.secret = secret
        self.coordinator = Coordinator()
        self.city = CityPlanner()
        self.metrics = HttpMetrics()
        self.admin_key = os.getenv("CLOUD_ADMIN_KEY", "")
        self.api_key = os.getenv("CLOUD_API_KEY", "")
        self.worker_key = os.getenv("WORKER_API_KEY", "")
        self.planning_backend = os.getenv("PLANNING_BACKEND", "inline")
        self.started_at = time.time()
        self._lock = threading.RLock()
        self._initialize()
        self.jobs = JobStore(database_path)
        self.control_regions = {r: Region(r) for r in ("RA", "RB", "RC", "RD")}

    def initial_plan(self, body):
        if self.planning_backend == "inline":
            return self.city.initialise(body)
        if self.planning_backend != "worker":
            raise ValueError("unknown planning backend")
        job_id = "city-plan:" + body["run_id"]
        self.jobs.submit({"job_id": job_id, "task": "initial_route_plan", "input": body})
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            job = self.jobs.get(job_id)
            if job["status"] == "completed":
                plan = self.city.install_initial(body, job["result"])
                self.record_event(
                    {
                        "event_type": "city_worker_plan",
                        "job_id": job_id,
                        "worker": job["worker"],
                        "metrics": job["metrics"],
                    }
                )
                return plan
            if job["status"] == "failed":
                raise RuntimeError("planning worker failed: " + str(job["error"]))
            time.sleep(0.02)
        raise TimeoutError("planning worker deadline exceeded")

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=5)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        with closing(self._connect()) as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS intersections (
                    intersection_id TEXT PRIMARY KEY,
                    edge_url TEXT NOT NULL,
                    status TEXT NOT NULL,
                    last_seen_ms INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_type TEXT NOT NULL,
                    intersection_id TEXT,
                    payload TEXT NOT NULL,
                    created_at_ms INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS rescue_requests (
                    run_id TEXT NOT NULL,
                    incident_id TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    updated_at_ms INTEGER NOT NULL,
                    PRIMARY KEY(run_id, incident_id)
                );
                """
            )
            connection.commit()

    @staticmethod
    def _save_heartbeat(connection, value):
        connection.execute(
            "INSERT INTO intersections VALUES (?, ?, ?, ?) ON CONFLICT(intersection_id) DO UPDATE SET edge_url=excluded.edge_url,status=excluded.status,last_seen_ms=excluded.last_seen_ms",
            (
                str(value["intersection_id"]),
                str(value.get("edge_url", "unknown")),
                str(value.get("status", "unknown")),
                int(value.get("timestamp_ms", time.time() * 1000)),
            ),
        )

    def heartbeat(self, value: dict[str, object]) -> None:
        with self._lock, closing(self._connect()) as connection, connection:
            self._save_heartbeat(connection, value)

    def intersections(self) -> list[dict[str, object]]:
        now_ms = int(time.time() * 1000)
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT * FROM intersections ORDER BY intersection_id"
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["connected"] = now_ms - int(row["last_seen_ms"]) < 7000
            result.append(item)
        return result

    @staticmethod
    def _save_event(connection, value):
        connection.execute(
            "INSERT INTO events(event_type, intersection_id, payload, created_at_ms) VALUES (?, ?, ?, ?)",
            (
                str(value.get("event_type", "telemetry")),
                value.get("intersection_id"),
                json.dumps(value, ensure_ascii=False, separators=(",", ":")),
                int(time.time() * 1000),
            ),
        )

    @staticmethod
    def _save_incidents(connection, run_id, incidents):
        connection.executemany(
            "INSERT INTO rescue_requests VALUES (?, ?, ?, ?) ON CONFLICT(run_id, incident_id) DO UPDATE SET payload=excluded.payload,updated_at_ms=excluded.updated_at_ms",
            [
                (
                    str(run_id),
                    str(item["incident_id"]),
                    json.dumps(item, ensure_ascii=False),
                    int(time.time() * 1000),
                )
                for item in incidents
            ],
        )

    def record_event(self, value: dict[str, object]) -> None:
        with self._lock, closing(self._connect()) as connection, connection:
            self._save_event(connection, value)

    def traffic_report(self, body):
        plan = (
            self.coordinator.reservation_report(body)
            if body.get("control") == "reservation"
            else self.coordinator.report(body)
        )
        with self._lock, closing(self._connect()) as connection, connection:
            self._save_incidents(connection, body.get("run_id", ""), body.get("incidents", []))
            if float(body["simulation_time"]) % 5 == 0:
                self._save_event(connection, {"event_type": "junction_congestion", **body})
        return plan

    def city_report(self, body):
        # One durable transaction per telemetry batch; no weaker synchronous setting.
        with self._lock:
            plan = self.city.update(body)
            with closing(self._connect()) as connection, connection:
                for report in body["junctions"].values():
                    value = {**report, "control": "reservation"}
                    self.coordinator.reservation_report(value)
                    self._save_incidents(connection, body["run_id"], value.get("incidents", []))
                    if float(value["simulation_time"]) % 5 == 0:
                        self._save_event(connection, {"event_type": "junction_congestion", **value})
                    self._save_heartbeat(
                        connection,
                        {
                            "intersection_id": value["intersection_id"],
                            "edge_url": value.get("edge_url", ""),
                            "status": "city24-telemetry",
                        },
                    )
                # The city snapshot is newer than the previous half-step node reports.
                self._save_incidents(connection, body["run_id"], body.get("incidents", []))
                self._save_event(
                    connection,
                    {
                        "event_type": "city_global_plan",
                        "run_id": body["run_id"],
                        "simulation_time": body["simulation_time"],
                        "version": plan["version"],
                        "cross_region_quotas": plan["cross_region_quotas"],
                        "junctions": body["junctions"],
                        "roads": body["roads"],
                        "incidents": body.get("incidents", []),
                    },
                )
            return plan

    def rescue_requests(self, run_id):
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT payload FROM rescue_requests WHERE run_id=?", (run_id,)
            ).fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def city_history(self, run_id):
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT payload FROM events WHERE event_type='city_global_plan' AND json_extract(payload, '$.run_id')=? ORDER BY id DESC LIMIT 10",
                (run_id,),
            ).fetchall()
            count = connection.execute(
                "SELECT COUNT(*) FROM events WHERE event_type='city_global_plan' AND json_extract(payload, '$.run_id')=?",
                (run_id,),
            ).fetchone()[0]
        return {
            "run_id": run_id,
            "stored_updates": count,
            "items": [json.loads(row["payload"]) for row in rows],
        }


def build_handler(state: CloudState):
    class Handler(JsonHandler):
        def authorised(self):
            if self.path == "/health":
                return True
            key = (
                state.worker_key
                if self.path in ("/compute/claim", "/compute/complete")
                else state.admin_key
                if self.path == "/emergency/token"
                else state.api_key
            )
            if key and not hmac.compare_digest(
                self.headers.get("Authorization", ""), "Bearer " + key
            ):
                self.send_json(401, {"error": "authorization_required"})
                return False
            return True

        def do_GET(self) -> None:
            if not self.authorised():
                return
            parsed = urlsplit(self.path)
            if parsed.path == "/compute/status":
                self.send_json(200, state.jobs.status())
            elif parsed.path == "/compute/job":
                try:
                    self.send_json(200, state.jobs.get(parse_qs(parsed.query).get("id", [""])[0]))
                except KeyError:
                    self.send_json(404, {"error": "job_not_found"})
            elif parsed.path == "/rescue/requests":
                run_id = parse_qs(parsed.query).get("run_id", [""])[0]
                self.send_json(200, {"items": state.rescue_requests(run_id)})
            elif parsed.path == "/city/history":
                run_id = parse_qs(parsed.query).get("run", [""])[0]
                self.send_json(200, state.city_history(run_id))
            elif self.path == "/health":
                self.send_json(
                    200,
                    {
                        "service": "city-cloud-control",
                        "status": "healthy",
                        "planning_backend": state.planning_backend,
                        "uptime_seconds": round(time.time() - state.started_at, 3),
                    },
                )
            elif self.path == "/intersections":
                self.send_json(200, {"items": state.intersections()})
            elif self.path == "/coordination":
                self.send_json(200, state.coordinator.snapshot())
            elif self.path == "/city/state":
                self.send_json(200, state.city.snapshot())
            elif self.path == "/runtime/resources":
                self.send_json(
                    200,
                    {
                        "pid": os.getpid(),
                        "started_at": state.started_at,
                        "process_cpu_seconds": time.process_time(),
                        "platform": os.name,
                        "sampled_wall_time": time.time(),
                    },
                )
            elif self.path == "/performance":
                self.send_json(200, state.metrics.snapshot())
            elif self.path == "/metrics":
                intersections = state.intersections()
                connected = sum(1 for item in intersections if item["connected"])
                self.send_text(
                    200,
                    f"cloud_intersections_total {len(intersections)}\ncloud_intersections_connected {connected}\n"
                    + state.metrics.prometheus(),
                    "text/plain; version=0.0.4",
                )
            else:
                self.send_json(404, {"error": "not_found"})

        def do_POST(self) -> None:
            if not self.authorised():
                return
            try:
                self.max_body_bytes = (
                    16_000_000
                    if self.path.startswith("/compute/") or self.path == "/city/plan"
                    else 2_000_000
                )
                body = self.read_json()
                if self.path == "/control/configure":
                    self.send_json(200, state.control_regions[body["region"]].configure(body))
                elif self.path == "/control/batch":
                    self.send_json(200, state.control_regions[body["region"]].decide(body))
                elif self.path == "/compute/jobs":
                    self.send_json(202, state.jobs.submit(body))
                elif self.path == "/compute/claim":
                    self.send_json(200, state.jobs.claim(body))
                elif self.path == "/compute/complete":
                    self.send_json(200, state.jobs.complete(body))
                elif self.path == "/city/plan":
                    plan = state.initial_plan(body)
                    state.record_event({"event_type": "city_initial_plan", **plan})
                    self.send_json(200, plan)
                elif self.path == "/city/report":
                    plan = state.city_report(body)
                    self.send_json(200, plan)
                elif self.path == "/traffic/report":
                    self.send_json(200, state.traffic_report(body))
                elif self.path == "/intersections/heartbeat":
                    if "intersection_id" not in body:
                        raise ValueError("intersection_id is required")
                    state.heartbeat(body)
                    self.send_json(200, {"accepted": True})
                elif self.path == "/emergency/token":
                    if not state.admin_key or not hmac.compare_digest(
                        self.headers.get("Authorization", ""), "Bearer " + state.admin_key
                    ):
                        self.send_json(403, {"error": "admin_authorization_required"})
                        return
                    token = issue_emergency_token(
                        state.secret,
                        str(body["vehicle_id"]),
                        [str(value) for value in body["intersection_ids"]],
                        int(body.get("ttl_seconds", 300)),
                    )
                    self.send_json(201, {"token": token})
                elif self.path == "/events":
                    state.record_event(body)
                    self.send_json(202, {"accepted": True})
                else:
                    self.send_json(404, {"error": "not_found"})
            except JobConflict as exc:
                self.send_json(409, {"error": str(exc)})
            except (RuntimeError, TimeoutError) as exc:
                self.send_json(503, {"error": str(exc)})
            except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
                self.send_json(400, {"error": "invalid_request", "detail": str(exc)})

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "8000")))
    parser.add_argument("--host", default=os.getenv("BIND_HOST", "127.0.0.1"))
    parser.add_argument("--database", default=os.getenv("DATABASE_PATH", "data/cloud.db"))
    parser.add_argument("--secret", default=os.getenv("EMERGENCY_SECRET", "research-only-secret"))
    args = parser.parse_args()
    if args.host not in ("127.0.0.1", "localhost") and (
        not os.getenv("CLOUD_API_KEY") or not os.getenv("WORKER_API_KEY")
    ):
        raise SystemExit("Public/container binding requires CLOUD_API_KEY and WORKER_API_KEY")
    state = CloudState(args.database, args.secret)
    server = ServiceHTTPServer((args.host, args.port), build_handler(state))
    server.metrics = state.metrics
    print(f"cloud control listening on {args.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
