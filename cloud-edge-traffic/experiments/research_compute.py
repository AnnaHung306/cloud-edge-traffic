"""Real planner/HTTP/queue measurements and CPU-capped 1/2/4-container experiments."""

import hashlib
import json
import os
import platform
import subprocess
import time
import urllib.request
import uuid
from pathlib import Path

from services.cloud.city import CityPlanner
from shared.http_client import post_json
from simulation.city.demand import requests

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/research"
COMPOSE = [
    "docker",
    "compose",
    "--env-file",
    str(ROOT / "work/research.env"),
    "-f",
    str(ROOT / "deploy/compose.research.yaml"),
    "-p",
    "flowlab-cloud-research",
]
CONTAINER = "http://127.0.0.1:8300"
HOST = "http://127.0.0.1:8000"


def credentials():
    return dict(
        line.split("=", 1)
        for line in (ROOT / "work/research.env").read_text().splitlines()
        if "=" in line
    )


def get(base, path, key):
    request = urllib.request.Request(base + path, headers={"Authorization": "Bearer " + key})
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)


def post(base, path, value, key):
    return post_json(base + path, value, timeout=40, headers={"Authorization": "Bearer " + key})[0]


def digest(result):
    return hashlib.sha256(
        json.dumps(result, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def command(args, env=None):
    return subprocess.check_output(args, cwd=ROOT, env=env, text=True, encoding="utf-8").strip()


def worker_containers():
    return command(COMPOSE + ["ps", "-q", "worker"]).splitlines()


def scale(workers, quota, key):
    start = time.perf_counter()
    env = {**os.environ, "WORKER_CPUS": str(quota)}
    subprocess.run(
        COMPOSE + ["up", "-d", "--no-build", "--no-deps", "--scale", f"worker={workers}", "worker"],
        cwd=ROOT,
        env=env,
        check=True,
        stdout=subprocess.DEVNULL,
    )
    ids = worker_containers()
    expected = {
        command(["docker", "inspect", "--format", "{{.Config.Hostname}}", cid]) + ":1"
        for cid in ids
    }
    deadline = time.monotonic() + 30
    while True:
        observed = get(CONTAINER, "/compute/status", key)["workers"]
        current = {w["worker_id"]: w for w in observed if w["worker_id"] in expected}
        if set(current) == expected:
            assert all(
                abs(w["metadata"]["cpu_quota_vcpu"] - quota) < 1e-6 for w in current.values()
            )
            return {
                "ready_seconds": time.perf_counter() - start,
                "container_ids": ids,
                "workers": current,
                "inspect": [
                    {
                        "id": r["Id"],
                        "image_id": r["Image"],
                        "cpu_limit_nanocpus": r["HostConfig"]["NanoCpus"],
                        "memory_limit_bytes": r["HostConfig"]["Memory"],
                    }
                    for r in json.loads(command(["docker", "inspect", *ids]))
                ],
            }
        assert time.monotonic() < deadline, "workers did not register"
        time.sleep(0.1)


def wait_jobs(job_ids, key):
    deadline = time.monotonic() + 180
    pending = set(job_ids)
    results = {}
    while pending:
        for job_id in list(pending):
            row = get(CONTAINER, "/compute/job?id=" + job_id, key)
            if row["status"] == "completed":
                results[job_id] = row
                pending.remove(job_id)
            elif row["status"] == "failed":
                raise RuntimeError(f"compute job failed: {row['error']}")
        assert time.monotonic() < deadline, "compute jobs timed out"
        if pending:
            time.sleep(0.02)
    return results


def payload(meta, n):
    config = {
        "vehicles": n,
        "seed": 90,
        "origin": "W1",
        "destination": "E2",
        "traffic_pattern": "mixed",
        "demand_seconds": 600,
    }
    return {
        "run_id": f"component-{n}",
        "edge_model": meta["edge_model"],
        "regions": meta["regions"],
        "coordination": "global",
        "trips": requests(meta, config),
    }


def result_record(row, expected):
    output_hash = digest(row["result"])
    assert output_hash == expected, "worker and direct planner differ"
    assert row["attempts"] == 1
    return {
        k: row[k]
        for k in ("job_id", "created", "started", "finished", "worker", "attempts", "metrics")
    } | {
        "output_hash": output_hash,
        "queue_seconds": row["started"] - row["created"],
        "server_end_to_end_seconds": row["finished"] - row["created"],
    }


def main():
    native = json.loads((OUT / "native.json").read_text(encoding="utf-8"))
    assert native["status"] == "complete", (
        "Run component performance after native experiments, without competing SUMO load"
    )
    keys = credentials()
    key = keys["CLOUD_API_KEY"]
    meta = json.loads((ROOT / "work/city-network/metadata.json").read_text(encoding="utf-8"))
    all_payloads = {n: payload(meta, n) for n in (200, 500, 1000, 2000)}
    expected = {n: digest(CityPlanner().initialise(body)) for n, body in all_payloads.items()}
    manifest = {
        "status": "running",
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "logical_cpus": os.cpu_count(),
            "location": "one laptop + Docker Desktop Linux VM; not remote cloud",
        },
        "payload_bytes": {n: len(json.dumps(b).encode()) for n, b in all_payloads.items()},
        "component": [],
        "scaling": [],
        "errors": [],
    }
    output = OUT / "compute.json"

    def save():
        encoded = json.dumps(manifest, ensure_ascii=False, indent=2)
        assert all(secret not in encoded for secret in keys.values()), (
            "A local credential entered the report"
        )
        output.write_text(encoded, encoding="utf-8")

    save()
    for n, body in all_payloads.items():
        (OUT / f"planning-input-{n}.json").write_text(
            json.dumps(body, ensure_ascii=False), encoding="utf-8"
        )
    # Warm all methods before measuring steady operation. Startup/scaling is recorded separately.
    scale(1, 1, key)
    manifest["environment"]["worker_python"] = command(
        ["docker", "exec", worker_containers()[0], "python", "-c", "import sys; print(sys.version)"]
    )
    for n, body in all_payloads.items():
        CityPlanner().initialise(body)
        post(HOST, "/city/plan", body, key)
        warm = "warm-" + uuid.uuid4().hex
        post(
            CONTAINER,
            "/compute/jobs",
            {"job_id": warm, "task": "initial_route_plan", "input": body},
            key,
        )
        wait_jobs([warm], key)
        for repeat in range(5):
            methods = ["direct", "host-http", "container-worker"]
            methods = methods[repeat % 3 :] + methods[: repeat % 3]
            for method in methods:
                start = time.perf_counter()
                cpu = time.process_time()
                if method == "direct":
                    result = CityPlanner().initialise(body)
                    details = {}
                elif method == "host-http":
                    result = post(HOST, "/city/plan", body, key)
                    details = {}
                else:
                    job_id = "component-" + uuid.uuid4().hex
                    post(
                        CONTAINER,
                        "/compute/jobs",
                        {"job_id": job_id, "task": "initial_route_plan", "input": body},
                        key,
                    )
                    job = wait_jobs([job_id], key)[job_id]
                    result = job["result"]
                    details = result_record(job, expected[n])
                elapsed = time.perf_counter() - start
                assert digest(result) == expected[n]
                manifest["component"].append(
                    {
                        "trips": n,
                        "repeat": repeat,
                        "method": method,
                        "seconds": elapsed,
                        "client_cpu_seconds": time.process_time() - cpu,
                        **details,
                    }
                )
                save()
        print(f"Component {n} trips complete", flush=True)
    selected = next(
        r
        for r in native["runs"]
        if r["group"] == "q1"
        and r["config"]["seed"] == 57
        and r["config"]["coordination"] == "global"
    )
    exchanges = [
        json.loads(line)
        for line in (ROOT / "results" / selected["run_id"] / "coordination.ndjson").open(
            encoding="utf-8"
        )
        if '"cloud_exchange"' in line
    ]
    initial = next(e["request"] for e in exchanges if e["endpoint"] == "plan")
    reports = [e["request"] for e in exchanges if e["endpoint"] == "report"]
    peak = max(range(len(reports)), key=lambda i: len(reports[i]["vehicles"]))
    replay = reports[max(0, min(peak, len(reports) - 5)) : max(0, min(peak, len(reports) - 5)) + 5]
    (OUT / "planning-replay.json").write_text(
        json.dumps({"initial": initial, "reports": replay}, ensure_ascii=False), encoding="utf-8"
    )
    manifest["update_replay"] = []
    expected_updates = []
    planner = CityPlanner()
    planner.initialise(initial)
    for body in replay:
        expected_updates.append(digest(planner.update(body)))
    for repeat in range(3):
        for method in ("direct-update", "host-http-update", "container-http-update"):
            planner = CityPlanner()
            if method == "direct-update":
                planner.initialise(initial)
            else:
                post(
                    HOST if method == "host-http-update" else CONTAINER, "/city/plan", initial, key
                )
            for index, body in enumerate(replay):
                started = time.perf_counter()
                result = (
                    planner.update(body)
                    if method == "direct-update"
                    else post(
                        HOST if method == "host-http-update" else CONTAINER,
                        "/city/report",
                        body,
                        key,
                    )
                )
                elapsed = time.perf_counter() - started
                assert digest(result) == expected_updates[index]
                manifest["update_replay"].append(
                    {
                        "method": method,
                        "repeat": repeat,
                        "snapshot": index,
                        "vehicles": len(body["vehicles"]),
                        "seconds": elapsed,
                        "output_hash": expected_updates[index],
                    }
                )
            save()
    print("Matched native snapshot replay across direct, host HTTP and container HTTP", flush=True)
    body = all_payloads[2000]
    # Same task/input and batch size for every condition. Distinguish more resources from more replicas.
    conditions = [
        ("fixed-total-worker-cpu", 1, 1),
        ("more-worker-cpu", 4, 1),
        ("fixed-total-worker-cpu", 2, 0.5),
        ("more-worker-cpu", 2, 1),
        ("fixed-total-worker-cpu", 4, 0.25),
    ]
    for family, workers, quota in conditions:
        deployment = scale(workers, quota, key)
        manifest.setdefault("deployments", []).append(
            {"family": family, "replicas": workers, "quota": quota, **deployment}
        )
        for repeat in range(3):
            ids = []
            start = time.perf_counter()
            for _ in range(12):
                job_id = "batch-" + uuid.uuid4().hex
                post(
                    CONTAINER,
                    "/compute/jobs",
                    {"job_id": job_id, "task": "initial_route_plan", "input": body},
                    key,
                )
                ids.append(job_id)
            submit_done = time.perf_counter()
            jobs = wait_jobs(ids, key)
            elapsed = time.perf_counter() - start
            records = [result_record(jobs[j], expected[2000]) for j in ids]
            used = {r["worker"] for r in records}
            assert used <= set(deployment["workers"])
            row = {
                "family": family,
                "replicas": workers,
                "per_worker_cpu_limit": quota,
                "total_worker_cpu_limit": workers * quota,
                "control_cpu_limit": 1,
                "trips_per_job": 2000,
                "jobs": 12,
                "repeat": repeat,
                "seconds": elapsed,
                "submission_seconds": submit_done - start,
                "jobs_per_second": 12 / elapsed,
                "worker_compute_cpu_seconds": sum(r["metrics"]["cpu_seconds"] for r in records),
                "worker_compute_wall_seconds": sum(
                    r["metrics"]["compute_seconds"] for r in records
                ),
                "queue_max_seconds": max(r["queue_seconds"] for r in records),
                "records": records,
                "used_workers": sorted(used),
                "worker_limit_vcpu_seconds": workers * quota * elapsed,
            }
            manifest["scaling"].append(row)
            save()
            print(
                f"{family} workers={workers} quota={quota} repeat={repeat}: {elapsed:.3f}s ({12 / elapsed:.2f} jobs/s)",
                flush=True,
            )
    scale(1, 1, key)
    manifest["status"] = "complete"
    manifest["all_output_hashes_match"] = True
    save()
    print("Measured kernel, HTTP, durable-worker queue and five CPU/replica conditions", flush=True)


if __name__ == "__main__":
    main()
