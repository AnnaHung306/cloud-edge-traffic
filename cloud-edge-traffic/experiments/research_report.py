"""Analyse saved experiments; export honest three-question answers and standalone figures."""

import csv
import json
import math
import statistics
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/research"
FONT = FontProperties(fname="C:/Windows/Fonts/msjh.ttc")
NAMES = {"local": "單口獨立", "regional": "區域協調", "global": "全域＋區域"}
COLOURS = {"local": "#ce9139", "regional": "#268b87", "global": "#397fb2"}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def mean(values):
    return statistics.mean(values)


def p95(values):
    return sorted(values)[max(0, math.ceil(len(values) * 0.95) - 1)]


def csv_write(name, rows):
    with (OUT / name).open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def tidy(ax):
    ax.grid(axis="y", alpha=0.18)
    ax.spines[["top", "right"]].set_visible(False)


def main():
    native, compute = read(OUT / "native.json"), read(OUT / "compute.json")
    assert native["status"] == compute["status"] == "complete"
    assert compute["all_output_hashes_match"]
    all_runs = native["runs"]
    q1 = [r for r in all_runs if r["group"] == "q1"]
    hashes = {r["summary"]["implementation_hash"] for r in all_runs}
    assert len(hashes) == 1
    source_hash = next(iter(hashes))
    native_rows = []
    for r in all_runs:
        s = r["summary"]
        native_rows.append(
            {
                "run_id": r["run_id"],
                "group": r["group"],
                "seed": s["seed"],
                "policy": s["coordination"],
                "planner_location": s["planner_location"],
                "delay_model": s["cloud_delay_model"],
                "delay_seconds": s["cloud_delay_seconds"],
                "peak_active": s["peak_active"],
                "simulation_seconds": s["simulation_seconds"],
                "cloud_failures": s["cloud_failures"],
                "region_failures": s["region_failures"],
                "completed": s["completed"],
                "unfinished": s["unfinished"],
                "not_inserted": s["not_inserted"],
                "mean_wait_seconds": s["mean_wait_seconds"],
                "p95_wait_seconds": s["p95_wait_seconds"],
                "arrival_spread_p95_seconds": s["arrival_metrics"]["arrival_spread_p95_seconds"],
                "applied_cloud_plans": s.get("applied_cloud_plans", 0),
                "expired_cloud_plans": s.get("expired_cloud_plans", 0),
                "mean_applied_plan_age_seconds": s["mean_applied_plan_age_seconds"],
                "loop_wall_seconds": s["wall_seconds"],
                "setup_seconds": s["setup_seconds"],
                "cloud_payload_bytes": s["cloud_request_bytes"],
                "region_payload_bytes": s["region_request_bytes"],
                "demand_sha256": r["demand_sha256"],
                "source_hash": source_hash,
            }
        )
    csv_write("native.csv", native_rows)
    policies = {
        mode: [r["summary"] for r in q1 if r["config"]["coordination"] == mode] for mode in NAMES
    }
    policy_means = {
        mode: {
            "wait": mean(s["mean_wait_seconds"] for s in rows),
            "spread": mean(s["arrival_metrics"]["arrival_spread_p95_seconds"] for s in rows),
        }
        for mode, rows in policies.items()
    }
    wait_delta = 100 * (policy_means["global"]["wait"] / policy_means["local"]["wait"] - 1)
    fig, axes = plt.subplots(1, 2, figsize=(12, 5), layout="constrained")
    for seed in (57, 58, 59):
        summaries = {
            r["config"]["coordination"]: r["summary"] for r in q1 if r["config"]["seed"] == seed
        }
        for ax, key in ((axes[0], "mean_wait_seconds"), (axes[1], "arrival_spread_p95_seconds")):
            values = [
                summaries[m][key] if key in summaries[m] else summaries[m]["arrival_metrics"][key]
                for m in NAMES
            ]
            ax.plot(range(3), values, "o-", label=f"seed {seed}", alpha=0.8)
            ax.set_xticks(range(3), list(NAMES.values()), fontproperties=FONT)
    for ax, title in zip(axes, ("平均停等（秒）", "同OD同批次抵達差 P95（秒）")):
        ax.set_title(title, fontproperties=FONT)
        tidy(ax)
        ax.legend(frameon=False)
    fig.suptitle("相同需求的三組配對實驗：24口、160車、無故障控制組", fontproperties=FONT)
    fig.savefig(OUT / "policy-comparison.png", dpi=160)
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(10, 5), layout="constrained")
    bottom = [0, 0, 0]
    stages = [
        ("sumo_step", "SUMO步進", "#397fb2"),
        ("city_update", "全域更新・含HTTP及保存", "#268b87"),
        ("region_control", "區域控制HTTP", "#ce9139"),
        (None, "其他檢查與紀錄", "#8e94a5"),
    ]
    for name, label, colour in stages:
        values = []
        for mode in NAMES:
            values.append(
                mean(
                    s["stage_profile"]["wall_seconds"].get(name, 0)
                    if name
                    else s["wall_seconds"]
                    - sum(
                        s["stage_profile"]["wall_seconds"].get(k, 0)
                        for k in ("sumo_step", "city_update", "region_control")
                    )
                    for s in policies[mode]
                )
            )
        ax.bar(range(3), values, bottom=bottom, label=label, color=colour)
        bottom = [a + b for a, b in zip(bottom, values)]
    ax.set_xticks(range(3), list(NAMES.values()), fontproperties=FONT)
    ax.set_ylabel("電腦經過時間（秒）", fontproperties=FONT)
    ax.set_title("耗時分解：三組種子平均，初始化另計", fontproperties=FONT)
    ax.legend(prop=FONT, frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.12), ncol=2)
    tidy(ax)
    fig.savefig(OUT / "stage-profile.png", dpi=160)
    plt.close(fig)
    component = compute["component"]
    csv_write(
        "component.csv",
        [
            {
                "method": r["method"],
                "trips": r["trips"],
                "repeat": r["repeat"],
                "seconds": r["seconds"],
            }
            for r in component
        ],
    )
    fig, ax = plt.subplots(figsize=(10, 5), layout="constrained")
    methods = {
        "direct": "本機規劃核心",
        "host-http": "本機HTTP與保存",
        "container-worker": "容器worker與佇列",
    }
    component_stats = {}
    for method, label in methods.items():
        stats = []
        for n in (200, 500, 1000, 2000):
            values = [
                r["seconds"] * 1000 for r in component if r["method"] == method and r["trips"] == n
            ]
            stats.append(statistics.median(values))
            component_stats[f"{method}:{n}"] = {
                "p50_ms": statistics.median(values),
                "p95_ms": p95(values),
            }
        ax.plot((200, 500, 1000, 2000), stats, "o-", label=label)
    ax.set_xticks((200, 500, 1000, 2000))
    ax.set_xlabel("每個工作的初始旅程筆數", fontproperties=FONT)
    ax.set_ylabel("P50完整回覆時間（毫秒，對數軸）", fontproperties=FONT)
    ax.set_yscale("log")
    ax.set_title("相同規劃輸出：核心、HTTP與worker服務成本", fontproperties=FONT)
    ax.legend(prop=FONT, frameon=False)
    tidy(ax)
    fig.savefig(OUT / "service-overhead.png", dpi=160)
    plt.close(fig)
    replay_stats = {
        m: {
            "p50_ms": statistics.median(
                r["seconds"] * 1000 for r in compute["update_replay"] if r["method"] == m
            ),
            "p95_ms": p95(
                [r["seconds"] * 1000 for r in compute["update_replay"] if r["method"] == m]
            ),
        }
        for m in ("direct-update", "host-http-update", "container-http-update")
    }
    baseline = next(
        r for r in q1 if r["config"]["seed"] == 57 and r["config"]["coordination"] == "global"
    )
    placement = next(r for r in all_runs if r["group"] == "q2-worker-configured")
    delay_runs = [baseline, placement] + [
        r for r in all_runs if r["group"] in ("q2-delay", "q2-worker-measured")
    ]
    fig, axes = plt.subplots(1, 2, figsize=(12, 5), layout="constrained")
    labels = ["主機・設定0秒", "容器・設定0秒", "主機・設定2秒", "主機・設定20秒", "容器實測HTTP"]
    positions = range(len(delay_runs))
    axes[0].bar(positions, [r["summary"]["mean_wait_seconds"] for r in delay_runs], color="#397fb2")
    axes[0].set_title("實際平均停等（秒）", fontproperties=FONT)
    bottom = [0] * len(delay_runs)
    for key, label, colour in (
        ("applied_cloud_plans", "套用", "#268b87"),
        ("expired_cloud_plans", "過期", "#ce9139"),
        (None, "結束時仍在途", "#8e94a5"),
    ):
        values = [
            r["summary"].get(key, 0)
            if key
            else r["summary"].get("global_updates", 0)
            - r["summary"].get("applied_cloud_plans", 0)
            - r["summary"].get("expired_cloud_plans", 0)
            for r in delay_runs
        ]
        axes[1].bar(positions, values, bottom=bottom, label=label, color=colour)
        bottom = [a + b for a, b in zip(bottom, values)]
    axes[1].set_title("全域回覆實際使用情形（輪）", fontproperties=FONT)
    axes[1].legend(prop=FONT, frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.28), ncol=3)
    for ax in axes:
        ax.set_xticks(positions, labels, fontproperties=FONT, rotation=20)
        tidy(ax)
    fig.suptitle("閉迴路延遲實驗：0.5秒步長；容器位於同一電腦", fontproperties=FONT)
    fig.savefig(OUT / "delay-effects.png", dpi=160)
    plt.close(fig)
    scaling = compute["scaling"]
    csv_write(
        "scaling.csv",
        [
            {
                k: r[k]
                for k in (
                    "family",
                    "replicas",
                    "per_worker_cpu_limit",
                    "total_worker_cpu_limit",
                    "control_cpu_limit",
                    "repeat",
                    "seconds",
                    "jobs_per_second",
                    "worker_compute_cpu_seconds",
                )
            }
            for r in scaling
        ],
    )
    ref = mean(r["seconds"] for r in scaling if r["replicas"] == 1)
    scaling_stats = []
    fig, ax = plt.subplots(figsize=(10, 5), layout="constrained")
    for family, label, colour in (
        ("more-worker-cpu", "每個worker上限1vCPU", "#397fb2"),
        ("fixed-total-worker-cpu", "總worker上限1vCPU", "#ce9139"),
    ):
        x, y = [], []
        for count in (1, 2, 4):
            rows = [
                r
                for r in scaling
                if r["replicas"] == count and (r["family"] == family or count == 1)
            ]
            duration = mean(r["seconds"] for r in rows)
            scaling_stats.append(
                {
                    "family": family,
                    "replicas": count,
                    "mean_batch_seconds": duration,
                    "mean_jobs_per_second": mean(r["jobs_per_second"] for r in rows),
                    "speedup": ref / duration,
                    "worker_cpu_limit": rows[0]["total_worker_cpu_limit"],
                    "control_cpu_limit": 1,
                    "mean_submission_fraction": mean(
                        r["submission_seconds"] / r["seconds"] for r in rows
                    ),
                    "mean_worker_cpu_vcpu": mean(
                        r["worker_compute_cpu_seconds"] / r["seconds"] for r in rows
                    ),
                    "min_used_workers": min(len(r["used_workers"]) for r in rows),
                    "max_used_workers": max(len(r["used_workers"]) for r in rows),
                }
            )
            x.append(count)
            y.append(mean(r["jobs_per_second"] for r in rows))
        ax.plot(x, y, "o-", label=label, color=colour)
    ax.set_xticks((1, 2, 4))
    ax.set_xlabel("worker副本數", fontproperties=FONT)
    ax.set_ylabel("每秒完成工作數", fontproperties=FONT)
    ax.set_title("每批12個獨立工作・每個工作2000筆初始規劃・各三批", fontproperties=FONT)
    ax.legend(prop=FONT, frameon=False)
    tidy(ax)
    fig.savefig(OUT / "worker-scaling.png", dpi=160)
    plt.close(fig)
    more4 = next(
        r for r in scaling_stats if r["family"] == "more-worker-cpu" and r["replicas"] == 4
    )
    fixed4 = next(
        r for r in scaling_stats if r["family"] == "fixed-total-worker-cpu" and r["replicas"] == 4
    )
    q1_lines = [
        f"三組配對種子、每場160筆需求：全域平均停等{policy_means['global']['wait']:.3f}秒，單口獨立{policy_means['local']['wait']:.3f}秒，相對變化{wait_delta:+.2f}%。",
        f"同批次抵達差P95的跨種子平均：單口{policy_means['local']['spread']:.3f}秒、區域{policy_means['regional']['spread']:.3f}秒、全域{policy_means['global']['spread']:.3f}秒。等待與抵達一致性分開判讀。",
    ]
    paired_deltas = []
    for seed in (57, 58, 59):
        rows = {
            r["config"]["coordination"]: r["summary"] for r in q1 if r["config"]["seed"] == seed
        }
        paired_deltas.append(
            {
                "seed": seed,
                "wait_seconds": rows["global"]["mean_wait_seconds"]
                - rows["local"]["mean_wait_seconds"],
                "spread_p95_seconds": rows["global"]["arrival_metrics"][
                    "arrival_spread_p95_seconds"
                ]
                - rows["local"]["arrival_metrics"]["arrival_spread_p95_seconds"],
            }
        )
    total_cohorts = sum(s["arrival_metrics"]["comparable_cohorts"] for s in policies["global"])
    within60 = sum(s["arrival_metrics"]["within_60_cohorts"] for s in policies["global"])
    q1_lines += [
        f"全域模式完整可比較批次中，抵達差60秒內為{within60}/{total_cohorts}組；目前仍需加入抵達一致性的控制條件。"
    ]
    q2_lines = [
        f"真實高車量摘要重播P50：核心{replay_stats['direct-update']['p50_ms']:.2f}ms，本機HTTP與保存{replay_stats['host-http-update']['p50_ms']:.2f}ms，容器HTTP與保存{replay_stats['container-http-update']['p50_ms']:.2f}ms。",
        "容器與Windows程序位於同一台電腦。這組量到部署流程及檔案系統等整體差異，遠端網路與雲端硬體另行驗證。",
        "設定延遲與實測HTTP延遲已納入模擬時間，過期及已不適用的路線指示分開計數。",
    ]
    q3_lines = [
        f"每個worker上限1vCPU時，4副本整批平均{more4['mean_batch_seconds']:.3f}秒，相對1副本速度比{more4['speedup']:.2f}倍。",
        f"總worker上限固定1vCPU時，4副本速度比{fixed4['speedup']:.2f}倍。控制服務另固定上限1vCPU，副本數與總資源分開比較。",
        "工作內容是獨立的初始路線規劃；每個工作2000筆旅程，與SUMO同時在路車數分開統計。",
    ]
    storage = read(OUT / "storage.json")
    q3_lines += [
        f"4副本增加資源組實際使用{more4['min_used_workers']}至{more4['max_used_workers']}個worker，提交工作占整批時間平均{more4['mean_submission_fraction']:.1%}。"
    ]
    comparison = {
        "status": "complete",
        "source_hash": source_hash,
        "environment": compute["environment"]["location"],
        "remote_cloud_measured": False,
        "answers": [
            {"title": "一・全域資訊的交通效果", "lines": q1_lines},
            {"title": "二・部署位置與延遲", "lines": q2_lines},
            {"title": "三・worker與CPU資源擴展", "lines": q3_lines},
        ],
        "policy_means": policy_means,
        "paired_deltas": paired_deltas,
        "component_stats": component_stats,
        "update_replay_stats": replay_stats,
        "scaling_stats": scaling_stats,
        "native_run_ids": [r["run_id"] for r in all_runs],
        "storage_diagnostic": storage,
        "native_completed": sum(r["summary"]["completed"] for r in all_runs),
        "native_cloud_failures": sum(r["summary"]["cloud_failures"] for r in all_runs),
    }
    (OUT / "comparison.json.tmp").write_text(
        json.dumps(comparison, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (OUT / "comparison.json.tmp").replace(OUT / "comparison.json")
    lines = [
        "# 雲邊交通：三個研究問題的實測回答",
        "",
        "本頁由保存的原生SUMO與容器工作資料產生。正式遠端雲端尚未部署，所有容器均位於同一台電腦。實驗協議見[CLOUD_EXPERIMENT_PROTOCOL.md](CLOUD_EXPERIMENT_PROTOCOL.md)，上雲方式見[CLOUD_DEPLOYMENT.md](CLOUD_DEPLOYMENT.md)。",
        "",
        "歷史版本說明：本頁停等使用原生waitingTime，SUMO排除排定停車。新一輪依實際速度每0.5秒累計完整停等，見[尖離峰配對協議](PEAK_EXPERIMENT_PROTOCOL.md)。本頁舊交通停等作歷史紀錄；CPU、HTTP及worker量測維持各自定義。",
        "",
        f"來源快照：`{source_hash}`。三組車流種子、九場策略比較，加上四場延遲／容器閉迴路；每場保存需求雜湊、完成數、安全檢查、原生旅程及分段耗時。",
        "",
        "## 一、全域資訊能改善多少交通表現？",
        "",
        *q1_lines,
        "",
        "![配對交通結果](../results/research/policy-comparison.png)",
        "",
    ]
    for mode, policy_name in NAMES.items():
        for s in policies[mode]:
            lines += [
                f"- 種子{s['seed']}・{policy_name}：完成{s['completed']}/160，未完成{s['unfinished']}、未插入{s['not_inserted']}；平均停等{s['mean_wait_seconds']}秒，批次抵達差P95 {s['arrival_metrics']['arrival_spread_p95_seconds']}秒。"
            ]
    lines += [
        "",
        "三組種子提供初步方向，結果同時保留個別差異。正式研究再增加種子與車流範圍，讓策略效果具有更完整的比較基礎。",
        "",
        "![分段耗時](../results/research/stage-profile.png)",
        "",
        "全域更新的時間包含計算、HTTP、資料保存與本機處理；SUMO步進另行量測。交通策略結果與程式執行速度分開解讀。",
        "",
        "## 二、相同方法放在哪裡比較合適？",
        "",
        *q2_lines,
        "",
        "![服務成本](../results/research/service-overhead.png)",
        "",
        "每個需求量暖機後量測五次，三種初始規劃輸出雜湊一致。純核心、HTTP含保存、worker含佇列具有不同的服務成本。Windows與Docker Linux也具有不同的CPU排程和檔案系統環境，數字支持本機部署比較。",
        "",
        "![延遲閉迴路](../results/research/delay-effects.png)",
        "",
    ]
    for r, label in zip(delay_runs, labels):
        s = r["summary"]
        lines += [
            f"- {label}：平均停等{s['mean_wait_seconds']}秒，套用{s.get('applied_cloud_plans', 0)}輪、過期{s.get('expired_cloud_plans', 0)}輪，平均套用時資訊年齡{s['mean_applied_plan_age_seconds']}秒；完成{s['completed']}/160。"
        ]
    lines += [
        "",
        "20秒延遲大於目前15秒計畫有效期限，可觀察到過期處理與區域繼續運作。實測HTTP組包含該次本機容器回覆耗時，依0.5秒步長向上量化；初始規劃於車流啟動前同步完成。",
        "",
        "## 三、增加資源或副本是否有幫助？",
        "",
        *q3_lines,
        "",
        "![worker擴展](../results/research/worker-scaling.png)",
        "",
    ]
    for r in scaling_stats:
        lines += [
            f"- {r['family']}・{r['replicas']}副本：worker總上限{r['worker_cpu_limit']}vCPU，平均{r['mean_batch_seconds']:.3f}秒／批，{r['mean_jobs_per_second']:.3f}工作／秒，速度比{r['speedup']:.3f}倍。"
        ]
    lines += [
        "",
        "各條件三批，每批十二個相同輸入的獨立工作；結果雜湊全部一致，失敗、重試及worker身分逐筆保存。1副本基準在兩組資源比較中共用，避免重複計算同一條件。",
        "",
        "速度提升若小於副本增加比例，可從等待、提交時間、worker核心耗時與控制服務負擔繼續查找瓶頸。擴展結果呈現目前整套流程的實際效益。",
        "",
        "## 可查證的資料與目前界線",
        "",
        "- [原生場次JSON](../results/research/native.json)、[原生CSV](../results/research/native.csv)。",
        "- [容器與工作JSON](../results/research/compute.json)、[服務CSV](../results/research/component.csv)、[擴展CSV](../results/research/scaling.csv)。",
        "- [正常網頁讀取用JSON](../results/research/comparison.json)，正常首頁的「三個研究問題的實測比較」直接讀取此檔。",
        "",
        "目前worker擴展處理獨立初始規劃，單一城市的持續全域狀態仍由一個控制程序負責。每個CPU配額是使用上限，實際CPU秒與容量指標分開保存；遠端費用依平台實際帳單評估。",
        "",
        "Windows主機Python：`"
        + compute["environment"]["python"]
        + "`；Linux worker Python：`"
        + compute["environment"]["worker_python"].replace("\n", " ")
        + "`。",
        "",
        "本輪保留本機環境，雲端發布套件與部署設計已準備；公開DNS、TLS、跨網路延遲、平台資源與費用在實際部署時驗證。",
        "",
        "分支codex/traffic-stage2，尚未建立遠端與PR；本輪未上傳或部署到遠端平台。",
        "",
    ]
    lines += [
        "## 量測時修正的保存瓶頸",
        "",
        f"同一批原生回報、各15次：舊流程平均{storage['methods']['legacy_transactions']['mean_ms']:.2f}ms，批次交易平均{storage['methods']['batched_transaction']['mean_ms']:.2f}ms。舊流程將多個路口逐一提交交易，正式比較已在修正後以同種子重跑，HTTP期限維持一秒。這項診斷與策略效果分開保存。",
        "",
        "worker CPU秒涵蓋規劃核心，HTTP、序列化與保存成本由完整回覆耗時呈現。peak_rss_mb為worker程序啟動以來的峰值，與單筆工作增量分開解讀。CPU配額是上限；副本增加後實際有多少worker取得工作，也保存在原始批次紀錄。",
        "",
        "工作批次各條件連續重複三次，順序保存在compute.json；本輪為初步比較，後續正式研究可增加種子、隨機化條件順序及重複次數。",
        "",
    ]
    (ROOT / "docs/CLOUD_RESEARCH_RESULTS.md").write_text("\n".join(lines), encoding="utf-8")
    print(
        json.dumps(
            {"policy_means": policy_means, "replay": replay_stats, "scaling": scaling_stats},
            ensure_ascii=False,
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
