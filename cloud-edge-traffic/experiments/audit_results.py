"""Read saved SUMO evidence and prove the acceptance matrix, not just API status."""

import hashlib
import json
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    matrix = json.loads((ROOT / "results" / "stage2-matrix.json").read_text(encoding="utf-8"))
    assert len(matrix) == 11, "expected 9 paired comparisons + high load + outage"
    by_seed = {}
    trajectories = {}
    rows = []
    for r in matrix:
        folder = ROOT / "results" / r["run_id"]
        net = ET.parse(folder / "network.net.xml").getroot()
        assert len(net.findall("tlLogic")) == 4
        vehicles = ET.parse(folder / "demand.rou.xml").getroot().findall("vehicle")
        assert len(vehicles) == r["vehicles"]
        trips = ET.parse(folder / "tripinfo.xml").getroot().findall("tripinfo")
        completed = [v for v in trips if float(v.get("arrival", "-1")) >= 0]
        assert len(completed) == r["completed"]
        assert r["completed"] + r["unfinished"] + r["not_inserted"] == r["vehicles"]
        assert r["colliding_vehicle_events"] == 0 and r["teleports"] == 0
        assert all(
            r["peak_rss_mb"].get(j, 0) > 10 for j in ("cloud", "J1", "J2", "J3", "J4", "sumo")
        )
        events = [
            json.loads(line)
            for line in (folder / "events.ndjson").read_text(encoding="utf-8").splitlines()
        ]
        reports = [e for e in events if "intersection_id" in e]
        assert {e["intersection_id"] for e in reports} == {"J1", "J2", "J3", "J4"}
        sources = {e["decision"]["source"] for e in reports}
        assert ("city-cloud-pressure" in sources) == (r["mode"] == "cloud")
        if r["mode"] == "cloud":
            assert any(
                option.get("downstream_queue", 0) > 0
                for event in reports
                for option in event["decision"].get("options", [])
            ), "cloud must consume real downstream queue reports"
        if r["outage"]:
            fault = [e for e in events if e.get("event")]
            assert [(e["time"], e["event"]) for e in fault] == [
                (120, "cloud_stopped"),
                (180, "cloud_restarted"),
            ]
            assert all(
                e["decision"]["source"] == "edge-safe-degraded"
                for e in reports
                if 120 <= e["simulation_time"] < 180
            )
            assert all(
                e["decision"]["source"] == "city-cloud-pressure"
                for e in reports
                if e["simulation_time"] >= 180
            )
            frames = [
                json.loads(line)
                for line in (folder / "frames.ndjson").read_text(encoding="utf-8").splitlines()
            ]
            during = next(f for f in frames if f["time"] == 150)
            restored = next(f for f in frames if f["time"] == 185)
            assert "cloud" not in during["resources"]
            assert restored["resources"]["cloud"]["pid"] != r["resources_start"]["cloud"]["pid"]
        if r["vehicles"] == 1000 and not r["outage"]:
            key = r["seed"]
            checksum = hashlib.sha256((folder / "demand.rou.xml").read_bytes()).hexdigest()
            by_seed.setdefault(key, []).append(checksum)
            trajectories[(key, r["mode"])] = {
                (e["simulation_time"], e["intersection_id"]): (e["phase"], e["stage"])
                for e in reports
            }
        rows.append(
            {
                "run_id": r["run_id"],
                "physical_vehicles": r["vehicles"],
                "completed": r["completed"],
                "peak_active": r["peak_active"],
                "mode": r["mode"],
                "seed": r["seed"],
                "fault": r["outage"],
                "mean_wait_seconds": r["mean_wait_seconds"],
                "api_p95_ms": r["api_p95_ms"],
            }
        )
    assert all(len(v) == 3 and len(set(v)) == 1 for v in by_seed.values())
    phase_differences = {}
    for seed in by_seed:
        local, cloud = trajectories[(seed, "local")], trajectories[(seed, "cloud")]
        phase_differences[seed] = sum(
            local[key] != cloud[key] for key in local.keys() & cloud.keys()
        )
        assert phase_differences[seed] > 0, "cloud must affect physical signal states"
    report = {
        "matrix_runs": len(matrix),
        "paired_seeds": sorted(by_seed),
        "identical_demand_verified": True,
        "real_four_tls_verified": True,
        "sumo_tripinfo_verified": True,
        "fault_process_pid_change_verified": True,
        "cloud_changed_physical_signals": phase_differences,
        "rows": rows,
    }
    (ROOT / "results" / "acceptance-audit.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
