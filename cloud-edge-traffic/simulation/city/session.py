"""Connect the physical runner to four region services and the actual city-cloud API."""

import hashlib
import json
import shutil
import time
import urllib.error
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock

from shared.cloud_auth import cloud_headers
from shared.http_client import post_json
from simulation.city.demand import requests, write_demand
from simulation.city.demand_profiles import schedule
from simulation.city.link import PlanLink
from simulation.city.metrics import finish, percentile
from simulation.city.signal_adapter import enable_signals

ROOT = Path(__file__).resolve().parents[2]


class CitySession:
    def __init__(self, folder, config, urls):
        self.folder, self.config, self.urls = folder, config, urls
        self.cloud_url = config.get("cloud_url", "http://127.0.0.1:8000")
        self.pool = ThreadPoolExecutor(max_workers=4)
        self.plan = {}
        self.last_eta, self.regional, self.previous_reports = {}, {}, {}
        self.next_update, self.signature = 0, None
        self.cloud_connected = True
        self.metrics = Counter()
        self.request_lock = Lock()
        self.log_lock = Lock()
        self.latencies = []
        self.control_latencies = []
        self.cloud_cpu_samples = []
        self.link = PlanLink(config.get("cloud_delay_seconds", 0))
        self.plan_ages = []
        self.last_control = {}
        self.operating_mode = "normal"
        self.previous_active = False
        self.incident_responses = defaultdict(
            lambda: {"regional_hold_samples": 0, "reroute_changes": 0, "vehicles": set()}
        )
        self.planning_file = (folder / "coordination.ndjson").open("w", encoding="utf-8")

    def log(self, event):
        with self.log_lock:
            self.planning_file.write(json.dumps(event, separators=(",", ":")) + "\n")

    def request(self, url, body, timeout=3):
        kind = "cloud" if "/city/" in url or "/control/" in url else "region"
        size = len(json.dumps(body).encode())
        start = time.perf_counter()
        failed = False
        result = None
        try:
            result, duration = post_json(
                url, body, timeout, headers=cloud_headers() if kind == "cloud" else None
            )
            if "/city/" in url:
                self.log(
                    {
                        "event": "cloud_exchange",
                        "endpoint": url.rsplit("/", 1)[-1],
                        "request": body,
                        "response": result,
                        "duration_ms": duration,
                    }
                )
            return result, duration
        except Exception:
            failed = True
            raise
        finally:
            with self.request_lock:
                duration = (time.perf_counter() - start) * 1000
                self.latencies.append(duration)
                self.metrics[kind + "_requests"] += 1
                self.metrics[kind + "_request_bytes"] += size
                self.metrics[kind + "_failures"] += int(failed)
                if url.endswith("/batch"):
                    self.control_latencies.append(duration)
                    self.metrics["control_requests"] += 1
                    self.metrics["control_request_bytes"] += size
                    self.metrics["control_failures"] += int(failed)
                    self.log(
                        {
                            "event": "control_http",
                            "time": body["simulation_time"],
                            "region": body["region"],
                            "endpoint": url,
                            "duration_ms": duration,
                            "request_bytes": size,
                            "failed": failed,
                            "decisions_sha256": hashlib.sha256(
                                json.dumps(result["decisions"], sort_keys=True).encode()
                            ).hexdigest()
                            if result
                            else None,
                        }
                    )

    def prepare(self):
        source = ROOT / "work/city-network"
        meta = json.loads((source / "metadata.json").read_text(encoding="utf-8"))
        for name in (
            "network.net.xml",
            "nodes.nod.xml",
            "edges.edg.xml",
            "connections.con.xml",
            "netconvert.log",
        ):
            shutil.copyfile(source / name, self.folder / name)
        self.meta = meta
        if self.config["mode"] != "reservation":
            enable_signals(self.folder, meta)
        trips = requests(meta, self.config)
        self.initial_body = {
            "run_id": self.folder.name,
            "edge_model": meta["edge_model"],
            "regions": meta["regions"],
            "coordination": self.config["coordination"],
            "trips": trips,
        }
        initial, _ = self.request(self.cloud_url + "/city/plan", self.initial_body, timeout=35)
        self.assignments = initial["assignments"]
        self.last_eta = {p["vehicle_id"]: p["first_eta"] for p in self.assignments}
        write_demand(self.folder, self.assignments, meta)
        (self.folder / "od-requests.json").write_text(
            json.dumps(trips, ensure_ascii=False), encoding="utf-8"
        )
        (self.folder / "demand-profile.json").write_text(
            json.dumps(
                {
                    "synthetic": True,
                    "profile": self.config.get("demand_profile", "legacy"),
                    "periods": schedule(
                        self.config.get("demand_profile", "legacy"), self.config["demand_seconds"]
                    ),
                    "note": "Demand windows represent time-of-day patterns; motion keeps real simulation seconds.",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (self.folder / "initial-plan.json").write_text(
            json.dumps(initial, ensure_ascii=False), encoding="utf-8"
        )
        (self.folder / "scenario.json").write_text(
            json.dumps(meta, ensure_ascii=False), encoding="utf-8"
        )
        return meta

    def configure(self, topologies):
        for region in ("RA", "RB", "RC", "RD"):
            body = {
                "run_id": self.folder.name,
                "region": region,
                "control_method": self.config["mode"],
                "receiving_policy": self.config.get("receiving_policy", "quota"),
                "regions": self.meta["regions"],
                "topologies": {
                    j: topo for j, topo in topologies.items() if self.meta["regions"][j] == region
                },
            }
            url = (
                self.cloud_url + "/control/configure"
                if self.config.get("control_location") == "cloud"
                else self.urls[region] + "/configure"
            )
            self.request(url, body)

    def update(self, now, connection, obs, keepers, incidents, emit):
        self.receive(now, connection, obs, keepers, incidents, emit)
        signature = tuple((i["incident_id"], i["status"]) for i in incidents.snapshot())
        active_now = any(v.startswith("v") for v in obs.current)
        wake = (
            self.config.get("scheduling") == "demand_aware" and active_now != self.previous_active
        )
        self.previous_active = active_now
        if now < self.next_update and signature == self.signature and not wake:
            return
        interval = 10
        if self.config.get("scheduling") == "demand_aware":
            interval = 2 if self.operating_mode == "peak" else 30 if not active_now else 10
        self.signature, self.next_update = signature, now + interval
        roads = defaultdict(lambda: {"count": 0, "queue": 0, "speed_sum": 0})
        active = []
        held = {
            v
            for keeper in keepers.values()
            for v in keeper.leases
            if keeper.leases[v].get("physical_state") != "cleared"
        }
        for vid, car in obs.current.items():
            edge = car["edge"]
            if edge.startswith(":"):
                continue
            roads[edge]["count"] += 1
            roads[edge]["queue"] += int(car["speed"] < 0.1)
            roads[edge]["speed_sum"] += car["speed"]
            if vid.startswith("v"):
                lane_length = connection.lane.getLength(car["lane"])
                active.append(
                    {
                        "vehicle_id": vid,
                        "remaining_route": list(car["route"][car["route_index"] :]),
                        "can_reroute": vid not in held
                        and lane_length - car["position_on_lane"] > 80
                        and vid
                        not in {
                            i["vehicle_id"] for i in incidents.items if i["status"] != "cleared"
                        },
                    }
                )
        telemetry = {
            edge: {
                "count": r["count"],
                "queue": r["queue"],
                "mean_speed": r["speed_sum"] / r["count"],
            }
            for edge, r in roads.items()
        }
        body = {
            "run_id": self.folder.name,
            "simulation_time": now,
            "roads": telemetry,
            "junctions": self.previous_reports,
            "incidents": incidents.snapshot(),
            "vehicles": active,
        }
        try:
            plan, duration_ms = self.request(self.cloud_url + "/city/report", body, timeout=1)
            self.cloud_connected = True
        except urllib.error.HTTPError as exc:
            message = exc.read().decode()
            if exc.code != 400 or "city run is not initialised" not in message:
                raise RuntimeError("City service rejected telemetry: " + message) from exc
            restored, _ = self.request(self.cloud_url + "/city/plan", self.initial_body)
            if [p["first_eta"] for p in restored["assignments"]] != [
                p["first_eta"] for p in self.assignments
            ]:
                raise RuntimeError("Restored cloud changed original ETA")
            plan, duration_ms = self.request(self.cloud_url + "/city/report", body)
            self.cloud_connected = True
            self.metrics["cloud_state_restores"] += 1
            self.log({"event": "cloud_state_restored", "time": now, "version": plan["version"]})
        except OSError as exc:
            self.cloud_connected = False
            self.metrics["cloud_unavailable_updates"] += 1
            self.log({"event": "cloud_unavailable", "time": now, "error": str(exc)})
            return
        self.link.send(
            now,
            plan,
            duration_ms / 1000 if self.config.get("cloud_delay_model") == "measured" else 0,
        )
        self.metrics["global_updates"] += 1
        self.log({"event": "global_plan", "time": now, **plan})
        self.receive(now, connection, obs, keepers, incidents, emit)

    def receive(self, now, connection, obs, keepers, incidents, emit):
        ready, expired = self.link.receive(now)
        for plan in expired:
            self.metrics["expired_cloud_plans"] += 1
            self.log({"event": "cloud_plan_expired", "time": now, "version": plan["version"]})
        for plan in ready:
            self.plan = plan
            self.plan_ages.append(now - plan["simulation_time"])
            self.metrics["applied_cloud_plans"] += 1
            self.apply(now, plan, connection, obs, keepers, incidents, emit)

    def apply(self, now, plan, connection, obs, keepers, incidents, emit):
        held = {
            v
            for k in keepers.values()
            for v, lease in k.leases.items()
            if lease.get("physical_state") != "cleared"
        }
        disabled = {i["vehicle_id"] for i in incidents.items if i["status"] != "cleared"}
        for update in plan["vehicle_updates"]:
            vid = update["vehicle_id"]
            if vid not in obs.current:
                continue
            self.last_eta[vid] = update["latest_eta"]
            if update["changed"]:
                car = obs.current[vid]
                current = list(car["route"][car["route_index"] :])
                proposed = list(update["route"])
                if car["edge"] in proposed:
                    proposed = proposed[proposed.index(car["edge"]) :]
                if (
                    car["edge"].startswith(":")
                    or not proposed
                    or proposed[0] != car["edge"]
                    or vid in held
                    or vid in disabled
                    or connection.lane.getLength(car["lane"]) - car["position_on_lane"] <= 80
                    or (
                        self.meta["edge_model"][car["edge"]]["target"] in self.meta["regions"]
                        and proposed[:2] != current[:2]
                    )
                ):
                    self.metrics["stale_route_updates"] += 1
                    continue
                if proposed == current:
                    continue
                before = list(car["route"])
                for keeper in keepers.values():
                    keeper.remove_gate(vid)
                connection.vehicle.setRoute(vid, proposed)
                obs.current[vid]["route"] = tuple(connection.vehicle.getRoute(vid))
                obs.current[vid]["route_index"] = connection.vehicle.getRouteIndex(vid)
                self.metrics["global_reroutes"] += 1
                for incident_id in update.get("incident_ids", []):
                    response = self.incident_responses[incident_id]
                    response["reroute_changes"] += 1
                    response["vehicles"].add(vid)
                    self.metrics["incident_reroutes"] += 1
                emit(
                    {
                        "time": now,
                        "event": "global_reroute_applied",
                        **update,
                        "before": before,
                        "after": list(obs.current[vid]["route"]),
                    }
                )

    def decide(self, now, reports):
        queue = sum(sum(r["incoming_queues"].values()) for r in reports)
        previous_mode = self.operating_mode
        self.operating_mode = (
            "peak"
            if queue >= 40
            else "normal"
            if any(r["approaching"] or r.get("internal_vehicles") for r in reports)
            else "eco"
        )
        if self.operating_mode != previous_mode:
            self.log(
                {
                    "event": "operating_mode_changed",
                    "time": now,
                    "mode": self.operating_mode,
                    "queued": queue,
                    "active_control_step_seconds": 0.5,
                    "idle_control_poll_seconds": 5,
                    "scheduling": self.config.get("scheduling", "always"),
                }
            )
        selected = []
        for report in reports:
            j = report["intersection_id"]
            idle = (
                not report["approaching"]
                and not report["progress"]
                and not report["internal_vehicles"]
            )
            if (
                self.config.get("scheduling") == "demand_aware"
                and idle
                and now - self.last_control.get(j, -100) < 5
            ):
                self.metrics["idle_control_skips"] += 1
            else:
                selected.append(report)
                self.last_control[j] = now
        self.previous_reports = {
            r["intersection_id"]: {
                k: v
                for k, v in r.items()
                if k not in ("approaching", "progress", "reservation_topology")
            }
            for r in reports
        }
        for j, report in self.previous_reports.items():
            report["region"] = self.meta["regions"][j]
            report["edge_url"] = self.urls[self.meta["regions"][j]] + "/state"
        valid_cloud = self.cloud_connected and self.plan.get("valid_until", -1) >= now
        plan = self.plan if valid_cloud else {}

        def region_call(region):
            body = {
                "run_id": self.folder.name,
                "region": region,
                "simulation_time": now,
                "coordination": self.config["coordination"],
                "reports": [
                    {k: v for k, v in r.items() if k != "reservation_topology"}
                    for r in selected
                    if self.meta["regions"][r["intersection_id"]] == region
                ],
                "peer_states": plan.get("regional_states", self.previous_reports),
                "receiving_limits": plan.get("receiving_limits", {}),
                "route_notices": plan.get("route_notices", []),
                "global_version": plan.get("version", 0),
                "cloud_connected": valid_cloud,
            }
            if not body["reports"]:
                return None
            url = (
                self.cloud_url + "/control/batch"
                if self.config.get("control_location") == "cloud"
                else self.urls[region] + "/batch"
            )
            return self.request(url, body)

        futures = {r: self.pool.submit(region_call, r) for r in ("RA", "RB", "RC", "RD")}
        selected_ids = {r["intersection_id"] for r in selected}
        decisions = {
            r["intersection_id"]: {
                "kind": "reservation" if self.config["mode"] == "reservation" else "signal",
                "source": "idle-energy-saving",
                "vehicle_commands": [],
                "slots": [],
                "changes": [],
                "route_notices": [],
                "service_requests": [],
                "metrics": {},
                "desired_phase": r.get("phase", 0),
                "competing_demand": False,
            }
            for r in reports
            if r["intersection_id"] not in selected_ids
        }
        for region, future in futures.items():
            result = future.result()
            if result is None:
                continue
            response, _ = result
            self.metrics["controller_batches"] += 1
            self.metrics["controller_cpu_microseconds"] += round(
                response["compute_cpu_seconds"] * 1e6
            )
            self.metrics["controller_wall_microseconds"] += round(
                response["compute_wall_seconds"] * 1e6
            )
            self.regional[region] = {k: v for k, v in response.items() if k != "decisions"}
            decisions.update(response["decisions"])
            self.metrics["regional_hold_samples"] += sum(
                d.get("regional_holds", 0) for d in response["decisions"].values()
            )
            for decision in response["decisions"].values():
                for incident_id, count in decision.get("incident_holds", {}).items():
                    self.incident_responses[incident_id]["regional_hold_samples"] += count
                    self.metrics["regional_incident_hold_samples"] += count
        if now % 5 == 0:
            self.log({"event": "regional_plan", "time": now, "regions": self.regional})
        return decisions

    def frame(self):
        return {
            "coordination": self.config["coordination"],
            "operating_mode": self.operating_mode,
            "control_location": self.config.get("control_location", "edge"),
            "scheduling": self.config.get("scheduling", "always"),
            "regions": self.regional,
            "global_version": self.plan.get("version", 0),
            "cloud_connected": self.cloud_connected,
            "metrics": dict(self.metrics),
            "cloud_delay_seconds": self.link.delay,
            "cloud_url": self.cloud_url,
            "cloud_delay_model": self.config.get("cloud_delay_model", "configured"),
            "incident_responses": self.responses(),
            "control_api_p50_ms": percentile(self.control_latencies, 0.5),
            "control_api_p95_ms": percentile(self.control_latencies, 0.95),
            "control_api_p99_ms": percentile(self.control_latencies, 0.99),
            "mean_applied_plan_age_seconds": sum(self.plan_ages) / len(self.plan_ages)
            if self.plan_ages
            else None,
            "selected_origin": self.config["origin"],
            "selected_destination": self.config["destination"],
        }

    def sample_cloud_cpu(self):
        req = urllib.request.Request(self.cloud_url + "/runtime/resources", headers=cloud_headers())
        with urllib.request.urlopen(req, timeout=3) as response:
            self.cloud_cpu_samples.append(json.load(response))

    def finish(self, trips):
        result = finish(self.folder, self.assignments, trips, self.last_eta)
        start, end = self.cloud_cpu_samples
        same_process = (start["pid"], start["started_at"]) == (end["pid"], end["started_at"])
        return {
            **dict(self.metrics),
            "arrival_metrics": result,
            "actual_cloud_cpu_samples": self.cloud_cpu_samples,
            "actual_cloud_cpu_delta_seconds": max(
                0, end["process_cpu_seconds"] - start["process_cpu_seconds"]
            )
            if same_process
            else None,
            "cloud_cpu_window_restarted": not same_process,
            "control_api_p50_ms": percentile(self.control_latencies, 0.5),
            "control_api_p95_ms": percentile(self.control_latencies, 0.95),
            "control_api_p99_ms": percentile(self.control_latencies, 0.99),
            "regional_service_count": 4,
            "taper_connections": len(self.meta["tapers"]),
            "mean_applied_plan_age_seconds": sum(self.plan_ages) / len(self.plan_ages)
            if self.plan_ages
            else None,
            "incident_responses": self.responses(),
        }

    def responses(self):
        return {
            i: {
                **row,
                "vehicles": sorted(row["vehicles"]),
                "unique_rerouted_vehicles": len(row["vehicles"]),
            }
            for i, row in self.incident_responses.items()
        }

    def close(self):
        self.pool.shutdown(wait=True)
        self.planning_file.close()
