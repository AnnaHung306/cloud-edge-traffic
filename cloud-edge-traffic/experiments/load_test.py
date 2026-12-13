"""HTTP load is separate from physical vehicle concurrency. Run with SUMO idle."""

import argparse
import json
import math
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--requests", type=int, default=1000)
    parser.add_argument("--concurrency", type=int, nargs="+", default=[1, 8, 32])
    args = parser.parse_args()
    results = []
    for control in ("local", "cloud"):
        for concurrency in args.concurrency:
            run_id = f"api-load-{control}-{concurrency}-{time.time_ns()}"

            def one(i, run_id=run_id, control=control):
                j = i % 4 + 1
                value = {
                    "run_id": run_id,
                    "intersection_id": f"J{j}",
                    "simulation_time": 1,
                    "control": control,
                    "incoming_queues": {},
                    "options": [
                        {"phase": 0, "demand": 8, "downstream": []},
                        {"phase": 1, "demand": 4, "downstream": []},
                    ],
                }
                start = time.perf_counter()
                try:
                    req = urllib.request.Request(
                        f"http://127.0.0.1:{8100 + j}/traffic",
                        data=json.dumps(value).encode(),
                        headers={"Content-Type": "application/json"},
                    )
                    with urllib.request.urlopen(req, timeout=15) as response:
                        d = json.load(response)
                    return (time.perf_counter() - start) * 1000, d["source"], None
                except (OSError, ValueError) as exc:
                    return (time.perf_counter() - start) * 1000, None, str(exc)

            start = time.perf_counter()
            with ThreadPoolExecutor(max_workers=concurrency) as pool:
                records = list(pool.map(one, range(args.requests)))
            elapsed = time.perf_counter() - start
            values = sorted(r[0] for r in records)
            row = {
                "control": control,
                "concurrency": concurrency,
                "requests": args.requests,
                "seconds": round(elapsed, 3),
                "requests_per_second": round(args.requests / elapsed, 2),
                "p50_ms": round(values[math.ceil(len(values) * 0.5) - 1], 3),
                "p95_ms": round(values[math.ceil(len(values) * 0.95) - 1], 3),
                "p99_ms": round(values[math.ceil(len(values) * 0.99) - 1], 3),
                "transport_errors": sum(r[2] is not None for r in records),
                "degraded": sum(r[1] == "edge-safe-degraded" for r in records),
                "scope": "synthetic HTTP telemetry; not physical vehicles",
            }
            results.append(row)
            print(json.dumps(row), flush=True)
    (Path(__file__).resolve().parents[1] / "results" / "http-load.json").write_text(
        json.dumps(results, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
