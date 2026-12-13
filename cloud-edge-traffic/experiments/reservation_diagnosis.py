"""Measure the previous frozen run's actual commands and physical lease lifetimes."""

import json
from collections import Counter
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/reservation-improvement"
BASELINE = "20261207-173314-reservation-964500"


def main():
    folder = ROOT / "results" / BASELINE
    counts, reasons, caps = Counter(), Counter(), Counter()
    far_examples = []
    for line in (folder / "commands.ndjson").open(encoding="utf-8"):
        row = json.loads(line)
        counts["saved_command_updates"] += 1
        reasons[row["reason"]] += 1
        if row["distance"] > 100 and row["action"] != "ENTER":
            counts["far_non_enter_updates"] += 1
            caps[str(row["speed_ceiling_mps"])] += 1
            if len(far_examples) < 3:
                far_examples.append(row)
    durations, grant_durations = [], []
    active = {}
    changes_seen = set()
    for line in (folder / "events.ndjson").open(encoding="utf-8"):
        row = json.loads(line)
        for change in row.get("decision", {}).get("changes", []):
            key = change["ticket_id"], change["event"], change["time"]
            if key in changes_seen:
                continue
            changes_seen.add(key)
            if change["event"] == "reservation_granted":
                grant_durations.append((change["original_end_ms"] - change["slot_start_ms"]) / 1000)
            if change["event"] == "reservation_committed":
                active[change["ticket_id"]] = change["time"]
            if change["event"] == "reservation_cleared" and change["ticket_id"] in active:
                durations.append(change["time"] - active.pop(change["ticket_id"]))
    result = {
        "baseline_run": BASELINE,
        "source_hash": json.loads((folder / "summary.json").read_text(encoding="utf-8"))[
            "implementation_hash"
        ],
        "counts": dict(counts),
        "far_speed_caps": dict(caps),
        "reason_updates": dict(reasons),
        "far_examples": far_examples,
        "granted_estimate_median_seconds": median(grant_durations),
        "observed_lease_count": len(durations),
        "physical_lease_median_seconds": median(durations),
        "scope": "Saved command updates are change/refresh samples, not time integrals. Lease lifetime is commit to physical tail clear.",
    }
    OUT.mkdir(exist_ok=True)
    (OUT / "bottleneck-evidence.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            {k: v for k, v in result.items() if k not in ("far_examples", "reason_updates")},
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
