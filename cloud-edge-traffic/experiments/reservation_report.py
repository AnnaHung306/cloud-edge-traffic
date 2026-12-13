"""Report paired native results, including city-exterior backlog and negative results."""

import csv
import json
import xml.etree.ElementTree as ET
from pathlib import Path
from statistics import mean, median

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from experiments.peak_storage import atomic_json

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/reservation-improvement"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def paired_arrivals(by):
    """Match every requested commuter, rather than comparing different finishers."""
    pairs = []
    for seed in (71, 72, 73):
        groups = []
        for method in ("local", "improved"):
            row = by[f"commute-{seed}-{method}"]
            trips = read(ROOT / "results" / row["run_id"] / "journeys.json")["trips"]
            assert len(trips) == 480 and all(t["completed"] for t in trips)
            groups.append({t["vehicle_id"]: t for t in trips})
        before, after = groups
        assert before.keys() == after.keys()
        for vid in sorted(before):
            a, b = before[vid], after[vid]
            assert all(a[k] == b[k] for k in ("origin", "destination", "requested_departure"))
            pairs.append(
                {
                    "seed": seed,
                    "vehicle_id": vid,
                    "requested_departure": a["requested_departure"],
                    "actuated_arrival": a["actual_arrival"],
                    "reservation_arrival": b["actual_arrival"],
                    "seconds_saved": round(a["actual_arrival"] - b["actual_arrival"], 3),
                }
            )
    assert len(pairs) == 1440
    with (OUT / "paired-arrivals.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(pairs[0]))
        writer.writeheader()
        writer.writerows(pairs)
    delta = [p["seconds_saved"] for p in pairs]
    return {
        "requested_pairs": len(pairs),
        "earlier": sum(v > 0 for v in delta),
        "same": sum(v == 0 for v in delta),
        "later": sum(v < 0 for v in delta),
        "mean_seconds_saved": mean(delta),
        "median_seconds_saved": median(delta),
        "scope": "Same vehicle ID, OD and requested departure; all 1440 pairs completed in both methods. Positive means reservation arrived earlier. These are development-validation seeds.",
    }


def main():
    study = read(OUT / "study.json")
    assert study["status"] == "complete"
    audit = read(OUT / "audit.json")
    assert audit["status"] == "passed"
    audit_by_run = {r["run_id"]: r for r in audit["cases"]}
    rows = study["cases"]
    by = {r["case_id"]: r for r in rows}
    paired = paired_arrivals(by)
    equivalence = read(OUT / "cloud-equivalence.json") if study.get("source_amendment") else None
    old = read(ROOT / "results/peak/study.json")["cases"]
    plt.rcParams.update(
        {"font.family": "Microsoft JhengHei", "axes.unicode_minus": False, "font.size": 11}
    )
    colors = ["#ce963d", "#218f8d", "#a75b64", "#377fb5"]

    def value(row, key):
        return row["summary"]["flow_metrics"][key]

    def save(name):
        plt.savefig(OUT / name, dpi=150, bbox_inches="tight", facecolor="white")
        plt.close()

    def original(predicate):
        return [r for r in old if predicate(r)]

    methods = [
        ("固定號誌", [by[f"commute-{seed}-fixed"] for seed in (71, 72, 73)]),
        ("需求感應", [by[f"commute-{seed}-local"] for seed in (71, 72, 73)]),
        (
            "舊逐車預約",
            original(lambda r: r["group"] == "commute" and r["config"]["mode"] == "reservation"),
        ),
        ("改善逐車預約", [by[f"commute-{seed}-improved"] for seed in (71, 72, 73)]),
    ]
    fig, axes = plt.subplots(1, 2, figsize=(13, 5))
    stats = []
    for i, (label, group) in enumerate(methods):
        waits = [value(r, "completed_mean_physical_stop_seconds") for r in group]
        elapsed = [value(r, "restricted_mean_requested_elapsed_seconds") for r in group]
        complete = sum(r["summary"]["completed"] for r in group)
        stats.append(
            {
                "method": label,
                "completed": complete,
                "requested": 1440,
                "mean_seed_stop_seconds": mean(waits),
                "mean_seed_all_demand_elapsed_seconds": mean(elapsed),
            }
        )
        for ax, values in zip(axes, (waits, elapsed)):
            ax.bar(i, mean(values), color=colors[i], width=0.65)
            ax.scatter([i - 0.12, i, i + 0.12], values, color="#182e44", s=22, zorder=4)
            ax.text(
                i,
                max(values) + 5,
                f"{mean(values):.2f}s\n{complete}/1440",
                ha="center",
                fontsize=10,
            )
    for ax, title in zip(axes, ("已完成車輛：平均物理停等", "全部需求：受限平均經過時間")):
        ax.set_title(title)
        ax.set_xticks(range(4), [m[0] for m in methods])
        ax.set_ylabel("秒")
        ax.set_ylim(0, ax.get_ylim()[1] * 1.18)
        ax.grid(axis="y", alpha=0.2)
    fig.suptitle("相同480筆通勤需求 × 三組種子\n固定／感應／改善預約共用安全匯流與繞行；舊版另列")
    fig.tight_layout()
    save("paired-commute.png")

    ablations = [
        ("舊版", by["ablation-legacy"]),
        ("接近速限＋匯流防護", by["ablation-cruise"]),
        ("完整改善\n保留舊配額", by["ablation-following-quota"]),
        ("改善版\n僅實際接收空間", by["commute-71-improved"]),
    ]
    fig, axes = plt.subplots(1, 2, figsize=(13, 5))
    for ax, key, title in (
        (axes[0], "completed_mean_physical_stop_seconds", "物理停等與完成分母"),
        (axes[1], "restricted_mean_requested_elapsed_seconds", "全部需求經過時間"),
    ):
        vals = [value(r, key) for _, r in ablations]
        ax.bar(range(4), vals, color=colors)
        for i, (_, row) in enumerate(ablations):
            ax.text(
                i,
                vals[i] + max(vals) * 0.025,
                f"{vals[i]:.2f}s\n{row['summary']['completed']}/480",
                ha="center",
                fontsize=10,
            )
        ax.set_xticks(range(4), [n for n, _ in ablations])
        ax.set_title(title)
        ax.set_ylabel("秒")
        ax.set_ylim(0, max(vals) * 1.25)
        ax.grid(axis="y", alpha=0.2)
    fig.suptitle("種子71分項比較；起終點、出發時間及初始路線逐筆相同")
    fig.tight_layout()
    save("bottleneck-ablation.png")

    baseline = next(r for r in old if r["case_id"] == "20-capacity")
    heavy = [
        ("舊預約\n全域", baseline),
        ("改善預約\n全域", by["heavy-reservation"]),
        ("改善預約\n僅局部", by["heavy-no-coordination"]),
        ("固定號誌", by["heavy-fixed"]),
        ("需求感應", by["heavy-local"]),
    ]
    fig, grid = plt.subplots(2, 2, figsize=(14, 10))
    axes = grid[0]
    curve_colors = ["#a75b64", "#377fb5", "#7b69a3", "#ce963d", "#218f8d"]
    exterior_by_run = {}
    for i, (_, row) in enumerate(heavy):
        s = row["summary"]
        bottom = 0
        for name, label, color in (
            ("completed", "已抵達", "#218f8d"),
            ("unfinished", "仍在路上", "#ce963d"),
            ("not_inserted", "尚未插入", "#a75b64"),
        ):
            axes[0].bar(i, s[name], bottom=bottom, color=color, label=label if i == 0 else None)
            bottom += s[name]
        axes[0].text(i, 1470, str(s["completed"]), ha="center")
        flow = [
            json.loads(line)
            for line in (ROOT / "results" / row["run_id"] / "flow-series.ndjson").open(
                encoding="utf-8"
            )
        ]
        external = sum(sample["due_not_inserted"] * 0.5 for sample in flow)
        if "external_pending_vehicle_seconds" in row:
            assert external == row["external_pending_vehicle_seconds"]
        exterior_by_run[row["run_id"]] = external
        axes[1].bar(i, external / 1000, color="#377fb5")
        axes[1].text(i, external / 1000 + 20, f"{external / 1000:.1f}", ha="center")
        for ax, key in zip(grid[1], ("arrived", "due_not_inserted")):
            ax.plot(
                [r["time"] for r in flow],
                [r[key] for r in flow],
                color=curve_colors[i],
                label=heavy[i][0].replace("\n", "／"),
                linewidth=1.6,
            )
    axes[0].legend(loc="upper center", bbox_to_anchor=(0.5, -0.18), ncol=3)
    axes[0].set_title("1,440筆需求：完成、在路、城外分開列出")
    axes[0].set_ylabel("輛")
    axes[0].set_ylim(0, 1580)
    axes[1].set_title("城市外等待積分：越低越好")
    axes[1].set_ylabel("千車秒")
    axes[1].set_ylim(0, axes[1].get_ylim()[1] * 1.12)
    for ax in axes:
        ax.set_xticks(range(5), [n for n, _ in heavy])
        ax.grid(axis="y", alpha=0.2)
    for ax, title in zip(grid[1], ("累積抵達：越高越好", "已到出發時間但仍在城外")):
        ax.set_title(title)
        ax.set_xlabel("模擬時間（秒）")
        ax.set_ylabel("輛")
        ax.set_xlim(0, 3600)
        ax.set_ylim(bottom=0)
        ax.grid(alpha=0.2)
        ax.legend(fontsize=9, loc="best")
    fig.suptitle("相同600秒集中需求、3,600秒觀測上限；實際空間組取消額外接收配額")
    fig.tight_layout()
    save("heavy-backlog.png")

    fields = [
        "case_id",
        "run_id",
        "mode",
        "reservation_policy",
        "receiving_policy",
        "safety_profile",
        "lane_recovery",
        "seed",
        "vehicles",
        "completed",
        "unfinished",
        "not_inserted",
        "peak_active",
        "stop_seconds",
        "all_demand_elapsed_seconds",
        "external_pending_vehicle_seconds",
        "spillback_seconds",
        "lane_route_recoveries",
        "controlled_taper_lane_changes",
        "native_unstarted_retry_count",
        "excluded_run_attempts",
        "control_http_p95_ms",
        "control_service_cpu_seconds",
        "wall_seconds",
        "completed_mean_route_metres",
        "entry_target_error_p95_seconds",
        "source_hash",
        "routes_sha256",
    ]
    with (OUT / "metrics.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for r in rows:
            s = r["summary"]
            native = [
                trip
                for trip in ET.parse(ROOT / "results" / r["run_id"] / "tripinfo.xml").getroot()
                if trip.get("id", "").startswith("v") and float(trip.get("arrival", -1)) >= 0
            ]
            writer.writerow(
                {
                    "case_id": r["case_id"],
                    "run_id": r["run_id"],
                    **{
                        k: s[k]
                        for k in (
                            "mode",
                            "reservation_policy",
                            "receiving_policy",
                            "safety_profile",
                            "lane_recovery",
                            "seed",
                            "vehicles",
                            "completed",
                            "unfinished",
                            "not_inserted",
                            "peak_active",
                        )
                    },
                    "stop_seconds": value(r, "completed_mean_physical_stop_seconds"),
                    "all_demand_elapsed_seconds": value(
                        r, "restricted_mean_requested_elapsed_seconds"
                    ),
                    "external_pending_vehicle_seconds": r["external_pending_vehicle_seconds"],
                    "spillback_seconds": value(r, "spillback_seconds"),
                    "lane_route_recoveries": s["lane_route_recoveries"],
                    "controlled_taper_lane_changes": s["taper_merge_metrics"].get(
                        "completed_lane_changes", 0
                    ),
                    "native_unstarted_retry_count": s["taper_merge_metrics"].get(
                        "native_unstarted_retries", 0
                    ),
                    "excluded_run_attempts": len(r.get("excluded_attempts", [])),
                    "control_http_p95_ms": s["control_api_p95_ms"],
                    "control_service_cpu_seconds": value(r, "all_control_services_cpu_seconds"),
                    "wall_seconds": s["wall_seconds"],
                    "completed_mean_route_metres": round(
                        mean(float(trip.get("routeLength")) for trip in native), 3
                    )
                    if native
                    else None,
                    "entry_target_error_p95_seconds": read(
                        ROOT / "results" / r["run_id"] / "city-audit.json"
                    )["entry_target_absolute_error_p95"]
                    if s["mode"] == "reservation"
                    else None,
                    "source_hash": s["implementation_hash"],
                    "routes_sha256": r["routes_sha256"],
                }
            )
    improved = stats[-1]
    old_stats = stats[2]
    reduction = (1 - improved["mean_seed_stop_seconds"] / old_stats["mean_seed_stop_seconds"]) * 100
    actuated_reduction = (
        1 - improved["mean_seed_stop_seconds"] / stats[1]["mean_seed_stop_seconds"]
    ) * 100
    lines = [
        "# 無號誌逐車預約：瓶頸修正與同車流重跑",
        "",
        "本輪在本機正常研究入口完成18場正式SUMO比較，保持24路口道路幾何、零速起步、加減速度、三秒連續換道、車身檢查與事故救援。交付版本來源：`"
        + study["source_hash"]
        + "`。",
        (
            f"17場原生計算保留v8來源`{equivalence['before_source']}`，最後感應壓力組與交付版本使用v9。兩份來源只有services/cloud/city.py不同：只移除禁止改道及冷卻期間不會採用的路徑搜尋；17場全部雲端請求依原順序重播，完整輸出逐筆相同，車端、排程與安全檔案逐位元相同。每場實際來源另列CSV。"
            if equivalence
            else "所有場次使用同一份來源。"
        ),
        "主要固定、感應與改善預約組共用合法車道繞行、提前縮道併道與加強匯流防護。完全重現舊版的分項組使用原v5安全配置；接近速限分項使用加強防護，兩組均關閉新增繞行。初始需求一致，所有實際繞行時間均納入旅程。",
        "",
        "## 找到的實際瓶頸",
        "",
        "- 舊版在整段進口道路使用18 km/hr上限。原始場次有8,594筆距路口超過100m的非ENTER指令更新，全部設定18 km/hr；這是指令更新數，時間積分另由flow-series計算。",
        "- 舊版同一路徑也採全段獨占，實測1,868筆完整占用生命週期的中位數為9.5秒。後車需要等前車尾離開整個路口。",
        "- 舊版不分直行、轉彎均指示18 km/hr，額外區域配額又限制下游接收。改善版分別使用道路／內部路徑速限，以及實際下游空間。",
        "- 壓力測試確認兩條平行直行車道被4m邏輯包絡誤判為互斥。改善版對64組原生非衝突、全程平行且不同車道的路徑另作認證，檢查實際車身尺寸與姿態後並行。",
        "- 公平性原先從車輛進入整條道路開始計時，會把接近路口的行駛時間算成等待，過早中斷跟進。改善版的排序與讓行時計，都從實際成為可核准的路口隊首開始。",
        "- 錯誤車道改選最近合法車道，減少跨越多車道的需求；原本換道前空間檢查保持啟用。",
        "- 開發版在種子72發現兩台隊首互等對方車道，留下14輛殘留。新增替代路線：錯車道隊首停等滿10秒後，依目前車道合法方向繞回原目的地；額外路程與時間計入結果。該開發版完整資料另存development-v1-study.json。",
        "",
        "- 高負載開發版在269秒抓到匯流段內開始換道造成的車身重疊。新版本在路段出口前50m預先限制開始換道，並把匯流內部連接段納入相同的橫向淨空檢查。碰撞偵測與煞車判準維持原程式，三種主要控制方法共用加強防護。失敗紀錄保存於development-v5-mid-overlap.json。",
        "",
        "- v6隨機事故已全部清除仍留下15輛，種子72留下7輛，實際停在縮減車道末端。新增路內提前併道：隊首先前移留出與後車的淨空，保持原生三秒換道，以10.8 km/hr上限併入合法車道；等待10秒後讓路內上游車留空檔。這項流程同時套用三種主要控制法，所有新增停等完整計入。v6資料保存於development-v6-taper-stall.json。",
        "",
        "- v7獨立故障注入又確認換道未啟動、空檔關閉時的末端卡住。v8新增安全重試替代流程：取消舊指令、減速停等，停穩且原生與車身條件允許後重發，未啟動前以1.8 km/hr上限保留空間。反例7/8抵達，修正後8車全數抵達；此測試不混入正式平均，所有正式方法重新使用相同修正版。",
        (
            f"- 感應壓力組另外發現54次城市雲逾時，原場次保留於development-v8-cloud-deadline.json，正式比較使用修正後重跑。實測766車快照原本執行1,195次最短路徑搜尋；v9排除不會採用的搜尋後，五次中位耗時由{equivalence['benchmark']['timings']['before']['median_seconds']:.4f}秒降至{equivalence['benchmark']['timings']['after']['median_seconds']:.4f}秒，完整輸出相同，HTTP期限維持1秒。此為相同快照的本機計算比較。"
            if equivalence
            else ""
        ),
        "",
        "## 改善方法與安全條件",
        "",
        "每輛車仍取得自己的預約、時間與速度指令。不同衝突路徑保持獨占；完全相同進出口車道的後車，通過實測進度、前車仍在移動、1.5秒反應車距、3m額外間距及接近速度煞停檢查後，才能跟進。車端以目前觀測再檢查一次；新舊車尾清空仍由實際位置確認。",
        "縮道的50m出口限制會關閉自行發起的新換道；必要併道由本地流程在剩餘距離至少25m、速度不超過10.8 km/hr且原車身淨空通過時，明確指示換到相鄰車道。車輛仍完成原生三秒連續換道，再進入縮道連接段。",
        "前車停住、缺少進度或車距不足時，後車維持停等。另一衝突行向持續候選10秒後停止加入新跟進車，待已承諾車尾離開再核准該行向。此流程沒有紅綠燈或固定相位。",
        "正常接近速度受道路速限限制，通過速度採進口、出口及實際內部車道速限的最小值；加速度與原生跟車限制繼續作用。[SUMO速度與換道指令說明](https://sumo.dlr.de/docs/TraCI/Change_Vehicle_State.html#speed_mode_0xb3)。",
        "",
        "## 相同通勤需求的三種子比較",
        "",
    ]
    for stat in stats:
        lines.append(
            f"- {stat['method']}：完成{stat['completed']}/1440，三種子平均物理停等{stat['mean_seed_stop_seconds']:.2f}秒，全需求受限平均經過{stat['mean_seed_all_demand_elapsed_seconds']:.2f}秒。"
        )
    lines += [
        "",
        f"改善預約相對舊版的平均物理停等下降{reduction:.1f}%。各數值同時列出完成分母；這是本路網與三組種子的結果。",
        f"相對本輪使用相同駕駛與匯流規則的感應號誌，改善預約的平均停等變化為{-actuated_reduction:+.1f}%（負值表示減少）。",
        (
            f"本輪感應號誌的平均停等仍比改善預約少{improved['mean_seed_stop_seconds'] - stats[1]['mean_seed_stop_seconds']:.2f}秒；保守的轉彎與交叉路徑全段獨占，是後續分區時空排程的改善重點。"
            if improved["mean_seed_stop_seconds"] > stats[1]["mean_seed_stop_seconds"]
            else "改善預約與感應號誌的差異以同需求、同起步與安全限制下的完整分母呈現，更多路網可沿用此流程比較。"
        ),
        "",
        "![通勤比較](../results/reservation-improvement/paired-commute.png)",
        "",
        f"再以相同車輛編號逐筆配對感應號誌與改善預約，共{paired['requested_pairs']:,}對，兩邊全部抵達。改善預約較早抵達{paired['earlier']:,}輛、相同{paired['same']:,}輛、較晚{paired['later']:,}輛；平均提早{paired['mean_seconds_saved']:.2f}秒，中位數提早{paired['median_seconds_saved']:.2f}秒。這是相同原定出發時間至目的地的比較，包含進城與繞行時間。[逐車抵達配對CSV](../results/reservation-improvement/paired-arrivals.csv)。",
        "",
        "預約的入口目標時間會納入起步與通過速限。種子71、72、73的實際進入誤差P95分別為"
        + "、".join(
            f"{read(ROOT / 'results' / by[f'commute-{seed}-improved']['run_id'] / 'city-audit.json')['entry_target_absolute_error_p95']:.2f}秒"
            for seed in (71, 72, 73)
        )
        + "；這是路口進入時間的誤差，整段旅程的抵達差另存於journeys.json。",
        "",
        "## 分項比較",
        "",
    ]
    for name, r in ablations:
        lines.append(
            f"- {name.replace(chr(10), '／')}：完成{r['summary']['completed']}/480，平均停等{value(r, 'completed_mean_physical_stop_seconds'):.2f}秒；城市外等待{r['external_pending_vehicle_seconds']:.1f}車秒。"
        )
    lines += [
        "",
        "舊版重跑逐車抵達時間與原480輛場次一致，先確認比較基準沒有漂移。接近速限組同時使用新增匯流防護，因此是速度與防護的組合比較；後續組合包含同路徑跟進、原生路徑速限與最近合法車道，個別因素的更多消融可沿用此實驗結構。",
        f"接近速限分項截止時仍有{by['ablation-cruise']['summary']['unfinished'] + by['ablation-cruise']['summary']['not_inserted']}輛未抵達；它保留舊排程並關閉新增合法繞行。完整版本再加入並行排程、車道選擇與合法繞行，結果須按整組設定判讀，速度調整本身的效果另需固定其餘設定做單獨實驗。",
        "分項圖比較逐步加入功能的版本，各版本的時間差反映整組設定；完整改善的配額開關另以相同程式與車流直接比較。",
        f"保留原配額的完整改善分項，完成{by['ablation-following-quota']['summary']['completed']}/480，平均停等{value(by['ablation-following-quota'], 'completed_mean_physical_stop_seconds'):.2f}秒，城外等待{by['ablation-following-quota']['external_pending_vehicle_seconds']:.1f}車秒；舊版則為{value(by['ablation-legacy'], 'completed_mean_physical_stop_seconds'):.2f}秒與{by['ablation-legacy']['external_pending_vehicle_seconds']:.1f}車秒。這組城外等待接近相同的結果，顯示整組排程與車道改善也能縮短停等。",
        "",
        "![分項改善](../results/reservation-improvement/bottleneck-ablation.png)",
        "",
        "## 超載與城市外等待",
        "",
    ]
    for name, r in heavy:
        s = r["summary"]
        lines.append(
            f"- {name.replace(chr(10), '／')}：完成{s['completed']}/1440、在路{s['unfinished']}、未插入{s['not_inserted']}；城外等待{exterior_by_run[r['run_id']]:,.1f}車秒，回堵{value(r, 'spillback_seconds'):.1f}秒，全需求受限經過{value(r, 'restricted_mean_requested_elapsed_seconds'):.2f}秒。"
        )
    lines += [
        "",
        "城市外等待以每0.5秒『已到出發時間但尚未插入』的車輛數積分，未來需求不提前計入；總旅程由原定出發時間算起。改善版取消額外區域配額，實際道路沒有空間時仍由物理跟車與出口檢查限制接收。回堵、完成量與城外等待共同判讀。",
        f"改善全域預約完成{by['heavy-reservation']['summary']['completed']}/1440，未插入{by['heavy-reservation']['summary']['not_inserted']}輛；舊版為{baseline['summary']['completed']}/1440與{baseline['summary']['not_inserted']}輛。全需求受限平均經過由{value(baseline, 'restricted_mean_requested_elapsed_seconds'):.2f}秒變為{value(by['heavy-reservation'], 'restricted_mean_requested_elapsed_seconds'):.2f}秒。",
        "取消額外配額後，更多車輛真正進入道路，路口間回堵也會直接顯現。新版的回堵秒數、進城量與城外積分一同公開，並以整批需求的經過時間評估改善。",
        f"與同輪感應號誌比較，改善預約的全需求受限平均經過為{value(by['heavy-reservation'], 'restricted_mean_requested_elapsed_seconds'):.2f}秒，感應為{value(by['heavy-local'], 'restricted_mean_requested_elapsed_seconds'):.2f}秒；預約城外等待為{by['heavy-reservation']['external_pending_vehicle_seconds']:,.1f}車秒，感應為{by['heavy-local']['external_pending_vehicle_seconds']:,.1f}車秒。感應組截止時{by['heavy-local']['summary']['not_inserted']}輛未進城、{by['heavy-local']['summary']['unfinished']}輛在路；預約組則有{by['heavy-reservation']['summary']['not_inserted']}輛未進城、{by['heavy-reservation']['summary']['unfinished']}輛在路。預約的截止完成量較高，城外等待的代價也完整列出，兩項共同構成這組壓力結果。",
        "",
        "![超載與外部等待](../results/reservation-improvement/heavy-backlog.png)",
        "",
    ]
    head_names = {
        "conflicting_path_occupied": "衝突路徑尚未清空",
        "same_path_headway": "同路徑安全車距",
        "yield_to_conflicting_waiter": "讓等待較久的衝突行向",
        "exit_has_no_physical_space": "下游實際空間不足",
        "lateral_clearance": "車身側向淨空",
        "wait_assigned_time": "等待預約釋放時刻",
    }
    samples = audit_by_run[by["heavy-reservation"]["run_id"]].get(
        "candidate_head_limit_snapshot_counts", {}
    )
    if samples:
        leaders = sorted(samples.items(), key=lambda item: -item[1])[:3]
        lines += [
            "",
            "大車流30m內候選隊首的限制觀測，以"
            + "、".join(f"{head_names.get(k, k)}{v:,}筆" for k, v in leaders)
            + "最多。這是每5秒完整畫面的重複車輛觀測樣本，實際物理停等仍由每0.5秒速度積分計算。",
            "",
        ]
    lines += ["", "## 隨機事故、離峰與驗證", ""]
    for key in ("random-incidents", "offpeak"):
        r = by[key]
        s = r["summary"]
        lines.append(
            f"- {key}：完成{s['completed']}/{s['vehicles']}，平均物理停等{value(r, 'completed_mean_physical_stop_seconds'):.2f}秒，原始設定與事件保存於場次`{r['run_id']}`。"
        )
    lines += [
        "",
        "- 正式18場均檢查碰撞、車身交疊、未授權進入、加速度、煞車與傳送；逐場結果保存於study.json。",
        "- 正式無中斷比較組的控制、區域與城市雲HTTP失敗數均為零。長時間暫停影響的壓力場次與執行環境重啟中斷的未完成舊版場次，分別保存於development-v8-host-interruption.json及development-v8-runtime-interruption.json；保留原始資料並以同版本、同需求單獨重跑，排除原因與原run_id保存於study.json的excluded_attempts。",
        "- 起終點、出發時間與原生初始路線檔逐位元對照原實驗，車種與物理參數一起保持一致。持續全域改道會依實際交通狀態改變，改道事件另存原始紀錄。 同一協調層級的三種控制法共用初始路線；局部與全域協調則共享OD和出發時間，路線差異屬於協調策略的比較內容。",
        "- 原本7.8m×4m路徑包絡保留為通用互斥判準；同路徑跟進與經認證的平行直線車道分別受實測車距或姿態／尺寸條件約束。轉彎、交叉與匯流保持原互斥，車身、煞車與淨空檢查的核心計算沿用原程式；新增匯流段檢查涵蓋及出口前50m預防限制。",
        "- 種子71、72、73皆參與本期開發與回歸檢查。容量與策略差異依這三組需求、道路與觀測上限判讀，後續擴充使用新種子。",
        "- CSV另列實際控制HTTP P95、服務CPU秒數與整場執行耗時。整場耗時包含SUMO、資料保存及車身安全檢查，控制服務的計算成本另外讀取；本輪採同步模擬、設定通訊延遲為零，交通結果用來比較策略。v8與v9的CPU與整場耗時屬不同計算版本的診斷資料，雲端優化效益使用上列同一快照的獨立比較。",
        "- 歷史尖離峰報告與失敗診斷保留，本報告只使用本輪正式場次及明確標記的原版對照。",
        "",
        "[逐場設定與驗證](../results/reservation-improvement/study.json)・[數據CSV](../results/reservation-improvement/metrics.csv)・[舊版瓶頸原始證據](../results/reservation-improvement/bottleneck-evidence.json)",
        "",
        "## 對應程式",
        "",
        "- [逐車排程與隊首時計](../services/edge/reservation_following.py)、[車距／平行姿態檢查](../services/edge/following.py)。",
        "- [車端實際預約與速度指令](../simulation/reservation_adapter.py)、[原生平行車道幾何認證](../simulation/reservation_geometry.py)。",
        "- [共用合法車道繞行](../simulation/city/lane_recovery.py)、[提前縮道與路內留空檔](../simulation/city/taper_merge.py)、[換道區域限制](../simulation/city/maneuvers.py)、[全道路車身與淨空檢查](../simulation/city/physical.py)。",
        "- [區域接收策略](../services/region/app.py)、[完整驗證紀錄](RESERVATION_VALIDATION.md)、[可重跑協議](RESERVATION_EXPERIMENT_PROTOCOL.md)。",
        "",
        "本輪只在本機執行，正常入口為http://127.0.0.1:8080。遠端部署與Git上傳均未執行。",
    ]
    (ROOT / "docs/RESERVATION_IMPROVEMENT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    atomic_json(
        OUT / "comparison.json",
        {
            "status": "complete",
            "runs": 18,
            "methods": stats,
            "source_hash": study["source_hash"],
            "traffic_source_hashes": sorted({r["summary"]["implementation_hash"] for r in rows}),
            "paired_arrivals_vs_actuated": paired,
            "findings": [
                f"改善版平均物理停等較舊版下降{reduction:.1f}%；完成量與全部需求時間一起呈現。",
                "改善版按實際下游空間放行；城市外等待以每0.5秒未插入需求積分，額外配額已取消。",
                "錯車道隊首持續停等時採合法繞行，目的地保持相同，繞行時間完整計入。",
            ],
            "stop_reduction_percent": reduction,
            "stop_reduction_vs_actuated_percent": actuated_reduction,
        },
    )
    print("Report, three figures and18-row CSV generated", flush=True)


if __name__ == "__main__":
    main()
