"""Check the real authenticated cloud handler's one-second budget after indexing."""

import copy
import hashlib
import json
import os
import threading
import urllib.request
import uuid
from pathlib import Path

from experiments.peak_storage import atomic_json
from services.cloud.app import CloudState, build_handler
from services.common_http import ServiceHTTPServer
from shared.cloud_auth import cloud_headers
from shared.http_client import post_json
from simulation.runner import IMPLEMENTATION_HASH

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/reservation-improvement"


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def fixture():
    target = OUT / "cloud-766-fixture.json"
    if target.exists():
        return json.loads(target.read_text(encoding="utf-8"))
    path = ROOT / "results/20261208-095550-local-224300/coordination.ndjson"
    with path.open(encoding="utf-8") as stream:
        initial = json.loads(next(stream))["request"]
    with path.open("rb") as stream:
        stream.seek(max(0, path.stat().st_size - 6_000_000))
        for line in reversed(stream.read().splitlines()):
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("event") == "cloud_exchange" and event.get("endpoint") == "report":
                value = {
                    "source_run": initial["run_id"],
                    "initial": initial,
                    "telemetry": event["request"],
                }
                atomic_json(target, value)
                return value
    raise AssertionError("Actual native telemetry is required")


def main():
    with urllib.request.urlopen("http://127.0.0.1:8080/api/live", timeout=20) as response:
        assert json.load(response)["status"] != "running", "Do not overlap a native experiment"
    for line in (ROOT / "work/research.env").read_text(encoding="utf-8").splitlines():
        key, _, value = line.partition("=")
        if key in {"CLOUD_API_KEY", "WORKER_API_KEY", "EMERGENCY_SECRET"}:
            os.environ[key] = value
    sample = fixture()
    initial, telemetry = copy.deepcopy(sample["initial"]), copy.deepcopy(sample["telemetry"])
    probe = "local-cloud-index-probe-" + uuid.uuid4().hex
    initial["run_id"] = telemetry["run_id"] = probe
    for report in telemetry["junctions"].values():
        report["run_id"] = probe
    state = CloudState(str(ROOT / "work/services/cloud.db"), os.environ["EMERGENCY_SECRET"])
    assert state.planning_backend == "inline"
    study = json.loads((OUT / "study.json").read_text(encoding="utf-8"))
    check_run = next(
        row["run_id"] for row in study["cases"] if row["case_id"] == "heavy-reservation"
    )
    saved = digest(state.city_history(check_run))
    server = ServiceHTTPServer(("127.0.0.1", 0), build_handler(state))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}"
    durations, responses = [], []
    try:
        for _ in range(5):
            post_json(url + "/city/plan", initial, timeout=3, headers=cloud_headers())
            result, milliseconds = post_json(
                url + "/city/report", telemetry, timeout=1, headers=cloud_headers()
            )
            assert milliseconds < 1000
            durations.append(milliseconds)
            responses.append(digest(result))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
    assert len(set(responses)) == 1
    assert digest(state.city_history(check_run)) == saved
    result = {
        "status": "passed",
        "source_hash": IMPLEMENTATION_HASH,
        "vehicles_per_report": len(telemetry["vehicles"]),
        "requests": 5,
        "report_http_ms": durations,
        "deadline_seconds": 1,
        "response_sha256": responses[0],
        "native_history_unchanged": True,
        "diagnostic_run_id": probe,
        "scope": "Additional authenticated localhost service using the actual indexed research database and archived native766-car input. No SUMO engine is started, no traffic outcomes are counted, and the normal application's in-memory planner is untouched.",
    }
    atomic_json(OUT / "cloud-indexed-http-load.json", result)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
