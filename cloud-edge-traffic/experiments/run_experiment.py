from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.edge.scheduler import IntersectionScheduler
from shared.protocol import ReservationRequest

MOVEMENTS = ["N_S", "S_N", "E_W", "W_E", "N_E", "E_S", "S_W", "W_N"]


@dataclass(frozen=True)
class Vehicle:
    vehicle_id: str
    arrival_ms: int
    movement: str
    duration_ms: int


def percentile(values: list[int], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round((len(ordered) - 1) * p)))
    return float(ordered[index])


def generate_traffic(count: int, seed: int, mean_headway_ms: int = 650) -> list[Vehicle]:
    rng = random.Random(seed)
    now = 0
    vehicles = []
    for index in range(count):
        now += max(50, int(rng.expovariate(1 / mean_headway_ms)))
        vehicles.append(
            Vehicle(
                f"v-{index:05d}",
                now,
                rng.choice(MOVEMENTS),
                rng.randint(800, 1400),
            )
        )
    return vehicles


def run_reservation(
    vehicles: list[Vehicle], network_delay_ms: int, packet_loss: float, seed: int
) -> dict[str, object]:
    scheduler = IntersectionScheduler("I-001", safety_buffer_ms=200, slot_step_ms=50)
    rng = random.Random(seed + 1000)
    waits: list[int] = []
    rejected = 0
    for index, vehicle in enumerate(vehicles):
        if rng.random() < packet_loss:
            rejected += 1
            continue
        observed_arrival = vehicle.arrival_ms + network_delay_ms
        request = ReservationRequest(
            message_id=f"m-{index}",
            vehicle_id=vehicle.vehicle_id,
            intersection_id="I-001",
            movement=vehicle.movement,
            earliest_arrival_ms=observed_arrival,
            latest_arrival_ms=observed_arrival + 20000,
            duration_ms=vehicle.duration_ms,
        )
        decision = scheduler.reserve(request, observed_arrival, "experiment")
        if decision.accepted and decision.start_ms is not None:
            waits.append(decision.start_ms - vehicle.arrival_ms)
        else:
            rejected += 1
    return summarize("reservation", waits, len(vehicles), rejected)


def run_fixed_signal(vehicles: list[Vehicle], cycle_ms: int = 60000) -> dict[str, object]:
    waits = []
    for vehicle in vehicles:
        phase = (vehicle.arrival_ms // (cycle_ms // 4)) % 4
        desired_phase = {"N_S": 0, "S_N": 0, "E_W": 1, "W_E": 1}.get(vehicle.movement, 2)
        if phase == desired_phase:
            wait = 0
        else:
            phases_ahead = (desired_phase - phase) % 4
            wait = phases_ahead * (cycle_ms // 4) - vehicle.arrival_ms % (cycle_ms // 4)
        waits.append(wait)
    return summarize("fixed_signal", waits, len(vehicles), 0)


def summarize(name: str, waits: list[int], total: int, rejected: int) -> dict[str, object]:
    return {
        "method": name,
        "vehicles": total,
        "completed": len(waits),
        "rejected_or_lost": rejected,
        "mean_wait_ms": round(statistics.fmean(waits), 2) if waits else 0,
        "median_wait_ms": round(statistics.median(waits), 2) if waits else 0,
        "p95_wait_ms": percentile(waits, 0.95),
        "max_wait_ms": max(waits, default=0),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--vehicles", type=int, default=300)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--network-delay-ms", type=int, default=20)
    parser.add_argument("--packet-loss", type=float, default=0.0)
    parser.add_argument("--output")
    args = parser.parse_args()
    traffic = generate_traffic(args.vehicles, args.seed)
    result = {
        "experiment": {
            "seed": args.seed,
            "vehicles": args.vehicles,
            "network_delay_ms": args.network_delay_ms,
            "packet_loss": args.packet_loss,
        },
        "results": [
            run_fixed_signal(traffic),
            run_reservation(traffic, args.network_delay_ms, args.packet_loss, args.seed),
        ],
    }
    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    print(rendered)
    if args.output:
        Path(args.output).write_text(rendered + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
