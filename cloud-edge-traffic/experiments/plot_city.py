"""Publication-style figures from native journeys and real saved frames."""

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/city-browser"
FONT = FontProperties(fname="C:/Windows/Fonts/msjh.ttc")
COLOURS = {"local": "#d59335", "regional": "#258d8d", "global": "#357caf"}
NAMES = {"local": "各口獨立", "regional": "區域協調", "global": "全域＋區域"}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def arrivals():
    cases = read(ROOT / "results/city-paired.json")
    series = {}
    for summary in cases:
        data = read(ROOT / "results" / summary["run_id"] / "journeys.json")
        series[summary["coordination"]] = {
            g["cohort"]: g["arrival_spread_seconds"] for g in data["cohorts"] if g["fully_observed"]
        }
    groups = sorted(set.intersection(*(set(s) for s in series.values())))
    fig, axes = plt.subplots(2, 1, figsize=(11, 8), layout="constrained")
    for name in ("local", "regional", "global"):
        axes[0].plot(
            range(len(groups)),
            [series[name][g] for g in groups],
            "o-",
            color=COLOURS[name],
            label=NAMES[name],
            lw=1.8,
        )
    axes[0].axhline(60, color="#b34f51", ls="--", label="60 秒研究目標")
    axes[0].set_xticks(range(len(groups)), groups)
    axes[0].set_ylabel("實際抵達差（秒）", fontproperties=FONT)
    axes[0].set_title(
        "80 車配對實驗：同 OD、同 30 秒出發批次（seed 57）", fontproperties=FONT, fontsize=14
    )
    axes[0].legend(prop=FONT, frameon=False, ncols=2)
    cohort = read(ROOT / "results/city-cohort.json")
    for i, summary in enumerate(cohort):
        data = read(ROOT / "results" / summary["run_id"] / "journeys.json")
        g = next(g for g in data["cohorts"] if g["demand"] == 12)
        value = g["arrival_spread_seconds"]
        name = summary["coordination"]
        axes[1].bar(i, value, width=0.45, color=COLOURS[name])
        axes[1].text(i, value + 3, f"{value:.1f} s", ha="center")
    axes[1].set_xticks(
        range(len(cohort)), [NAMES[s["coordination"]] for s in cohort], fontproperties=FONT
    )
    axes[1].set_ylabel("實際抵達差（秒）", fontproperties=FONT)
    axes[1].axhline(60, color="#b34f51", ls="--")
    axes[1].set_title("12 車同批次：W1 → E2（seed 58）", fontproperties=FONT, fontsize=14)
    for ax in axes:
        ax.grid(axis="y", alpha=0.18)
        ax.spines[["top", "right"]].set_visible(False)
        ax.set_ylim(bottom=0)
    fig.savefig(OUT / "city-arrival-spread.png", dpi=160)
    plt.close(fig)


def load():
    summary = read(ROOT / "results/city-load.json")[0]
    records = []
    with (ROOT / "results" / summary["run_id"] / "frames.ndjson").open(encoding="utf-8") as source:
        for line in source:
            f = json.loads(line)
            records.append(
                {
                    "time": f["time"],
                    "active": f["active"],
                    "arrived": f["arrived"],
                    "pending": f["pending"],
                    "city": {"metrics": f["city"]["metrics"]},
                }
            )
    fig, axes = plt.subplots(2, 1, figsize=(11, 7.5), layout="constrained", sharex=True)
    times = [f["time"] for f in records]
    for name, label, colour in (
        ("active", "同時在路", "#357caf"),
        ("arrived", "累計抵達", "#258d8d"),
        ("pending", "尚未進入", "#d59335"),
    ):
        axes[0].plot(times, [f[name] for f in records], label=label, color=colour)
    axes[0].set_title(
        "24 路口千車實驗：實際車流與服務請求（seed 60）", fontproperties=FONT, fontsize=14
    )
    axes[0].set_ylabel("車輛數", fontproperties=FONT)
    axes[0].legend(prop=FONT, frameon=False)
    for key, label, colour in (
        ("cloud_requests", "城市雲控制請求", "#258d8d"),
        ("region_requests", "區域批次請求", "#357caf"),
    ):
        axes[1].plot(
            times, [f["city"]["metrics"].get(key, 0) for f in records], label=label, color=colour
        )
    axes[1].set_xlabel("SUMO 模擬時間（秒）", fontproperties=FONT)
    axes[1].set_ylabel("累計真實 HTTP 請求", fontproperties=FONT)
    axes[1].legend(prop=FONT, frameon=False)
    for ax in axes:
        ax.grid(alpha=0.18)
        ax.spines[["top", "right"]].set_visible(False)
        ax.set_ylim(bottom=0)
    fig.savefig(OUT / "city-load-overview.png", dpi=160)
    plt.close(fig)


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    arrivals()
    load()
    print("Created city-arrival-spread.png and city-load-overview.png from native data")
