"""Observed queues, spillback, physical stops and native emission integrals."""

import json
from bisect import bisect_right
from collections import Counter, defaultdict
from itertools import pairwise

from simulation.city.demand_profiles import schedule
from simulation.city.metrics import percentile


class FlowMetrics:
    def __init__(self, folder, meta, config):
        self.meta, self.config = meta, config
        self.stopped = Counter()
        self.stop_count = Counter()
        self.last_speed = {}
        self.fuel_mg = self.co2_mg = 0
        self.queued_seconds = self.spillback_seconds = 0
        self.max_queue = self.max_pending = self.peak_active = 0
        self.spillback_corridors = Counter()
        self.examples = []
        self.mode_seconds = Counter()
        self.latest = {}
        self.file = (folder / "flow-series.ndjson").open("w", encoding="utf-8")
        self.periods = schedule(config.get("demand_profile", "legacy"), config["demand_seconds"])
        self.departures = []

    def update(self, now, obs, departed, arrived, operating_mode, service_metrics):
        if not self.departures:
            self.departures = sorted(t["requested_departure"] for t in self.assignments)
        cars = {v: c for v, c in obs.current.items() if v.startswith("v")}
        queued = 0
        by_edge = defaultdict(list)
        fuel = co2 = 0
        for vid, car in cars.items():
            stopped = car["speed"] <= 0.1
            queued += stopped
            self.stopped[vid] += 0.5 * stopped
            self.stop_count[vid] += int(stopped and self.last_speed.get(vid, 0) > 0.1)
            self.last_speed[vid] = car["speed"]
            fuel += car["fuel_mg_s"] * 0.5
            co2 += car["co2_mg_s"] * 0.5
            if car["speed"] < 0.5:
                by_edge[car["edge"]].append((car["position_on_lane"], car["length"]))
        self.fuel_mg += fuel
        self.co2_mg += co2
        self.queued_seconds += queued * 0.5
        self.peak_active = max(self.peak_active, len(cars))
        self.max_queue = max(self.max_queue, queued)
        pending = self.config["vehicles"] - departed
        self.max_pending = max(self.max_pending, pending)
        spillbacks = []
        queue_spans = []
        for corridor in self.meta["corridors"]:
            a, b = corridor["source"], corridor["target"]
            if a not in self.meta["junctions"] or b not in self.meta["junctions"]:
                continue
            positions, offset = [], 0
            for edge in corridor["edges"]:
                positions.extend(offset + pos for pos, _ in by_edge.get(edge, []))
                offset += self.meta["edge_model"][edge]["length"]
            if not positions:
                continue
            positions.sort()
            span = offset - positions[0]
            queue_spans.append(span)
            # A continuous stopped chain fills the road between two real junctions.
            if (
                positions[0] <= 20
                and positions[-1] >= offset - 35
                and all(y - x <= 30 for x, y in pairwise(positions))
            ):
                name = a + ">" + b
                self.spillback_corridors[name] += 0.5
                spillbacks.append(name)
                if len(self.examples) < 40 and (
                    not self.examples or now - self.examples[-1]["time"] >= 5
                ):
                    self.examples.append(
                        {
                            "time": now,
                            "corridor": name,
                            "queue_span_m": round(span, 2),
                            "road_length_m": round(offset, 2),
                            "stopped_cars": len(positions),
                            "tail_from_upstream_m": round(positions[0], 2),
                        }
                    )
        self.spillback_seconds += 0.5 * bool(spillbacks)
        self.mode_seconds[operating_mode] += 0.5
        requested = bisect_right(self.departures, now)
        row = {
            "time": now,
            "requested": requested,
            "departed": departed,
            "arrived": arrived,
            "active": len(cars),
            "due_not_inserted": requested - departed,
            "future_demand": self.config["vehicles"] - requested,
            "stopped": queued,
            "physical_stopped_vehicle_seconds": self.queued_seconds,
            "spillback_corridors": spillbacks,
            "max_stopped_tail_span_m": round(max(queue_spans, default=0), 2),
            "operating_mode": operating_mode,
            "controller_batches": service_metrics["controller_batches"],
            "idle_control_skips": service_metrics["idle_control_skips"],
            "controller_cpu_seconds": round(
                service_metrics["controller_cpu_microseconds"] / 1e6, 6
            ),
            "fuel_g": round(self.fuel_mg / 1000, 4),
            "co2_g": round(self.co2_mg / 1000, 4),
        }
        self.latest = row
        self.file.write(json.dumps(row, separators=(",", ":")) + "\n")

    def finish(self, trips, now, controller_cpu_us):
        native = {t.get("id"): t for t in trips}
        total_elapsed, completed_stops, completed_elapsed = [], [], []
        for plan in self.assignments:
            row = native.get(plan["vehicle_id"])
            arrival = float(row.get("arrival", -1)) if row is not None else -1
            elapsed = max(0, (arrival if arrival >= 0 else now) - plan["requested_departure"])
            total_elapsed.append(elapsed)
            if arrival >= 0:
                completed_stops.append(self.stopped[plan["vehicle_id"]])
                completed_elapsed.append(elapsed)
        emissions = [t.find("emissions") for t in trips]
        assert all(e is not None for e in emissions), "Native emissions device output missing"
        fuel_mg = sum(float(e.get("fuel_abs")) for e in emissions)
        co2_mg = sum(float(e.get("CO2_abs")) for e in emissions)
        result = {
            "definition": "physical stopped seconds includes artificial reservation stops; future demand excluded from insertion backlog",
            "physical_stopped_vehicle_seconds": round(sum(self.stopped.values()), 3),
            "completed_mean_physical_stop_seconds": round(
                sum(completed_stops) / len(completed_stops), 3
            )
            if completed_stops
            else None,
            "completed_p95_physical_stop_seconds": percentile(completed_stops, 0.95),
            "completed_mean_requested_trip_seconds": round(
                sum(completed_elapsed) / len(completed_elapsed), 3
            )
            if completed_elapsed
            else None,
            "restricted_mean_requested_elapsed_seconds": round(
                sum(total_elapsed) / len(total_elapsed), 3
            ),
            "stop_episodes": sum(self.stop_count.values()),
            "peak_stopped": self.max_queue,
            "spillback_seconds": self.spillback_seconds,
            "spillback_corridor_seconds": dict(self.spillback_corridors),
            "spillback_examples": self.examples,
            "mode_seconds": dict(self.mode_seconds),
            "modeled_fuel_g": round(fuel_mg / 1000, 3),
            "modeled_co2_g": round(co2_mg / 1000, 3),
            "emission_model": "HBEFA3/PC_G_EU4; native tripinfo device totals, including unfinished inserted vehicles",
            "sampled_fuel_g": round(self.fuel_mg / 1000, 3),
            "sampled_co2_g": round(self.co2_mg / 1000, 3),
            "controller_cpu_seconds": round(controller_cpu_us / 1e6, 6),
            "periods": self.periods,
            "observed_final": self.latest,
        }
        self.file.close()
        return result
