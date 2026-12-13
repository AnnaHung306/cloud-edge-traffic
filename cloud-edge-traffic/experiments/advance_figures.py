"""Export readable research figures from the audited native matrix only."""

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import SymLogNorm

from experiments.advance_matrix import OUT, read

SCENARIOS = {
    "commute": "一般通勤 · 480 輛",
    "offpeak": "離峰 · 48 輛",
    "surge": "集中車潮 · 1,440 輛",
    "random": "隨機故障 · 720 輛",
}
MODES = {"fixed": "普通紅綠燈", "local": "智慧紅綠燈", "reservation": "遠處逐車預約"}


def main():
    data = read(OUT / "comparison.json")
    assert read(OUT / "audit.json")["status"] == "passed"
    plt.rcParams.update(
        {
            "font.family": "Microsoft JhengHei",
            "axes.unicode_minus": False,
            "font.size": 11,
            "savefig.facecolor": "white",
        }
    )
    fig, axes = plt.subplots(2, 2, figsize=(15, 11), constrained_layout=True)
    maximum = max(r["mean_approach_stop_seconds"] or 0 for r in data["cells"])
    norm = SymLogNorm(linthresh=1, vmin=0, vmax=max(1, maximum))
    for ax, (group, title) in zip(axes.flat, SCENARIOS.items()):
        rows = [
            [
                next(
                    c
                    for c in data["cells"]
                    if c["scenario"] == group and c["mode"] == mode and c["profile"] == p
                )
                for p in (3, 2, 1)
            ]
            for mode in MODES
        ]
        image = ax.imshow(
            [
                [
                    r["mean_approach_stop_seconds"]
                    if r["mean_approach_stop_seconds"] is not None
                    else np.nan
                    for r in row
                ]
                for row in rows
            ],
            cmap="YlGnBu",
            norm=norm,
            aspect="auto",
        )
        ax.set_xticks(range(3), ["大路口（各三道）", "中路口（各兩道）", "小路口（各一道）"])
        ax.set_yticks(range(3), list(MODES.values()))
        ax.set_title(title, pad=15)
        for y, row in enumerate(rows):
            for x, c in enumerate(row):
                v = c["mean_approach_stop_seconds"]
                number = f"{v:.2f} 秒" if v is not None else "無完成樣本"
                ax.text(
                    x,
                    y,
                    f"{number}\n通行 {c['completed_passes']}／未完 {c['unfinished_approaches']}",
                    ha="center",
                    va="center",
                    color="white" if v is not None and norm(v) > 0.6 else "#173147",
                    fontsize=10,
                )
    fig.suptitle("36 格同車流比較：每次已完成路口通行的平均接近停車時間", fontsize=18)
    fig.colorbar(
        image, ax=list(axes.flat), shrink=0.65, label="平均接近停車時間（秒；1 秒以上使用對數色階）"
    )
    fig.supxlabel(
        "每 0.5 秒原生取樣；各情境一組配對種子。未發車與旅程殘留另見全需求圖。\n來源 "
        + data["source_hash"][:12],
        fontsize=10,
    )
    fig.savefig(OUT / "matrix-36.png", dpi=160)
    plt.close(fig)
    fig, axes = plt.subplots(4, 2, figsize=(15, 13), constrained_layout=True)
    colors = ["#15998c", "#f3a244", "#7d8ca5"]
    for y, (group, title) in enumerate(SCENARIOS.items()):
        rows = [
            next(r for r in data["runs"] if r["scenario"] == group and r["mode"] == mode)
            for mode in MODES
        ]
        left = np.zeros(3)
        for key, label, color in zip(
            ("cohort_completed", "cohort_unfinished", "cohort_not_inserted"),
            ("抵達", "路上未完成", "未發車"),
            colors,
        ):
            values = np.array([r[key] for r in rows])
            axes[y, 0].barh(range(3), values, left=left, color=color, label=label)
            for i, (value, start) in enumerate(zip(values, left)):
                if value > 0:
                    axes[y, 0].text(
                        start + value / 2, i, str(value), va="center", ha="center", fontsize=9
                    )
            left += values
        axes[y, 0].set_yticks(range(3), list(MODES.values()))
        axes[y, 0].invert_yaxis()
        axes[y, 0].set_title(title + " · 全部需求守恆")
        axes[y, 0].set_xlabel("車輛數")
        inside = [
            (r["pending_vehicle_seconds"] - r["exterior_pending_vehicle_seconds"]) / 3600
            for r in rows
        ]
        outside = [r["exterior_pending_vehicle_seconds"] / 3600 for r in rows]
        axes[y, 1].barh(range(3), outside, color="#d58236", label="城外起點")
        axes[y, 1].barh(range(3), inside, left=outside, color="#667e9a", label="市內起點")
        for i, (a, b) in enumerate(zip(outside, inside)):
            label = f"{a + b:.6f}" if 0 < a + b < 0.01 else f"{a + b:.3f}"
            axes[y, 1].text(a + b, i, " " + label, va="center", fontsize=10)
        axes[y, 1].set_xlim(
            0, max(0.000001, max(a + b for a, b in zip(outside, inside))) * 1.35
        )
        axes[y, 1].set_yticks(range(3), list(MODES.values()))
        axes[y, 1].invert_yaxis()
        axes[y, 1].set_title("發車端等待 · 含未成功插入道路需求")
        axes[y, 1].set_xlabel("累積車小時（車秒 ÷ 3,600）")
    axes[0, 0].legend(loc="upper center", bbox_to_anchor=(0.5, 1.32), ncol=3, fontsize=9)
    axes[0, 1].legend(loc="upper center", bbox_to_anchor=(0.5, 1.32), ncol=2, fontsize=9)
    fig.suptitle("全需求與城外等待：殘留需求一併計入比較", fontsize=18)
    fig.supxlabel(
        "三種控制共用初始 OD／路線、共同路口速限及物理限制；累積等待採原生發車時刻精算。\n來源 "
        + data["source_hash"][:12],
        fontsize=10,
    )
    fig.savefig(OUT / "all-demand.png", dpi=160)
    plt.close(fig)
    print("Exported two measured figures")


if __name__ == "__main__":
    main()
