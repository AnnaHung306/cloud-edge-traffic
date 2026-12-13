"""Figures from physical release/entry/tail-clear and native half-second motion records."""

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/autonomous-browser"
FONT = FontProperties(fname="C:/Windows/Fonts/msjh.ttc")


def events(rid):
    records = (
        json.loads(line)
        for line in (ROOT / "results" / rid / "events.ndjson").open(encoding="utf-8")
    )
    return [record for record in records if "event" in record]


def timelines():
    probes = json.loads((ROOT / "results/autonomous-probes.json").read_text(encoding="utf-8"))
    fig, axes = plt.subplots(2, 1, figsize=(11, 7), layout="constrained")
    for ax, summary, title in zip(
        axes, probes, ("相容右轉：不同車輛的預約與實際占用可重疊", "交叉直行：相交路徑逐車錯開")
    ):
        records = {}
        for e in events(summary["run_id"]):
            if e.get("intersection_id") != "J1":
                continue
            if e["event"] == "physical_release":
                records[e["ticket_id"]] = {"vehicle": e["vehicle_id"], "start": e["time"]}
            elif e["event"] == "reserved_entry":
                records[e["ticket_id"]]["entry"] = e["time"]
            elif e["event"] == "physical_tail_cleared":
                records[e["ticket_id"]]["end"] = e["time"]
        for i, r in enumerate(records.values()):
            ax.barh(
                i,
                r["end"] - r["start"],
                left=r["start"],
                height=0.58,
                color="#148b87" if i % 2 == 0 else "#c88932",
            )
            ax.plot(r["entry"], i, "o", color="#163b56", ms=5)
        ax.set_yticks(range(len(records)), [r["vehicle"] for r in records.values()])
        ax.invert_yaxis()
        ax.set_title(title, fontproperties=FONT, fontsize=14)
        ax.set_xlabel("模擬時間（秒）；長條：授權至車尾清空，圓點：實際進入", fontproperties=FONT)
        ax.grid(axis="x", alpha=0.2)
        ax.spines[["top", "right"]].set_visible(False)
    fig.savefig(OUT / "physical-timelines.png", dpi=160)
    plt.close(fig)


def speed():
    report = json.loads((OUT / "verification.json").read_text(encoding="utf-8"))
    rid = report["run_id"]
    ev = events(rid)
    motion = {}
    for line in (ROOT / "results" / rid / "motion.ndjson").open(encoding="utf-8"):
        m = json.loads(line)
        motion.setdefault(m["vehicle_id"], {})[m["time"]] = m
    chosen = None
    for e in ev:
        if e["event"] == "physical_release" and e["vehicle_id"] in motion:
            row = motion[e["vehicle_id"]].get(e["time"])
            after = motion[e["vehicle_id"]].get(e["time"] + 0.5)
            if row and after and row["speed"] < 0.1 and after["speed"] > 0.1:
                chosen = e
                break
    assert chosen, "No stopped launch found in sampled native motion"
    vid, t = chosen["vehicle_id"], chosen["time"]
    points = [m for time, m in motion[vid].items() if t - 5 <= time <= t + 12]
    commands = []
    for line in (ROOT / "results" / rid / "commands.ndjson").open(encoding="utf-8"):
        c = json.loads(line)
        if c["vehicle_id"] == vid and t - 5 <= c["issued_at"] <= t + 12:
            commands.append(c)
    entry = next(
        e for e in ev if e["event"] == "reserved_entry" and e["ticket_id"] == chosen["ticket_id"]
    )
    fig, ax = plt.subplots(figsize=(11, 4.5), layout="constrained")
    ax.plot(
        [p["time"] for p in points],
        [p["speed"] * 3.6 for p in points],
        color="#148b87",
        lw=2.4,
        label="Actual SUMO speed (0.5 s)",
    )
    ax.plot(
        [c["issued_at"] for c in commands],
        [c["speed_ceiling_mps"] * 3.6 for c in commands],
        "--",
        color="#c88932",
        label="Requested speed",
    )
    ax.axvline(t, color="#64788a", ls=":", label="Reservation release")
    ax.axvline(entry["time"], color="#173b55", ls="--", label="Actual junction entry")
    ax.set_title("逐車預約：停等後依加速度起步｜" + vid, fontproperties=FONT, fontsize=15)
    ax.set_xlabel("模擬時間（秒）", fontproperties=FONT)
    ax.set_ylabel("速度（km/hr）", fontproperties=FONT)
    ax.grid(alpha=0.2)
    ax.legend(frameon=False, fontsize=9)
    ax.spines[["top", "right"]].set_visible(False)
    fig.savefig(OUT / "reserved-launch.png", dpi=160)
    plt.close(fig)
    (OUT / "reserved-launch.json").write_text(
        json.dumps(
            {
                "run_id": rid,
                "vehicle_id": vid,
                "release": t,
                "entry_target": entry["entry_target_ms"] / 1000,
                "actual_entry": entry["time"],
                "motion": points,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    timelines()
    speed()
    print("Created physical-timelines.png and reserved-launch.png from raw records")
