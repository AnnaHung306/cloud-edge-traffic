import argparse
import json
import mimetypes
import os
import time
import urllib.request
from threading import Lock, Thread
from urllib.parse import parse_qs, urlencode, urlsplit

from runtime.cluster import ROOT, Cluster
from runtime.replay import ReplayStore
from services.common_http import JsonHandler, ServiceHTTPServer
from shared.city_routing import candidates
from shared.cloud_auth import cloud_headers
from simulation.autonomous_runner import run as run_autonomous
from simulation.city.network import build_network
from simulation.incident_policy import prepare_incidents
from simulation.runner import run

WEB = ROOT / "web"
RESULTS = ROOT / "results"


class ResearchApp:
    def __init__(self, cluster):
        self.cluster = cluster
        self.lock = Lock()
        self.status = "idle"
        self.frame = None
        self.error = None
        self.run_id = None
        self.replays = ReplayStore()
        self.city_meta = json.loads(
            (ROOT / "work/city-network/metadata.json").read_text(encoding="utf-8")
        )

    def start(self, value):
        reservation_policy = str(
            value.get(
                "reservation_policy",
                "hybrid" if value.get("network", "four") == "city24" else "legacy",
            )
        )
        config = {
            "network": str(value.get("network", "four")),
            "coordination": str(value.get("coordination", "global")),
            "origin": str(value.get("origin", "W1")),
            "destination": str(value.get("destination", "E2")),
            "traffic_pattern": str(value.get("traffic_pattern", "mixed")),
            "demand_profile": str(value.get("demand_profile", "legacy")),
            "coverage_mix": bool(value.get("coverage_mix", False)),
            "approach_alignment": bool(value.get("approach_alignment", True)),
            "demand_plan": str(value.get("demand_plan", "legacy_mix")),
            "scheduling": str(value.get("scheduling", "always")),
            "reservation_policy": reservation_policy,
            "safety_profile": str(
                value.get(
                    "safety_profile",
                    "merge_safe" if value.get("network", "four") == "city24" else "v5",
                )
            ),
            "lane_recovery": str(
                value.get(
                    "lane_recovery",
                    "legal_detour" if value.get("network", "four") == "city24" else "off",
                )
            ),
            "receiving_policy": str(
                value.get(
                    "receiving_policy",
                    "physical" if reservation_policy in ("convoy", "advance", "hybrid") else "quota",
                )
            ),
            "control_location": str(value.get("control_location", "edge")),
            "cloud_url": self.cluster.cloud_url,
            "planner_location": str(value.get("planner_location", "host")),
            "cloud_delay_seconds": float(value.get("cloud_delay_seconds", 0)),
            "cloud_delay_model": str(value.get("cloud_delay_model", "configured")),
            "mode": str(value.get("mode", "reservation")),
            "vehicles": int(value.get("vehicles", 1000)),
            "seed": int(value.get("seed", 42)),
            "demand_seconds": int(value.get("demand_seconds", 600)),
            "max_seconds": int(value.get("max_seconds", 1800)),
            "pace": float(value.get("pace", 0)),
            "outage": bool(value.get("outage", False)),
            "incident_mode": str(value.get("incident_mode", "rare")),
            "breakdown_rate": float(
                value.get(
                    "breakdown_rate", 0.0001 if value.get("incident_mode") == "random" else 0.000001
                )
            ),
            "incident_seed": value.get("incident_seed"),
            "max_incidents": int(value.get("max_incidents", 3)),
            "flow_case": str(value.get("flow_case", "mixed")),
        }
        if (
            config["network"] not in ("city24", "four")
            or config["coordination"] not in ("local", "regional", "global")
            or config["traffic_pattern"] not in ("mixed", "selected", "cohort")
            or config["mode"] not in ("fixed", "local", "cloud", "reservation")
            or not 1 <= config["vehicles"] <= 20000
            or not 60 <= config["demand_seconds"] <= 7200
            or not config["demand_seconds"] <= config["max_seconds"] <= 14400
            or not 0 <= config["pace"] <= 1
            or config["incident_mode"] not in ("off", "rare", "random")
            or not 0 <= config["breakdown_rate"] <= 0.0001
            or config["flow_case"] not in ("mixed", "parallel_right", "crossing")
            or config["planner_location"] not in ("host", "container")
            or not 0 <= config["cloud_delay_seconds"] <= 60
            or config["cloud_delay_model"] not in ("configured", "measured")
            or config["demand_profile"] not in ("legacy", "commute_day", "offpeak", "spillback")
            or config["demand_plan"] not in ("legacy_mix", "arterial_city")
            or config["scheduling"] not in ("always", "demand_aware")
            or config["reservation_policy"] not in ("legacy", "cruise", "convoy", "advance", "hybrid")
            or config["lane_recovery"] not in ("legal_detour", "off")
            or config["safety_profile"] not in ("merge_safe", "v5")
            or config["receiving_policy"] not in ("quota", "physical")
            or config["control_location"] not in ("edge", "cloud")
        ):
            raise ValueError("invalid experiment range")
        if config["network"] == "city24":
            if config["mode"] == "cloud":
                raise ValueError(
                    "24路口使用固定號誌、需求感應或逐車預約；城市雲計算請選控制計算位置。"
                )
            places = set(self.city_meta["junctions"]) | set(self.city_meta["gates"])
            if (
                config["origin"] not in places
                or config["destination"] not in places
                or config["origin"] == config["destination"]
            ):
                raise ValueError("select distinct valid origin and destination")
            if config["vehicles"] > 2000:
                raise ValueError("city24 local research limit is 2000 trips per run")
            if config["demand_profile"] != "legacy" and config["traffic_pattern"] != "mixed":
                raise ValueError("時段模型使用區域起終點；選定OD及同批次需求請搭配原均勻模型。")
        elif (
            config["demand_profile"] != "legacy"
            or config["control_location"] != "edge"
            or config["scheduling"] != "always"
            or config["reservation_policy"] != "legacy"
            or config["lane_recovery"] != "off"
            or config["safety_profile"] != "v5"
        ):
            raise ValueError("尖離峰、控制計算位置及需求感知頻率適用於24路口；四口使用原比較設定。")
        if config["outage"] and self.cluster.external_cloud:
            raise ValueError("outage test requires locally managed city-cloud")
        if config["planner_location"] == "container":
            config["cloud_url"] = os.getenv("RESEARCH_CONTAINER_URL", "http://127.0.0.1:8300")
            if config["outage"]:
                raise ValueError("outage test controls the host cloud only")
        config = prepare_incidents(config)
        with self.lock:
            if self.status == "running":
                raise RuntimeError("an experiment is already running")
            self.run_id = (
                time.strftime("%Y%m%d-%H%M%S")
                + "-"
                + config["mode"]
                + "-"
                + str(time.time_ns() % 1000000)
            )
            self.status, self.error, self.frame = "running", None, None

        def job():
            try:

                def frame(data):
                    with self.lock:
                        self.frame = data

                execute = (
                    run_autonomous
                    if config["mode"] == "reservation" or config["network"] == "city24"
                    else run
                )
                execute(
                    RESULTS / self.run_id,
                    config,
                    {**self.cluster.edge_urls, **self.cluster.region_urls},
                    frame,
                    self.cluster.cloud,
                    self.cluster.resources,
                )
                self.status = "completed"
            except Exception:  # noqa: BLE001 - job boundary preserves traceback for the UI.
                import traceback

                self.error = traceback.format_exc()
                self.status = "failed"

        Thread(target=job, daemon=True).start()
        return {"run_id": self.run_id, "config": config}

    def snapshot(self):
        with self.lock:
            return {
                "status": self.status,
                "run_id": self.run_id,
                "error": self.error,
                "frame": self.frame,
                "cloud_url": self.cluster.cloud_url,
                "deployment": "remote-cloud"
                if self.cluster.external_cloud
                else "local-multiprocess",
            }

    def monitoring_cloud(self, run_name=""):
        if run_name:
            saved = (RESULTS / run_name / "config.json").resolve()
            if saved.parent.parent != RESULTS.resolve() or not saved.is_file():
                raise ValueError("run_not_found")
            return json.loads(saved.read_text(encoding="utf-8"))["cloud_url"]
        with self.lock:
            city = (self.frame or {}).get("city") or {}
            return city.get("cloud_url", self.cluster.cloud_url)


def handler(app):
    class Handler(JsonHandler):
        def do_POST(self):
            # This research console is loopback-only; forbid cross-origin commands.
            if self.headers.get("Host", "").split(":", 1)[0] not in ("127.0.0.1", "localhost"):
                self.send_json(403, {"error": "loopback_host_required"})
                return
            origin = self.headers.get("Origin")
            if origin and origin not in ("http://" + self.headers.get("Host", ""),):
                self.send_json(403, {"error": "cross_origin_forbidden"})
                return
            try:
                if self.path == "/api/route":
                    value = self.read_json()
                    places = set(app.city_meta["junctions"]) | set(app.city_meta["gates"])
                    if (
                        value.get("origin") not in places
                        or value.get("destination") not in places
                        or value["origin"] == value["destination"]
                    ):
                        raise ValueError("select distinct valid origin and destination")
                    self.send_json(
                        200,
                        {
                            "routes": candidates(
                                app.city_meta, value["origin"], value["destination"]
                            )
                        },
                    )
                    return
                if self.path != "/api/run":
                    self.send_json(404, {"error": "not_found"})
                    return
                result = app.start(self.read_json())
                self.send_json(202, result)
            except (KeyError, ValueError, TypeError) as exc:
                self.send_json(400, {"error": str(exc)})
            except RuntimeError as exc:
                self.send_json(409, {"error": str(exc)})

        def do_GET(self):
            parsed = urlsplit(self.path)
            if parsed.path in ("/api/advance-matrix", "/api/hybrid-matrix"):
                folder = "hybrid-matrix" if parsed.path == "/api/hybrid-matrix" else "advance-matrix"
                target = RESULTS / folder / "comparison.json"
                self.send_json(
                    200,
                    json.loads(target.read_text(encoding="utf-8"))
                    if target.exists()
                    else {"status": "pending", "message": "36 格原生 SUMO 比較尚在收集中。"},
                )
                return
            if parsed.path == "/api/reservation-research":
                target = RESULTS / "reservation-improvement/comparison.json"
                self.send_json(
                    200,
                    json.loads(target.read_text(encoding="utf-8"))
                    if target.exists()
                    else {
                        "status": "pending",
                        "message": "逐車預約瓶頸比較正在重跑；完成後可讀取同車流結果。",
                    },
                )
                return
            if parsed.path == "/api/reservation-figure":
                name = parse_qs(parsed.query).get("name", [""])[0]
                if name not in (
                    "paired-commute.png",
                    "bottleneck-ablation.png",
                    "heavy-backlog.png",
                ):
                    self.send_json(404, {"error": "figure_not_found"})
                    return
                target = RESULTS / "reservation-improvement" / name
                if not target.exists():
                    self.send_json(404, {"error": "figure_not_ready"})
                    return
                content = target.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(content)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(content)
                return
            if parsed.path == "/api/peak-research":
                target = RESULTS / "peak/comparison.json"
                self.send_json(
                    200,
                    json.loads(target.read_text(encoding="utf-8"))
                    if target.exists()
                    else {"status": "pending", "message": "尖離峰比較實驗資料尚在收集中。"},
                )
                return
            if parsed.path == "/api/research":
                target = RESULTS / "research/comparison.json"
                self.send_json(
                    200,
                    json.loads(target.read_text(encoding="utf-8"))
                    if target.exists()
                    else {"status": "pending", "message": "比較實驗資料尚在收集中。"},
                )
                return
            if parsed.path == "/api/cloud-history":
                name = parse_qs(parsed.query).get("run", [""])[0]
                saved = (RESULTS / name / "config.json").resolve()
                cloud_url = app.cluster.cloud_url
                if saved.parent.parent == RESULTS.resolve() and saved.exists():
                    cloud_url = json.loads(saved.read_text(encoding="utf-8")).get(
                        "cloud_url", cloud_url
                    )
                try:
                    with urllib.request.urlopen(
                        urllib.request.Request(
                            cloud_url + "/city/history?" + urlencode({"run": name}),
                            headers=cloud_headers(),
                        ),
                        timeout=2,
                    ) as response:
                        self.send_json(200, json.load(response))
                except OSError:
                    self.send_json(503, {"error": "城市雲暫時無法連線，請在恢復後重新讀取。"})
                return
            if parsed.path == "/api/network":
                self.send_json(200, app.city_meta)
                return
            if parsed.path == "/api/journeys":
                name = parse_qs(parsed.query).get("run", [""])[0]
                target = (RESULTS / name / "journeys.json").resolve()
                if target.parent.parent != RESULTS.resolve() or not target.exists():
                    self.send_json(404, {"error": "journeys_not_ready"})
                    return
                self.send_json(200, json.loads(target.read_text(encoding="utf-8")))
                return
            if parsed.path == "/api/live":
                self.send_json(200, app.snapshot())
                return
            if parsed.path == "/api/runs":
                items = []
                for p in sorted(
                    RESULTS.glob("*/summary.json"), key=lambda p: p.stat().st_mtime, reverse=True
                ):
                    items.append(json.loads(p.read_text(encoding="utf-8")))
                self.send_json(200, {"items": items})
                return
            if parsed.path == "/api/services":
                items = {}
                try:
                    selected = app.monitoring_cloud(parse_qs(parsed.query).get("run", [""])[0])
                except ValueError:
                    self.send_json(404, {"error": "run_not_found"})
                    return
                targets = {
                    "cloud": app.cluster.cloud_url,
                    **app.cluster.edge_urls,
                    **app.cluster.region_urls,
                }
                if selected != app.cluster.cloud_url:
                    targets["active-city-cloud"] = selected
                for name, url in targets.items():
                    try:
                        with urllib.request.urlopen(
                            urllib.request.Request(
                                url + "/performance",
                                headers=cloud_headers()
                                if name in ("cloud", "active-city-cloud")
                                else {},
                            ),
                            timeout=0.5,
                        ) as response:
                            items[name] = json.load(response)
                    except OSError:
                        items[name] = {"status": "unreachable"}
                    items[name]["endpoint"] = url
                self.send_json(200, items)
                return
            if parsed.path == "/api/replay":
                query = parse_qs(parsed.query)
                name = query.get("run", [""])[0]
                target = (RESULTS / name / "frames.ndjson").resolve()
                if target.parent.parent != RESULTS.resolve() or not target.exists():
                    self.send_json(404, {"error": "run_not_found"})
                    return
                try:
                    index = max(0, int(query.get("index", [0])[0]))
                except ValueError:
                    self.send_json(400, {"error": "invalid_index"})
                    return
                frame, count = app.replays.read(target, index)
                if frame is not None and "scenario" not in frame:
                    frame["scenario"] = json.loads(
                        (target.parent / "scenario.json").read_text(encoding="utf-8")
                    )
                self.send_json(
                    200,
                    {
                        "frame": frame,
                        "count": count,
                    },
                )
                return
            target = (
                WEB / ("index.html" if parsed.path == "/" else parsed.path.lstrip("/"))
            ).resolve()
            if not target.is_relative_to(WEB.resolve()) or not target.is_file():
                self.send_json(404, {"error": "not_found"})
                return
            data = target.read_bytes()
            self.send_response(200)
            content_type = (
                "text/javascript; charset=utf-8"
                if target.suffix in (".js", ".mjs")
                else mimetypes.guess_type(target)[0] or "application/octet-stream"
            )
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.write_body(data)

    return Handler


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--cloud-url")
    args = parser.parse_args()
    RESULTS.mkdir(exist_ok=True)
    build_network(ROOT / "work/city-network")
    cluster = Cluster(args.cloud_url)
    app = ResearchApp(cluster)
    server = ServiceHTTPServer(("127.0.0.1", args.port), handler(app))
    try:
        cluster.start()
        print(f"Research application: http://127.0.0.1:{args.port}", flush=True)
        server.serve_forever()
    finally:
        server.server_close()
        cluster.close()


if __name__ == "__main__":
    main()
