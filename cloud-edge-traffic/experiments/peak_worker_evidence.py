"""Read the real local worker job and join its plan to the native SUMO route file."""

import hashlib
import json
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

from experiments.peak_storage import atomic_json

ROOT = Path(__file__).resolve().parents[1]


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def worker_plan_evidence(row, output_path=None):
    summary = row["summary"]
    assert summary["planner_location"] == "container"
    assert summary["cloud_url"] == "http://127.0.0.1:8300"
    settings = dict(
        line.split("=", 1)
        for line in (ROOT / "work/research.env").read_text(encoding="utf-8").splitlines()
        if "=" in line
    )
    job_id = "city-plan:" + row["run_id"]
    request = urllib.request.Request(
        summary["cloud_url"] + "/compute/job?" + urllib.parse.urlencode({"id": job_id}),
        headers={"Authorization": "Bearer " + settings["CLOUD_API_KEY"]},
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        job = json.load(response)
    assert job["status"] == "completed" and job["task"] == "initial_route_plan"
    assert job["worker"] == job["metrics"]["worker_id"]
    assert job["metrics"]["platform"] == "linux-container"
    folder = ROOT / "results" / row["run_id"]
    initial = json.loads((folder / "initial-plan.json").read_text(encoding="utf-8"))
    assert job["result"] == initial, "Worker output must become the native initial plan unchanged"
    routes = {
        v.get("id"): v.find("route").get("edges").split()
        for v in ET.parse(folder / "demand.rou.xml").getroot().findall("vehicle")
    }
    planned = {a["vehicle_id"]: a["route"] for a in initial["assignments"]}
    assert routes == planned and len(routes) == summary["vehicles"]
    result = {
        "run_id": row["run_id"],
        "endpoint": summary["cloud_url"] + "/compute/job",
        "job_id": job_id,
        "status": job["status"],
        "worker_id": job["worker"],
        "metrics": job["metrics"],
        "created": job["created"],
        "started": job["started"],
        "finished": job["finished"],
        "job_elapsed_seconds": job["finished"] - job["created"],
        "input_digest": job["digest"],
        "initial_plan_sha256": digest(initial),
        "native_route_map_sha256": digest(routes),
        "native_routes_verified": len(routes),
        "worker_output_equals_native_input": True,
        "scope": "Initial route allocation only; continuing city updates and simulation-loop CPU are measured separately",
    }
    target = ROOT / "results/peak/worker-native-plan.json" if output_path is None else output_path
    atomic_json(target, result)
    return result
