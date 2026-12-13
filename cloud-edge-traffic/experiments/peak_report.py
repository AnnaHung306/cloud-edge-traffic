"""Export measured answers, fair stop/travel comparisons and standalone figures."""

import csv
import json
import statistics
from collections import Counter
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties

from experiments.peak_storage import atomic_json

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/peak"
FONT = FontProperties(fname="C:/Windows/Fonts/msjh.ttc")
NAMES = {"fixed": "固定號誌", "local": "需求感應號誌", "reservation": "逐車預約"}
COLOURS = {"fixed": "#ce9139", "local": "#268b87", "reservation": "#397fb2"}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def flow(row):
    with (ROOT / "results" / row["run_id"] / "flow-series.ndjson").open(encoding="utf-8") as file:
        return [json.loads(line) for line in file]


def select(rows, group, **fields):
    return [
        r
        for r in rows
        if r["group"] == group and all(r["config"].get(k) == v for k, v in fields.items())
    ]


def average(rows, key):
    return statistics.mean(r["summary"]["flow_metrics"][key] for r in rows)


def observed_cpu(summary):
    values = {
        key: summary["resources_end"][key]["cpu_seconds"]
        - summary["resources_start"][key]["cpu_seconds"]
        for key in ("runner", "sumo")
    }
    assert min(values.values()) >= 0
    values["all_observed"] = (
        sum(values.values()) + summary["flow_metrics"]["all_control_services_cpu_seconds"]
    )
    return values


def terminal_diagnostics(row):
    """Describe measured overload stalls and lane feasibility without guessing causality."""
    samples = flow(row)
    previous, last_arrival = 0, 0
    for sample in samples:
        if sample["arrived"] > previous:
            last_arrival = sample["time"]
        previous = sample["arrived"]
    final_frame = None
    with (ROOT / "results" / row["run_id"] / "frames.ndjson").open(encoding="utf-8") as file:
        for line in file:
            final_frame = json.loads(line)
    heads = {}
    for junction in final_frame["junctions"]:
        for car in junction["approaching"]:
            key = (junction["intersection_id"], car["lane"])
            if key not in heads or car["distance"] < heads[key]["distance"]:
                heads[key] = car
    blocked = [
        {
            "junction": j,
            "lane": lane,
            "vehicle_id": car["vehicle_id"],
            "distance_m": car["distance"],
            "outgoing": car["outgoing"],
        }
        for (j, lane), car in heads.items()
        if car["distance"] <= 2
        and car["speed"] <= 0.1
        and car["lane_index"] not in car["allowed_lanes"]
    ]
    return {
        "last_frame_time": final_frame["time"],
        "last_recorded_arrival_time": last_arrival,
        "terminal_no_arrival_seconds_with_active_vehicles": (
            samples[-1]["time"] - last_arrival if samples[-1]["active"] else 0
        ),
        "last_frame_wrong_lane_stopped_heads": blocked,
    }


def tidy(ax, title, ylabel):
    ax.set_title(title, fontproperties=FONT)
    ax.set_ylabel(ylabel, fontproperties=FONT)
    ax.grid(axis="y", alpha=0.18)
    ax.spines[["top", "right"]].set_visible(False)


def figure(name, fig):
    fig.savefig(OUT / (name + ".png"), dpi=160)
    plt.close(fig)


def main():
    study = read(OUT / "study.json")
    assert study["status"] == "complete" and len(study["cases"]) == 31
    audit = read(OUT / "audit.json")
    assert audit["status"] == "passed"
    rows = study["cases"]
    assert all(r["status"] == "complete" for r in rows)
    source = {r["summary"]["implementation_hash"] for r in rows}
    assert len({r["calculation_fingerprint"] for r in rows}) == 1
    source_reference = rows[0]["summary"]["implementation_hash"]
    boundary = read(OUT / "capacity-boundary.json")
    assert boundary["status"] in ("complete", "not_needed")
    supplements = boundary["cases"]
    assert all(r["status"] == "complete" and r["audit"]["all_checks_passed"] for r in supplements)
    assert all(r["summary"]["implementation_hash"] == source_reference for r in supplements)
    output = []
    terminal = {}
    for r in rows + supplements:
        s = r["summary"]
        f = s["flow_metrics"]
        diagnostic = terminal_diagnostics(r)
        process_cpu = observed_cpu(s)
        terminal[r["case_id"]] = diagnostic
        output.append(
            {
                "case_id": r["case_id"],
                "run_id": r["run_id"],
                "group": r["group"],
                "method": s["mode"],
                "seed": s["seed"],
                "profile": s["demand_profile"],
                "scheduling": s["scheduling"],
                "control_location": s["control_location"],
                "planner_location": s["planner_location"],
                "coordination": s["coordination"],
                "requested": s["vehicles"],
                "completed": s["completed"],
                "unfinished": s["unfinished"],
                "not_inserted": s["not_inserted"],
                "peak_active": s["peak_active"],
                "simulation_seconds": s["simulation_seconds"],
                "wall_seconds": s["wall_seconds"],
                "setup_seconds": s["setup_seconds"],
                "total_wall_seconds": s["total_wall_seconds"],
                "mean_physical_stop_seconds": f["completed_mean_physical_stop_seconds"],
                "all_inserted_physical_stopped_vehicle_seconds": f[
                    "physical_stopped_vehicle_seconds"
                ],
                "p95_physical_stop_seconds": f["completed_p95_physical_stop_seconds"],
                "mean_completed_requested_trip_seconds": f["completed_mean_requested_trip_seconds"],
                "restricted_mean_requested_elapsed_seconds": f[
                    "restricted_mean_requested_elapsed_seconds"
                ],
                "spillback_seconds": f["spillback_seconds"],
                "peak_stopped": f["peak_stopped"],
                "modeled_fuel_g": f["modeled_fuel_g"],
                "modeled_co2_g": f["modeled_co2_g"],
                "control_service_cpu_seconds": f["all_control_services_cpu_seconds"],
                "actual_city_cloud_cpu_seconds": s["actual_cloud_cpu_delta_seconds"],
                "research_runner_cpu_seconds": process_cpu["runner"],
                "native_sumo_cpu_seconds": process_cpu["sumo"],
                "all_observed_process_cpu_seconds": process_cpu["all_observed"],
                "four_regions_cpu_seconds": sum(
                    f["service_cpu_seconds"][name] for name in ("RA", "RB", "RC", "RD")
                ),
                "native_sumo_step_wall_seconds": s["stage_profile"]["wall_seconds"]["sumo_step"],
                "global_update_stage_wall_seconds": s["stage_profile"]["wall_seconds"][
                    "city_update"
                ],
                "control_requests": s.get("control_requests", 0),
                "control_request_bytes": s.get("control_request_bytes", 0),
                "control_p95_ms": s["control_api_p95_ms"],
                "idle_control_skips": s.get("idle_control_skips", 0),
                "comparable_arrival_cohorts": s["arrival_metrics"]["comparable_cohorts"],
                "incomplete_multi_vehicle_cohorts": s["arrival_metrics"][
                    "incomplete_multi_vehicle_cohorts"
                ],
                "arrival_cohorts_within_60s": s["arrival_metrics"]["within_60_cohorts"],
                "arrival_spread_p95_seconds": s["arrival_metrics"]["arrival_spread_p95_seconds"],
                "original_eta_absolute_error_p95_seconds": s["arrival_metrics"][
                    "original_eta_absolute_error_p95_seconds"
                ],
                "cloud_failures": s["cloud_failures"],
                "terminal_no_arrival_seconds_with_active_vehicles": diagnostic[
                    "terminal_no_arrival_seconds_with_active_vehicles"
                ],
                "last_frame_wrong_lane_stopped_heads": len(
                    diagnostic["last_frame_wrong_lane_stopped_heads"]
                ),
                "source_hash": s["implementation_hash"],
                "demand_sha256": r["demand_sha256"],
                "geometry_sha256": r["geometry_sha256"],
            }
        )
    with (OUT / "metrics.csv").open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(output[0]))
        writer.writeheader()
        writer.writerows(output)
    day = {m: select(rows, "commute", mode=m) for m in NAMES}
    fig, axes = plt.subplots(1, 2, figsize=(12, 5), layout="constrained")
    for seed in (71, 72, 73):
        paired = {m: select(rows, "commute", mode=m, seed=seed)[0]["summary"] for m in NAMES}
        for ax, key in zip(
            axes,
            ("completed_mean_physical_stop_seconds", "restricted_mean_requested_elapsed_seconds"),
        ):
            ax.plot(
                range(3),
                [paired[m]["flow_metrics"][key] for m in NAMES],
                "o-",
                label=f"seed {seed}",
            )
            ax.set_xticks(range(3), list(NAMES.values()), fontproperties=FONT)
    tidy(axes[0], "完成車輛實際停等（含預約停車）", "秒")
    tidy(axes[1], "全需求受限平均經過時間（含未完成）", "秒")
    for ax in axes:
        ax.legend(frameon=False)
    fig.suptitle("同圖配對：24口、480筆、雙尖峰需求、三組種子", fontproperties=FONT)
    figure("same-map-controls", fig)

    # Actual demand, traffic and backlog on the same native SUMO time axis.
    ref = select(rows, "commute", mode="reservation", seed=71)[0]
    od = read(ROOT / "results" / ref["run_id"] / "od-requests.json")
    bins = Counter(int(t["requested_departure"] // 30) for t in od)
    fig, axes = plt.subplots(3, 1, figsize=(12, 9), sharex=True, layout="constrained")
    axes[0].bar(
        [30 * k for k in sorted(bins)],
        [bins[k] * 2 for k in sorted(bins)],
        width=27,
        color="#397fb2",
    )
    for m, method_name in NAMES.items():
        sample = flow(select(rows, "commute", mode=m, seed=71)[0])
        axes[1].plot(
            [r["time"] for r in sample],
            [r["stopped"] for r in sample],
            label=method_name,
            color=COLOURS[m],
        )
        axes[2].plot(
            [r["time"] for r in sample],
            [r["due_not_inserted"] for r in sample],
            label=method_name,
            color=COLOURS[m],
        )
    for p in ref["summary"]["flow_metrics"]["periods"]:
        if "peak" in p["name"]:
            for ax in axes:
                ax.axvspan(p["start"], p["end"], color="#ce9139", alpha=0.10)
    tidy(axes[0], "合成通勤需求：色帶為早／晚尖峰", "原定出發車輛／分鐘")
    tidy(axes[1], "城市內實際停等", "輛")
    tidy(axes[2], "已到出發時間但無空間插入（未來需求分開）", "輛")
    axes[1].legend(prop=FONT, frameon=False)
    axes[2].set_xlabel("SUMO模擬秒・車輛物理時間維持原比例", fontproperties=FONT)
    figure("commute-timeline", fig)

    # Energy-saving ablation: same demand, paired by seed; three separate outcomes.
    eco = {policy: select(rows, "eco", scheduling=policy) for policy in ("always", "demand_aware")}
    fig, axes = plt.subplots(1, 3, figsize=(14, 5), layout="constrained")
    for seed in (71, 72, 73):
        samples = [select(rows, "eco", scheduling=p, seed=seed)[0]["summary"] for p in eco]
        values = (
            [s["control_requests"] for s in samples],
            [s["flow_metrics"]["all_control_services_cpu_seconds"] for s in samples],
            [s["flow_metrics"]["modeled_fuel_g"] / 1000 for s in samples],
        )
        for ax, ys in zip(axes, values):
            ax.plot((0, 1), ys, "o-", label=f"seed {seed}")
    for ax, title, ylabel in zip(
        axes, ("控制HTTP批次", "城市雲與四區CPU", "車輛模型燃油"), ("次", "CPU秒", "kg")
    ):
        tidy(ax, title, ylabel)
        ax.set_xticks((0, 1), ["固定0.5秒", "空路口節能"], fontproperties=FONT)
        ax.legend(frameon=False)
    fig.suptitle("離峰48筆、相同900秒需求：計算與車輛能源分開量測", fontproperties=FONT)
    figure("offpeak-energy", fig)

    offpeak = {
        m: select(rows, "eco", mode=m, seed=71, scheduling="demand_aware")[0]
        if m == "reservation"
        else select(rows, "offpeak-signals", mode=m, seed=71)[0]
        for m in NAMES
    }
    fig, axes = plt.subplots(1, 2, figsize=(12, 5), layout="constrained")
    for ax, key, title, ylabel in (
        (axes[0], "completed_mean_physical_stop_seconds", "完成車輛實際停等", "秒"),
        (axes[1], "all_control_services_cpu_seconds", "城市雲與四區CPU", "CPU秒"),
    ):
        values = [offpeak[m]["summary"]["flow_metrics"][key] for m in NAMES]
        ax.bar(range(3), values, color=[COLOURS[m] for m in NAMES])
        ax.set_xticks(range(3), list(NAMES.values()), fontproperties=FONT)
        ax.margins(y=0.18)
        for x, value in enumerate(values):
            ax.annotate(
                f"{value:.2f}", (x, value), xytext=(0, 5), textcoords="offset points", ha="center"
            )
        tidy(ax, title, ylabel)
    fig.suptitle("相同離峰48筆需求、種子71：三種控制方法", fontproperties=FONT)
    figure("offpeak-controls", fig)

    capacity = sorted(select(rows, "capacity") + supplements, key=lambda r: r["config"]["vehicles"])
    fig, axes = plt.subplots(1, 2, figsize=(12, 5), layout="constrained")
    bottom = [0] * len(capacity)
    for key, label, color in (
        ("completed", "完成", "#268b87"),
        ("unfinished", "仍在路上", "#ce9139"),
        ("not_inserted", "未插入", "#8e94a5"),
    ):
        values = [r["summary"][key] for r in capacity]
        axes[0].bar(range(len(capacity)), values, bottom=bottom, label=label, color=color)
        bottom = [a + b for a, b in zip(bottom, values)]
    capacity_labels = [
        str(r["config"]["vehicles"]) + ("*" if r["group"] == "capacity-boundary" else "")
        for r in capacity
    ]
    axes[0].set_xticks(range(len(capacity)), capacity_labels)
    tidy(axes[0], "600秒集中需求、3,600秒觀測上限", "車輛數")
    axes[0].set_xlabel("累計需求・*為事先登記的低負載補測", fontproperties=FONT)
    axes[0].margins(y=0.15)
    for x, r in enumerate(capacity):
        axes[0].annotate(
            f"{r['summary']['completed']}/{r['config']['vehicles']}",
            (x, r["config"]["vehicles"]),
            xytext=(0, 5),
            textcoords="offset points",
            ha="center",
            fontsize=9,
        )
    axes[0].legend(prop=FONT, frameon=False)
    coordination_rows = select(rows, "spillback-coordination") + select(
        rows, "capacity", vehicles=1440
    )
    coordination_names = ("單口", "區域", "全域")
    for r, name, colour, style, marker in zip(
        coordination_rows,
        coordination_names,
        ("#ce9139", "#268b87", "#397fb2"),
        ("-", "--", ":"),
        (None, "o", "^"),
    ):
        data = flow(r)
        axes[1].plot(
            [d["time"] for d in data],
            [len(d["spillback_corridors"]) for d in data],
            label=f"{name}・{r['summary']['flow_metrics']['spillback_seconds']:.1f}秒",
            color=colour,
            linestyle=style,
            marker=marker,
            markevery=500,
            markersize=4,
        )
    tidy(axes[1], "相同1,440筆需求：協調範圍與回堵", "回堵道路鏈數")
    axes[1].set_xlabel("模擬秒", fontproperties=FONT)
    axes[1].legend(prop=FONT, frameon=False, loc="upper left")
    figure("capacity-and-spillback", fig)

    fig, axes = plt.subplots(1, 2, figsize=(12, 5), layout="constrained")
    cohort_metrics = [r["summary"]["arrival_metrics"] for r in coordination_rows]
    for x, metrics in enumerate(cohort_metrics):
        value = metrics["arrival_spread_p95_seconds"]
        if value is None:
            axes[0].text(
                x,
                0.05,
                "無完整批次",
                transform=axes[0].get_xaxis_transform(),
                fontproperties=FONT,
                ha="center",
            )
        else:
            axes[0].bar(x, value, color=("#ce9139", "#268b87", "#397fb2")[x])
            axes[0].annotate(
                f"{value:.1f}", (x, value), xytext=(0, 5), textcoords="offset points", ha="center"
            )
    axes[0].axhline(60, linestyle="--", color="#b15850", label="60秒目標")
    axes[0].legend(prop=FONT, frameon=False, loc="upper left")
    axes[0].margins(y=0.16)
    done_cohorts = [m["comparable_cohorts"] for m in cohort_metrics]
    pending_cohorts = [m["incomplete_multi_vehicle_cohorts"] for m in cohort_metrics]
    axes[1].bar(range(3), done_cohorts, color="#268b87", label="完整可比較批次")
    axes[1].bar(
        range(3), pending_cohorts, bottom=done_cohorts, color="#d8dee7", label="尚未全部抵達批次"
    )
    for x, (done, pending) in enumerate(zip(done_cohorts, pending_cohorts)):
        axes[1].text(x, done / 2, str(done), color="white", ha="center", va="center")
        axes[1].text(x, done + pending / 2, str(pending), ha="center", va="center")
    axes[1].legend(
        prop=FONT, frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.15), ncol=2
    )
    for ax, title, ylabel in (
        (axes[0], "完整批次抵達差的P95", "秒・各組完整批次分別計算"),
        (axes[1], "同時呈現完成與未完成分母", "多車批次數"),
    ):
        tidy(ax, title, ylabel)
        ax.set_xticks(range(3), coordination_names, fontproperties=FONT)
    fig.suptitle("同OD、同30秒出發桶：1,440筆壓力需求", fontproperties=FONT)
    figure("arrival-coordination", fig)

    heavy = {
        method: select(rows, "capacity", vehicles=1440)[0]
        if method == "reservation"
        else select(rows, "capacity-signals", mode=method)[0]
        for method in NAMES
    }
    fig, axes = plt.subplots(1, 2, figsize=(12, 5), layout="constrained")
    bottom = [0] * 3
    for key, label, color in (
        ("completed", "已抵達", "#268b87"),
        ("unfinished", "仍在路上", "#ce9139"),
        ("not_inserted", "未能插入", "#8e94a5"),
    ):
        values = [heavy[m]["summary"][key] for m in NAMES]
        axes[0].bar(range(3), values, bottom=bottom, label=label, color=color)
        bottom = [a + b for a, b in zip(bottom, values)]
    values = [
        heavy[m]["summary"]["flow_metrics"]["restricted_mean_requested_elapsed_seconds"]
        for m in NAMES
    ]
    axes[1].bar(range(3), values, color=[COLOURS[m] for m in NAMES])
    for x, value in enumerate(values):
        axes[1].annotate(
            f"{value:.1f}", (x, value), xytext=(0, 5), textcoords="offset points", ha="center"
        )
    axes[1].margins(y=0.15)
    for ax, title, ylabel in (
        (axes[0], "相同1,440筆需求的結果分布", "輛"),
        (axes[1], "全需求受限平均經過時間", "秒・包含未完成及插入延誤"),
    ):
        tidy(ax, title, ylabel)
        ax.set_xticks(range(3), list(NAMES.values()), fontproperties=FONT)
    fig.legend(
        *axes[0].get_legend_handles_labels(),
        prop=FONT,
        frameon=False,
        ncol=3,
        loc="outside lower center",
    )
    fig.suptitle("同圖、同OD、600秒集中湧入・3,600秒觀測上限", fontproperties=FONT)
    figure("peak-three-controls", fig)

    fig, axes = plt.subplots(1, 2, figsize=(12, 5), layout="constrained")
    for m, method_name in NAMES.items():
        edge = select(rows, "commute", mode=m, seed=71)[0]["summary"]
        cloud = select(rows, "placement", mode=m)[0]["summary"]
        axes[0].plot(
            (0, 1),
            [edge["control_api_p95_ms"], cloud["control_api_p95_ms"]],
            "o-",
            label=method_name,
            color=COLOURS[m],
        )
        axes[1].plot(
            (0, 1),
            [
                edge["flow_metrics"]["all_control_services_cpu_seconds"],
                cloud["flow_metrics"]["all_control_services_cpu_seconds"],
            ],
            "o-",
            label=method_name,
            color=COLOURS[m],
        )
    for ax, title, y in zip(axes, ("實際控制HTTP P95", "城市雲與四區CPU"), ("毫秒", "CPU秒")):
        ax.set_xticks((0, 1), ["四個路側程序", "單一城市雲程序"], fontproperties=FONT)
        tidy(ax, title, y)
        ax.legend(prop=FONT, frameon=False)
    fig.suptitle("同一演算法移動計算位置：本機HTTP實測，WAN另行量測", fontproperties=FONT)
    figure("edge-cloud-control", fig)

    fig, axes = plt.subplots(1, 2, figsize=(14, 6), layout="constrained")
    bottom = [0.0] * len(capacity)
    for key, label, color in (
        ("sumo_step", "SUMO步進", "#8e94a5"),
        ("city_update", "全域更新（含傳輸與本機處理）", "#397fb2"),
        ("region_control", "路口控制（含傳輸）", "#268b87"),
        ("physical_checks", "車身檢查", "#ce9139"),
    ):
        values = [r["summary"]["stage_profile"]["wall_seconds"][key] for r in capacity]
        axes[0].bar(range(len(capacity)), values, bottom=bottom, color=color, label=label)
        bottom = [a + b for a, b in zip(bottom, values)]
    other = [r["summary"]["wall_seconds"] - value for r, value in zip(capacity, bottom)]
    axes[0].bar(
        range(len(capacity)), other, bottom=bottom, color="#d8dee7", label="觀測、輸出與其他"
    )
    cloud_cpu = [r["summary"]["actual_cloud_cpu_delta_seconds"] for r in capacity]
    region_cpu = [
        sum(
            r["summary"]["flow_metrics"]["service_cpu_seconds"][name]
            for name in ("RA", "RB", "RC", "RD")
        )
        for r in capacity
    ]
    axes[1].bar(range(len(capacity)), cloud_cpu, color="#397fb2", label="城市雲程序")
    axes[1].bar(
        range(len(capacity)), region_cpu, bottom=cloud_cpu, color="#268b87", label="四個路側程序"
    )
    for ax, title, ylabel in (
        (axes[0], "實際執行耗時分段", "實際秒數"),
        (axes[1], "實際服務程序CPU", "CPU秒（不是耗電量）"),
    ):
        tidy(ax, title, ylabel)
        ax.set_xticks(range(len(capacity)), capacity_labels)
        ax.set_xlabel("600秒集中需求筆數", fontproperties=FONT)
        ax.legend(prop=FONT, frameon=False, loc="upper left")
    fig.suptitle("同一逐車控制：全域規劃、路側與SUMO各自負責的工作", fontproperties=FONT)
    figure("cloud-work-profile", fig)

    # Real SUMO occupancy on road widths, sampled from the saved normal-product frames.
    period_meta = ref["summary"]["flow_metrics"]["periods"]
    meta = read(ROOT / "results" / ref["run_id"] / "scenario.json")
    occupied = {p["name"]: Counter() for p in period_meta}
    observations = Counter()
    with (ROOT / "results" / ref["run_id"] / "frames.ndjson").open(encoding="utf-8") as file:
        for line in file:
            frame = json.loads(line)
            period = next(
                (p["name"] for p in period_meta if p["start"] <= frame["time"] < p["end"]), None
            )
            if period is None:
                continue
            observations[period] += 1
            for car in frame["vehicles"]:
                edge = car["lane"].rsplit("_", 1)[0]
                if edge in meta["edge_model"]:
                    occupied[period][meta["edge_model"][edge]["lanes"]] += 1
    occupancy = {
        period: {lanes: occupied[period][lanes] / observations[period] for lanes in (1, 2, 3)}
        for period in occupied
        if observations[period]
    }
    lane_km = {
        lanes: sum(
            e["length"] * lanes / 1000 for e in meta["edge_model"].values() if e["lanes"] == lanes
        )
        for lanes in (1, 2, 3)
    }
    density = {
        p: {lanes: values[lanes] / lane_km[lanes] for lanes in lane_km}
        for p, values in occupancy.items()
    }
    fig, axes = plt.subplots(2, 1, figsize=(11, 8), layout="constrained")
    ax = axes[0]
    bottom = [0] * len(occupancy)
    for lanes, color in ((1, "#ce9139"), (2, "#268b87"), (3, "#397fb2")):
        values = [occupancy[p][lanes] for p in occupancy]
        ax.bar(range(len(occupancy)), values, bottom=bottom, label=f"{lanes}車道路段", color=color)
        bottom = [a + b for a, b in zip(bottom, values)]
    labels = {
        "night": "夜間",
        "am_peak": "早尖峰",
        "interpeak": "日間",
        "pm_peak": "晚尖峰",
        "recovery": "退潮",
    }
    ax.set_xticks(range(len(occupancy)), [labels[p] for p in occupancy], fontproperties=FONT)
    tidy(ax, "真實SUMO道路在路量・每5秒畫面取樣平均", "在路車輛（不同車道數道路）")
    ax.legend(prop=FONT, frameon=False)
    for lanes, color in ((1, "#ce9139"), (2, "#268b87"), (3, "#397fb2")):
        axes[1].plot(
            range(len(occupancy)),
            [density[p][lanes] for p in occupancy],
            "o-",
            label=f"{lanes}車道・{lane_km[lanes]:.2f}車道公里",
            color=color,
        )
    axes[1].set_xticks(range(len(occupancy)), [labels[p] for p in occupancy], fontproperties=FONT)
    tidy(axes[1], "依道路長度與車道數正規化・不含交叉口內部車道", "平均輛／車道公里")
    axes[1].legend(prop=FONT, frameon=False)
    figure("road-class-demand", fig)
    period_counts = Counter(t["demand_period"] for t in od)
    types = Counter(t["trip_type"] for t in od)
    period_text = "、".join(f"{labels[p]}{period_counts[p]}筆" for p in labels)
    type_names = {
        "residential_to_work": "住宅往工作區",
        "work_to_residential": "工作區返住宅",
        "arterial_through": "幹道穿越",
        "local_service": "服務道路需求",
    }
    type_text = "、".join(f"{type_names[k]}{v}筆" for k, v in types.items())
    old_cpu = average(eco["always"], "all_control_services_cpu_seconds")
    new_cpu = average(eco["demand_aware"], "all_control_services_cpu_seconds")
    old_observed_cpu = statistics.mean(
        observed_cpu(r["summary"])["all_observed"] for r in eco["always"]
    )
    new_observed_cpu = statistics.mean(
        observed_cpu(r["summary"])["all_observed"] for r in eco["demand_aware"]
    )
    old_requests = statistics.mean(r["summary"]["control_requests"] for r in eco["always"])
    new_requests = statistics.mean(r["summary"]["control_requests"] for r in eco["demand_aware"])
    answers = [
        {
            "title": "一・能處理的壅塞範圍",
            "lines": [
                ("容量補測・" if r["group"] == "capacity-boundary" else "主實驗・")
                + f"600秒幹道集中需求{r['config']['vehicles']}筆：完成{r['summary']['completed']}、仍在路上{r['summary']['unfinished']}、未插入{r['summary']['not_inserted']}；實際在路尖峰{r['summary']['peak_active']}輛，回堵{r['summary']['flow_metrics']['spillback_seconds']:.1f}秒。"
                for r in capacity
            ],
        },
        {
            "title": "二・尖離峰需求與路線",
            "lines": [
                "合成通勤日分夜間、早尖峰、日間、晚尖峰及退潮；早尖峰住宅往工作區，晚尖峰反向，幹道進出城與服務道路保留不同需求。",
                f"種子71的480筆需求：{period_text}；{type_text}。",
                "起終點及出發時間依種子抽樣；路線由合法候選路徑、流量預測及壅塞成本計算。",
            ],
        },
        {
            "title": "三・節能策略的量測",
            "lines": [
                f"三組離峰配對中，平均控制HTTP由{old_requests:.1f}到{new_requests:.1f}次，變化{100 * (new_requests / old_requests - 1):+.1f}%；控制服務CPU由{old_cpu:.3f}到{new_cpu:.3f}秒，變化{100 * (new_cpu / old_cpu - 1):+.1f}%。",
                f"加上研究主程式與原生SUMO後，已觀測程序合計CPU由{old_observed_cpu:.3f}到{new_observed_cpu:.3f}秒，變化{100 * (new_observed_cpu / old_observed_cpu - 1):+.1f}%。取樣範圍為模擬迴圈，初始規劃另計；這是CPU工作量，硬體耗電需另接功率量測。",
                f"模型燃油平均：固定頻率{average(eco['always'], 'modeled_fuel_g'):.1f}g、需求感知{average(eco['demand_aware'], 'modeled_fuel_g'):.1f}g。計算量、通訊與車輛油耗分別呈現。",
                f"相同離峰需求的平均實際停等：固定頻率{average(eco['always'], 'completed_mean_physical_stop_seconds'):.2f}秒、需求感知{average(eco['demand_aware'], 'completed_mean_physical_stop_seconds'):.2f}秒；將運算節省與交通變化一起判讀。",
                "空路口降低重算頻率，新車與占用事件立即喚醒；尖峰全域更新加密為2秒。車端安全與物理檢查保持0.5秒。",
            ],
        },
        {
            "title": "四・同圖傳統／感應／逐車控制",
            "lines": [
                f"{NAMES[m]}三種子共完成{sum(r['summary']['completed'] for r in day[m])}/{sum(r['config']['vehicles'] for r in day[m])}輛；三種子平均實際停等{average(day[m], 'completed_mean_physical_stop_seconds'):.2f}秒；全需求受限平均經過時間{average(day[m], 'restricted_mean_requested_elapsed_seconds'):.2f}秒。"
                for m in NAMES
            ],
        },
        {
            "title": "五・末端與城市雲運算",
            "lines": [
                f"{NAMES[m]}控制HTTP P95：路側{select(rows, 'commute', mode=m, seed=71)[0]['summary']['control_api_p95_ms']:.2f}ms、城市雲{select(rows, 'placement', mode=m)[0]['summary']['control_api_p95_ms']:.2f}ms。"
                for m in NAMES
            ]
            + [
                "控制位置對照移動的是同一個路口控制器計算，另有Linux容器組。部署仍在本機，實際WAN與遠端費用另行量測。",
                "控制容器上限1 vCPU與512MiB；主機程序共用本機CPU，未設配額。作業系統、資源配置與部署流程一起記錄，精確同資源遠端比較另設對照。",
            ],
        },
    ]
    audited_profiles = {r["run_id"]: r["control_response_profile"] for r in audit["runs"]}
    fully_cleared = [
        r["config"]["vehicles"]
        for r in capacity
        if r["summary"]["completed"] == r["config"]["vehicles"]
    ]
    answers[0]["lines"] += [
        f"本矩陣在3,600秒內全部疏通的集中需求階梯：{fully_cleared}。容量界線以本場景量測，不由累計需求筆數直接推論同時在路容量。"
        if fully_cleared
        else "測過的集中需求階梯均有殘留車輛，容量界線需再往較低負載驗證。分散通勤與集中走廊各自列出完成分母。"
    ]
    if supplements:
        answers[0]["lines"].append(
            "低負載補測條件在240輛主組執行前登記，沿用相同種子、道路、控制與3,600秒截止；單一種子的需求階梯作為下一輪加密測試的起點。"
        )
    answers[3]["lines"] += [
        "相同離峰48筆、種子71："
        + "、".join(
            f"{NAMES[m]}平均實際停等{offpeak[m]['summary']['flow_metrics']['completed_mean_physical_stop_seconds']:.2f}秒"
            for m in NAMES
        )
        + "。離峰與通勤日的需求分布不同，各自在相同需求內比較。"
    ]
    answers[3]["lines"] += [
        f"1,440筆相同幹道壓力需求・{NAMES[m]}：完成{heavy[m]['summary']['completed']}、在路{heavy[m]['summary']['unfinished']}、未插入{heavy[m]['summary']['not_inserted']}；全需求受限平均經過{heavy[m]['summary']['flow_metrics']['restricted_mean_requested_elapsed_seconds']:.2f}秒。"
        for m in NAMES
    ]
    placement_agreement = sum(
        r["same_arrivals"] and r["same_decisions"] for r in audit["placement"]
    )
    container_summary = select(rows, "container")[0]["summary"]
    worker_plan = next(
        r["worker_plan"] for r in audit["runs"] if r["run_id"] == container_summary["run_id"]
    )
    answers[4]["lines"] += [
        f"控制位置對照共有{len(audit['placement'])}組，{placement_agreement}組在排除場次編號後，決策狀態、已保存指令、完整快照及實際抵達相符；其餘組的逾時與差異逐筆列於核對紀錄。",
        f"Linux容器城市雲的逐車控制P95 {container_summary['control_api_p95_ms']:.2f}ms，控制服務CPU {container_summary['flow_metrics']['all_control_services_cpu_seconds']:.3f}秒；實際CPU樣本來自該容器程序。",
        f"初始規劃工作{worker_plan['job_id']}由worker {worker_plan['worker_id']}實際完成，純分配CPU {worker_plan['metrics']['cpu_seconds']:.4f}秒；{worker_plan['native_routes_verified']}條輸出路線與SUMO原生需求檔逐車一致。這筆數字對應初始分配，持續全域更新另計；CSV分列啟動與模擬迴圈耗時。",
        f"全31場控制請求中超過500ms者共{sum(p['responses_over_500ms'] for p in audited_profiles.values())}筆；同步步進的交通結果與實際回覆時間分開解讀。",
        f"1,440筆逐車組的城市雲實際CPU {cloud_cpu[-1]:.2f}秒、四區CPU {region_cpu[-1]:.2f}秒；SUMO步進耗時{capacity[-1]['summary']['stage_profile']['wall_seconds']['sumo_step']:.2f}秒。全域更新同時包含本機整理、HTTP及資料保存，與伺服器CPU分開量測。",
    ]
    incident_row = select(rows, "random-incident")[0]
    incident = incident_row["summary"]["incident_summary"]
    walk_rescues = sum(i.get("rescue_access") == "park_and_walk" for i in incident["incidents"])
    incident_reroutes = sum(
        v["reroute_changes"] for v in incident_row["summary"]["incident_responses"].values()
    )
    incident_holds = sum(
        v["regional_hold_samples"] for v in incident_row["summary"]["incident_responses"].values()
    )
    answers.append(
        {
            "title": "六・回堵協調與隨機事件",
            "lines": [
                f"協調範圍{r['config']['coordination']}：1,440筆需求完成{r['summary']['completed']}，回堵{r['summary']['flow_metrics']['spillback_seconds']:.1f}秒，區域接收保留{r['summary'].get('regional_hold_samples', 0)}筆車輛檢查。同OD與30秒出發桶的完整批次中，抵達差P95為{r['summary']['arrival_metrics']['arrival_spread_p95_seconds']}秒，60秒內{r['summary']['arrival_metrics']['within_60_cohorts']}/{r['summary']['arrival_metrics']['comparable_cohorts']}組；未完成批次另有{r['summary']['arrival_metrics']['incomplete_multi_vehicle_cohorts']}組。"
                for r in coordination_rows
            ]
            + [
                "超載組的完整批次達成60秒內抵達差比例皆為0；到達同步與容量預測列為下一階段優先改善。各組完整批次的車輛組合不同，P95搭配未完成批次分母判讀。",
                f"高負載隨機事件組抽到{incident['breakdowns']}件故障，完成清障{incident['cleared']}件，實際併道{incident['merged_vehicles']}輛；事件種子與發生位置、時間均保存。",
                f"事故回應包含{incident['regional_notice_receivers']}筆路口通知接收紀錄、{incident_holds}筆區域事故節流檢查，以及{incident_reroutes}次實際避開事故路段的全域改道。區域壅塞限流另以1,440筆配對壓力組量測。",
                f"其中{walk_rescues}件採單車道隊尾停靠、人員步行進場的替代救援流程；維修車實際行駛與停靠由SUMO模擬，人員步行使用距離（公尺）×3.6／5.04（km/hr）的時間模型，抵達後再計20秒處理時間。其餘救援採直接停靠，逐件狀態列於原始紀錄。",
            ],
        }
    )
    comparison = {
        "status": "complete",
        "source_hash": source_reference,
        "source_hashes": sorted(source),
        "calculation_fingerprint": audit["calculation_fingerprint"],
        "runs": len(rows),
        "supplementary_runs": len(supplements),
        "capacity_boundary": {k: v for k, v in boundary.items() if k != "cases"},
        "worker_plan_evidence": worker_plan,
        "answers": answers,
        "remote_cloud_measured": False,
        "placement_agreement": audit["placement"],
        "terminal_diagnostics": terminal,
        "period_counts": dict(period_counts),
        "trip_types": dict(types),
        "native_road_occupancy_by_period": occupancy,
        "road_class_lane_km": lane_km,
        "native_road_density_by_period": density,
        "eco_cpu_delta_percent": 100 * (new_cpu / old_cpu - 1),
        "eco_observed_process_cpu_delta_percent": 100 * (new_observed_cpu / old_observed_cpu - 1),
        "eco_request_delta_percent": 100 * (new_requests / old_requests - 1),
    }
    atomic_json(OUT / "comparison.json", comparison)
    lines = [
        "# 尖離峰、回堵與控制比較：實測回答",
        "",
        f"本報告由31場原生SUMO主實驗及{len(supplements)}場容量補測產生。[方法與重跑協議](PEAK_EXPERIMENT_PROTOCOL.md)。需求為合成通勤情境，實際遠端雲端另行部署驗證。",
        "",
        f"計算邏輯參照：`{source_reference}`。完整來源共{len(source)}版，逐場保存；所有方法使用同一道路幾何與相同計算指紋，配對需求逐筆核對。",
        "",
    ]
    images = (
        "capacity-and-spillback",
        "commute-timeline",
        "offpeak-energy",
        "same-map-controls",
        "edge-cloud-control",
    )
    for index, section in enumerate(answers):
        lines += [
            "## " + section["title"],
            "",
            *section["lines"],
            "",
            *(
                [f"![{section['title']}](../results/peak/{images[index]}.png)"]
                if index < len(images)
                else []
            ),
            "",
        ]
        if index == 3:
            lines += [
                "![集中尖峰三種控制方法](../results/peak/peak-three-controls.png)",
                "",
                "![相同離峰需求的三種控制方法](../results/peak/offpeak-controls.png)",
                "",
            ]
        if index == 5:
            lines += ["![抵達差與完整批次分母](../results/peak/arrival-coordination.png)", ""]
    lines += [
        "![道路車道數與尖離峰在路量](../results/peak/road-class-demand.png)",
        "",
        "![城市雲、路側與SUMO工作分段](../results/peak/cloud-work-profile.png)",
        "",
        "## 逐場結果與完成分母",
        "",
        "停等與已完成旅時列出完成分母；受限平均經過時間包含未完成及已到時間但未插入需求。油耗涵蓋已插入的研究旅程車輛（不含維修車），未插入者尚未啟動，請同時核對完成數。",
        "",
    ]
    for r in output:
        lines += [
            f"- {r['case_id']}・{NAMES[r['method']]}・種子{r['seed']}：完成／在路／未插入 {r['completed']}/{r['unfinished']}/{r['not_inserted']}，尖峰{r['peak_active']}，平均實際停等{r['mean_physical_stop_seconds']}s，全需求受限經過{r['restricted_mean_requested_elapsed_seconds']}s，回堵{r['spillback_seconds']}s；控制HTTP P95 {r['control_p95_ms']}ms。"
        ]
    lines += [
        "",
        "## 原始資料與判讀範圍",
        "",
        "- [完整場次與設定](../results/peak/study.json)、[統計CSV](../results/peak/metrics.csv)、[正常網頁讀取結果](../results/peak/comparison.json)。",
        "- [容量補測與個別核對](../results/peak/capacity-boundary.json)、[補測事先登記規則](../results/peak/development/capacity-boundary-plan.json)。CSV以group欄區分主實驗與補測。",
        "- [實際worker工作與SUMO輸入連結](../results/peak/worker-native-plan.json)，保存工作編號、worker身分、CPU、輸出雜湊與逐車路線核對。",
        "- 各場資料位於results/<run_id>/，保留原生tripinfo、每0.5秒flow-series、逐車指示、路口決策及原始來源快照。",
        "- native waitingTime排除排定停車，本輪改用物理速度停等，舊研究數據保留作歷史基準。",
        "- 全需求受限經過時間：已完成者計原定出發至實際抵達，未完成者計至觀測截止；它是本輪固定期限的比較值。CSV另附所有已插入車輛的累計實際停等車秒，完成車輛的平均停等則保留自己的分母。",
        "- 區域保留與節流數是逐步車輛檢查樣本，同一車輛在不同模擬步可重複計數；需求總數與同時在路尖峰另外列出。",
        "- 回堵秒數是全市至少一條道路鏈符合連續車列判準的時間聯集；同時兩條道路鏈回堵仍只累計一次。各道路鏈的個別秒數與時間序列另存於原始資料。",
        "- 燃油與CO2採SUMO HBEFA模型；CPU秒與HTTP為實際量測，硬體瓦數與真實車輛能耗留待硬體驗證。",
        "- 三種子結果屬初步比較；容量只適用本路網、需求分布、車輛限制與觀測期限。精確容量界線可在失穩前後增加需求階梯與重複種子。",
        "- 逐車預約目前使用長7.8m、寬4m的全路徑安全包絡，起步走廊與整段穿越一併預留，實際車尾離開後才釋放。此設計會減少相鄰車道的並行機會；感應號誌可讓同相位多車連續通過，因此本輪效率差異用來定位原型限制。各因素的個別影響需另作消融實驗。",
        "- 三種方法共同使用保守的換道前車身空間檢查，密集佇列可能缺少轉入專用車道的空間。CSV另列結束前有在路車卻無新增抵達的秒數，以及最後保存畫面中停在路口前、車道與預定轉向不符的隊首數。這些是已觀測到的停滯診斷；單靠此數據，換道限制與排程政策的各別因果影響仍需拆開實驗。後續可比較提前選道與預留換道間隙。",
        "- 900秒通勤日是五段合成負載序列，車輛物理旅時保持正常秒數；跨時段殘留車輛是觀測結果，正式24小時等比例驗證另行設計。",
        "- 路側／城市雲控制採同步SUMO步進，實際HTTP耗時與CPU另外量測。真實WAN、非同步硬體控制與通訊期限屬後續驗證範圍。",
        "- 先前版本的1,440筆初始規劃超過2MB入口，已修正為16MB；高密度固定號誌又發現入口連續換道的車尾與新插入車輛重疊。本版加入入口30m直行緩衝，手動換道也遵守相同邊界，並以實際車身投影保護跨道路與路口內斜向車尾，限制路口內新換道並控制道路末端速度以完成換道；隨機故障從緩衝區外且具煞停空間的車輛抽樣。先前20場保留作版本紀錄，v2另有換道未完成及跨道路斜尾失敗紀錄，v4另發現換道目標路徑檢查過晚。v5以當下完整車身及剩餘目標路徑提早煞停，正式31場以同一完整來源重新執行。",
        "- 號誌回放、欄位文字與不適用選項檢查已納入v5凍結版本；各場保存原始資料、設定與完整來源。",
        "- 本輪未上傳Git或部署遠端；分支codex/traffic-stage2，尚無遠端與PR。",
        "",
    ]
    (ROOT / "docs/PEAK_RESULTS.md").write_text("\n".join(lines), encoding="utf-8")
    print(
        json.dumps(
            {
                "runs": len(rows),
                "eco_cpu_delta_percent": comparison["eco_cpu_delta_percent"],
                "capacity": [
                    (
                        r["config"]["vehicles"],
                        r["summary"]["completed"],
                        r["summary"]["flow_metrics"]["spillback_seconds"],
                    )
                    for r in capacity
                ],
            },
            ensure_ascii=False,
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
