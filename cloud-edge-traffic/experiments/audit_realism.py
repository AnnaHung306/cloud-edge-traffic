"""Audit saved mixed-junction runs against their real SUMO network and event logs."""

import argparse
import json
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def audit(run_id, require_rescue=False):
    folder = ROOT / "results" / run_id
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    meta = json.loads((folder / "config.json").read_text(encoding="utf-8"))["scenario"]
    net = ET.parse(folder / "network.net.xml").getroot()
    assert meta["profiles"] == {"J1": 3, "J2": 2, "J3": 1, "J4": 3}
    counts = {}
    for j, n in meta["profiles"].items():
        approaches = [e for e in meta["edges"] if e["target"] == j]
        departures = [e for e in meta["edges"] if e["source"] == j]
        assert len(approaches) == len(departures) == 4
        for e in [*approaches, *departures]:
            lanes = net.find(f"edge[@id='{e['id']}']").findall("lane")
            assert len(lanes) == n, (j, e["id"], len(lanes))
        counts[j] = {"incoming_arms": 4, "outgoing_arms": 4, "lanes_each_direction": n}
    # Validate all 48 movements and each explicit lane permission from the generated network.
    links = [c for c in net.findall("connection") if c.get("tl")]
    rules = {(m["incoming"], m["outgoing"]): m for m in meta["movements"]}
    assert len(rules) == 48
    groups = {}
    for link in links:
        rule = rules[(link.get("from"), link.get("to"))]
        assert int(link.get("fromLane")) in rule["lanes"]
        assert link.get("dir") == rule["turn"]
        j = link.get("tl")
        x, y = meta["points"][j]
        a = meta["points"][rule["incoming"].split("_")[0]]
        dx, dy = a[0] - x, a[1] - y
        phase = (
            ((0 if abs(dx) > abs(dy) else 2) + (rule["turn"] == "l"))
            if meta["profiles"][j] == 3
            else (0 if dx < 0 else 1 if dx > 0 else 2 if dy < 0 else 3)
        )
        groups.setdefault((j, phase), []).append(int(link.get("linkIndex")))
    for (j, phase), indices in groups.items():
        node = net.find(f"junction[@id='{j}']")
        foes = {int(r.get("index")): r.get("foes")[::-1] for r in node.findall("request")}
        assert all(foes[a][b] == "0" for a in indices for b in indices if a != b), (j, phase)
    for key in (
        "colliding_vehicle_events",
        "teleports",
        "acceleration_violations",
        "illegal_lane_entries",
    ):
        assert summary[key] == 0, (key, summary[key])
    assert all(summary["turn_counts"].get(t, 0) > 0 for t in ("s", "l", "r"))
    assert all(summary["junction_entries"].get(j, 0) > 0 for j in meta["profiles"])
    assert (
        summary["completed"] + summary["unfinished"] + summary["not_inserted"]
        == summary["vehicles"]
    )
    observed = Counter()
    incident_events = []
    merge_starts = {}
    merge_durations = []
    detours = []
    peak_queues = Counter()
    last_stage = {}
    clear_transitions = Counter()
    for line in (folder / "events.ndjson").open(encoding="utf-8"):
        e = json.loads(line)
        if "incoming_queues" in e:
            peak_queues[e["intersection_id"]] = max(
                peak_queues[e["intersection_id"]], sum(e["incoming_queues"].values())
            )
            j = e["intersection_id"]
            if last_stage.get(j) == "all-red" and e["stage"] == "green":
                assert e["internal_vehicles"] == 0, (
                    "Conflicting direction opened before the box cleared"
                )
                clear_transitions[j] += 1
            last_stage[j] = e["stage"]
            if e["stage"] != "green":
                assert all(
                    cmd["action"] != "CROSS" for cmd in e["decision"].get("vehicle_commands", [])
                )
        if e.get("event"):
            observed[e["event"]] += 1
            if e["event"] == "merge_requested":
                merge_starts.setdefault(e["vehicle_id"], e["time"])
            elif e["event"] == "merge_completed":
                elapsed = e["time"] - merge_starts[e["vehicle_id"]]
                assert elapsed >= 3, "Merge must take physical time"
                merge_durations.append(elapsed)
            if e["event"] in (
                "rescue_requested",
                "tow_dispatched",
                "tow_on_scene",
                "incident_cleared",
            ):
                incident_events.append({"time": e["time"], "event": e["event"]})
            if e["event"] == "detour_applied":
                assert e["before"] != e["after"]
                assert "J1_M12" not in e["after"]
                detours.append(e["vehicle_id"])
    if require_rescue:
        assert [x["event"] for x in incident_events] == [
            "rescue_requested",
            "tow_dispatched",
            "tow_on_scene",
            "incident_cleared",
        ]
        assert summary["incident_summary"]["cleared"] == 1
        assert detours
        assert observed["merge_requested"] > 0
        assert observed["merge_completed"] > 0
    commands = Counter()
    for line in (folder / "commands.ndjson").open(encoding="utf-8"):
        cmd = json.loads(line)
        commands[cmd["action"]] += 1
        assert cmd["valid_until"] >= cmd["issued_at"]
        assert cmd["speed_ceiling_mps"] >= 0
        assert cmd["accel_limit_mps2"] == 1.8
        if cmd["action"] == "CROSS":
            assert cmd["permission"] == "protected_green"
    if summary["mode"] != "fixed":
        assert commands["HOLD"] > 0 and commands["CROSS"] > 0
    assert meta["lanechange_seconds"] == 3
    assert summary["lateral_samples"] and any(
        abs(x["lateral_speed"]) > 0 for x in summary["lateral_samples"]
    )
    assert (folder / "lanechanges.xml").is_file()
    departures = {
        v.get("id"): float(v.get("depart")) for v in ET.parse(folder / "tripinfo.xml").getroot()
    }
    road_restarts = [
        x for x in summary["restart_samples"] if x["time"] - departures[x["vehicle_id"]] > 30
    ]
    assert road_restarts, "No restart after a vehicle had already been on the road for 30 seconds"
    return {
        "run_id": run_id,
        "profiles": counts,
        "movement_rules": len(rules),
        "green_foes": 0,
        "turns": summary["turn_counts"],
        "peak_queue_by_junction": dict(peak_queues),
        "merge_seconds": merge_durations,
        "clearance_hold_steps": summary["clearance_hold_steps"],
        "verified_clear_transitions": dict(clear_transitions),
        "command_actions": dict(commands),
        "events": dict(observed),
        "rescue_timeline": incident_events,
        "completed": summary["completed"],
        "unfinished": summary["unfinished"],
        "not_inserted": summary["not_inserted"],
        "peak_active": summary["peak_active"],
        "restart_examples": road_restarts[:5],
        "acceleration_violations": 0,
        "illegal_lane_entries": 0,
        "collisions": 0,
        "teleports": 0,
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("runs", nargs="+")
    p.add_argument("--require-rescue", action="store_true")
    a = p.parse_args()
    reports = [audit(r, a.require_rescue) for r in a.runs]
    target = ROOT / "results" / "realism-audit.json"
    target.write_text(json.dumps(reports, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(reports, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
