from __future__ import annotations

import argparse
import json
import random
import time
import urllib.error
import urllib.request
import uuid

MOVEMENTS = ["N_S", "S_N", "E_W", "W_E", "N_E", "E_S", "S_W", "W_N"]


def post_json(url: str, value: dict[str, object]) -> tuple[int, dict[str, object]]:
    request = urllib.request.Request(
        url,
        data=json.dumps(value).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--edge-url", default="http://127.0.0.1:8101")
    parser.add_argument("--intersection-id", default="TW-TPE-001")
    parser.add_argument("--vehicles", type=int, default=30)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--interval", type=float, default=0.05)
    args = parser.parse_args()
    random.seed(args.seed)
    accepted = 0
    rejected = 0
    waits = []
    for index in range(args.vehicles):
        now_ms = int(time.time() * 1000)
        earliest = now_ms + random.randint(500, 2500)
        payload = {
            "message_id": str(uuid.uuid4()),
            "vehicle_id": f"sim-{index:05d}",
            "intersection_id": args.intersection_id,
            "movement": random.choice(MOVEMENTS),
            "earliest_arrival_ms": earliest,
            "latest_arrival_ms": earliest + 12000,
            "duration_ms": random.randint(800, 1400),
            "priority": 30 if index % 12 == 0 else 10,
            "created_at_ms": now_ms,
        }
        status, decision = post_json(f"{args.edge_url.rstrip('/')}/reserve", payload)
        if status == 200:
            accepted += 1
            waits.append(int(decision["start_ms"]) - earliest)
        else:
            rejected += 1
        time.sleep(args.interval)
    print(
        json.dumps(
            {
                "vehicles": args.vehicles,
                "accepted": accepted,
                "rejected": rejected,
                "mean_scheduled_wait_ms": round(sum(waits) / len(waits), 2) if waits else None,
                "max_scheduled_wait_ms": max(waits) if waits else None,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
