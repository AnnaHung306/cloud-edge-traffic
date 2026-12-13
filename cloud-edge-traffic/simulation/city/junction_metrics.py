"""Native half-second approach episodes, common to all three control methods."""

import json
from collections import defaultdict

from simulation.city.metrics import percentile


class JunctionMetrics:
    def __init__(self, folder, meta):
        self.meta, self.active = meta, {}
        self.rows = defaultdict(list)
        self.file = (folder / "junction-episodes.ndjson").open("w", encoding="utf-8")
        self.incoming = {
            e["id"]: e["target"] for e in meta["edges"] if e["target"] in meta["junctions"]
        }

    def save(self, key, row, now, complete):
        row.update(end=now, completed=complete, elapsed_seconds=now - row["start"])
        self.file.write(json.dumps(row, separators=(",", ":")) + "\n")
        self.rows[row["profile"]].append(row)
        self.active.pop(key)

    def update(self, now, obs):
        cars = {v: c for v, c in obs.current.items() if v.startswith("v")}
        for key, episode in list(self.active.items()):
            car = cars.get(key[0])
            if car is None:
                self.save(key, episode, now, True)
                continue
            if (
                car["edge"] != episode["incoming"]
                and not car["edge"].startswith(":" + key[1] + "_")
                and (
                    car["edge"] != episode["outgoing"]
                    or car["position_on_lane"] >= car["length"] + 2.5
                )
            ):
                self.save(key, episode, now, True)
        for vid, car in cars.items():
            j = self.incoming.get(car["edge"])
            if j is None or car["route_index"] + 1 >= len(car["route"]):
                continue
            key = vid, j
            if key not in self.active:
                self.active[key] = {
                    "vehicle_id": vid,
                    "junction": j,
                    "profile": str(self.meta["profiles"][j]),
                    "start": now,
                    "incoming": car["edge"],
                    "outgoing": car["route"][car["route_index"] + 1],
                    "stopped_seconds": 0,
                    "stop_events": 0,
                    "last_moving": False,
                }
            row = self.active[key]
            stopped = car["speed"] <= 0.1
            row["stopped_seconds"] += 0.5 * stopped
            row["stop_events"] += int(stopped and row["last_moving"])
            row["last_moving"] = not stopped

    def finish(self, now):
        for key, row in list(self.active.items()):
            self.save(key, row, now, False)
        self.file.close()
        result = {}
        for size in ("1", "2", "3"):
            rows = self.rows[size]
            done = [r for r in rows if r["completed"]]
            stops = [r["stopped_seconds"] for r in done]
            result[size] = {
                "observed_passes": len(rows),
                "completed_passes": len(done),
                "unfinished_approaches": len(rows) - len(done),
                "mean_approach_stop_seconds": round(sum(stops) / len(stops), 3) if stops else None,
                "p95_approach_stop_seconds": percentile(stops, 0.95) if stops else None,
                "stop_free_passes": sum(r["stop_events"] == 0 for r in done),
                "stop_events": sum(r["stop_events"] for r in rows),
                "total_approach_stop_vehicle_seconds": sum(r["stopped_seconds"] for r in rows),
            }
        return result
