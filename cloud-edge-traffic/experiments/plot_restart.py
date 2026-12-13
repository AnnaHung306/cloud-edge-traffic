"""Plot saved SUMO speed and an actual one-second restart after a HOLD -> CROSS."""

import argparse
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties

ROOT = Path(__file__).resolve().parents[1]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("run_id")
    a = p.parse_args()
    folder = ROOT / "results" / a.run_id
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    departed = {
        v.get("id"): float(v.get("depart")) for v in ET.parse(folder / "tripinfo.xml").getroot()
    }
    candidates = [
        x
        for x in summary["restart_samples"]
        if x["time"] - departed[x["vehicle_id"]] > 30 and x["before"] < 0.1
    ]
    ids = {x["vehicle_id"] for x in candidates}
    commands = {}
    for line in (folder / "commands.ndjson").open(encoding="utf-8"):
        cmd = json.loads(line)
        if cmd["vehicle_id"] in ids:
            commands[(cmd["vehicle_id"], cmd["issued_at"])] = cmd
    restart = next(
        x
        for x in candidates
        if commands.get((x["vehicle_id"], x["time"] - 1), {}).get("action") == "CROSS"
        and commands.get((x["vehicle_id"], x["time"] - 2), {}).get("action") == "HOLD"
    )
    vid, t = restart["vehicle_id"], restart["time"]
    command = commands[(vid, t - 1)]
    points = []
    for line in (folder / "frames.ndjson").open(encoding="utf-8"):
        d = json.loads(line)
        if not t - 25 <= d["time"] <= t + 30:
            continue
        car = next((v for v in d["vehicles"] if v["id"] == vid), None)
        if car:
            points.append((d["time"], car["speed"]))
    assert restart["after"] <= restart["before"] + 1.8 + 0.001
    font = FontProperties(fname="C:/Windows/Fonts/msjh.ttc")
    fig, ax = plt.subplots(figsize=(10, 4.8), layout="constrained")
    fig.patch.set_facecolor("#f6f9fc")
    ax.set_facecolor("#f6f9fc")
    ax.plot(
        [x[0] for x in points],
        [x[1] * 3.6 for x in points],
        "-o",
        color="#128a84",
        lw=2.4,
        ms=5,
        label="SUMO saved speed (5 s)",
    )
    ax.axvline(t - 1, color="#e79a35", ls="--", lw=1.4)
    ax.scatter([t], [restart["after"] * 3.6], s=65, color="#e79a35", zorder=4, label="1 s restart check")
    ax.annotate(
        f"{t - 1:g} 秒：路側改為通行\n{t:g} 秒：車速 {restart['after'] * 3.6:g} km/hr",
        xy=(t, restart["after"] * 3.6),
        xytext=(t + 6, 18.0),
        fontproperties=font,
        fontsize=11,
        arrowprops={"arrowstyle": "->", "color": "#334f61"},
    )
    ax.set_title("道路上停等與重新起步｜" + vid, fontproperties=font, fontsize=17, pad=16)
    ax.set_xlabel("模擬時間（秒）", fontproperties=font, fontsize=12)
    ax.set_ylabel("車速（km/hr）", fontproperties=font, fontsize=12)
    ax.set_ylim(-1.44, 54)
    ax.set_xlim(t - 25, t + 30)
    ax.grid(alpha=0.18)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(loc="upper left", frameon=False, fontsize=10)
    target = ROOT / "results/realism-browser/stop-restart.png"
    fig.savefig(target, dpi=170)
    plt.close(fig)
    target.with_suffix(".json").write_text(
        json.dumps(
            {
                "run_id": a.run_id,
                "vehicle": vid,
                "frame_interval_seconds": 5,
                "points": points,
                "restart": restart,
                "command": command,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print("Saved " + str(target))


if __name__ == "__main__":
    main()
