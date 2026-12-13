"""Linux container worker: authenticated pulls, CPU timing and durable result delivery."""

import json
import os
import resource
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path

from services.compute.tasks import execute


def post(base, path, body, key):
    request = urllib.request.Request(
        base + path,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + key},
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.load(response)


def main():
    base, key = os.environ["CONTROL_URL"].rstrip("/"), os.environ["WORKER_API_KEY"]
    worker_id = socket.gethostname() + ":" + str(os.getpid())
    quota = Path("/sys/fs/cgroup/cpu.max").read_text().strip().split()
    metadata = {
        "cpu_quota_vcpu": float(quota[0]) / float(quota[1]) if quota[0] != "max" else None,
        "platform": "linux-container",
        "worker_id": worker_id,
    }
    print("Worker started " + worker_id, flush=True)
    while True:
        try:
            claim = post(
                base, "/compute/claim", {"worker_id": worker_id, "metadata": metadata}, key
            )["job"]
        except (OSError, urllib.error.URLError) as exc:
            print("Control connection unavailable: " + str(exc), flush=True)
            time.sleep(1)
            continue
        if claim is None:
            time.sleep(0.1)
            continue
        wall, cpu = time.perf_counter(), time.process_time()
        result, error = None, None
        try:
            result = execute(claim["task"], claim["input"])
        except Exception as exc:  # noqa: BLE001 - task failure is stored, not replaced.
            error = repr(exc)
        metrics = {
            "compute_seconds": time.perf_counter() - wall,
            "cpu_seconds": time.process_time() - cpu,
            "peak_rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
            **metadata,
        }
        completion = {
            "job_id": claim["job_id"],
            "lease_token": claim["lease_token"],
            "result": result,
            "error": error,
            "metrics": metrics,
        }
        while True:
            try:
                post(base, "/compute/complete", completion, key)
                print("Completed " + claim["job_id"], flush=True)
                break
            except urllib.error.HTTPError as exc:
                if exc.code == 409:
                    print("Lease rejected for " + claim["job_id"], flush=True)
                    break
                raise
            except OSError:
                if time.perf_counter() - wall >= claim["lease_seconds"]:
                    print("Completion delivery exceeded lease for " + claim["job_id"], flush=True)
                    break
                time.sleep(0.2)


if __name__ == "__main__":
    main()
