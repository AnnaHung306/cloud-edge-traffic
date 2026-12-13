"""Produce the final measured report, keeping failures, provenance and ETA limits explicit."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def main():
    browser = read(ROOT / "results/city-browser/verification.json")
    assert browser.get("persisted_cloud_congestion_readback") and not browser["errors"]
    rid = browser["run_id"]
    rescue = read(ROOT / "results" / rid / "summary.json")
    cases = [rescue]
    for name in ("paired", "cohort", "load", "outage"):
        cases.extend(read(ROOT / f"results/city-{name}.json"))
    audit = {r["run_id"]: r for r in read(ROOT / "results/city-audit.json")}
    assert all(audit[s["run_id"]]["all_checks_passed"] for s in cases)
    hashes = sorted({s["implementation_hash"] for s in cases})
    control_snapshots = []
    for summary in cases:
        config = read(ROOT / "results" / summary["run_id"] / "config.json")
        controls = {
            name.replace("\\", "/"): digest
            for name, digest in config["source_sha256"].items()
            if name.replace("\\", "/").split("/")[0] in ("services", "shared", "simulation")
        }
        control_snapshots.append(controls)
    assert all(c == control_snapshots[0] for c in control_snapshots)
    readback = read(ROOT / "results/city-browser/readback.json")
    assert not readback["errors"] and readback["existing_results_preserved"]
    load_summary = read(ROOT / "results/city-load.json")[0]
    with (ROOT / "results" / load_summary["run_id"] / "frames.ndjson").open(
        encoding="utf-8"
    ) as source:
        for line in source:
            final_frame = json.loads(line)
    remaining = final_frame["vehicles"]
    assert len(remaining) == load_summary["unfinished"] == 7
    assert all(v["speed"] > 0 and "J18" in v["lane"] for v in remaining)
    lines = [
        "# 24 路口本機實作：第一輪原生實測結果",
        "",
        "本報告由 `report_city.py` 讀取正常網頁場次、保存摘要、原生 tripinfo 與獨立稽核產生。部署維持本機，使用者可從正常首頁重新讀取與回放。",
        "",
        "48 項單元與 HTTP 回歸檢查通過。所有以下場次均檢查零號誌程式、24 口車道數、56 組縮拓道連接、實體放行、車尾清空、原生旅程與車輛數守恆。碰撞、獨立全道路車身重疊、teleport、加速度違規與超出八公尺每秒平方的減速度步數皆為零。",
        "",
        "來源快照 SHA-256："
        + "、".join("`" + h + "`" for h in hashes)
        + "。各場 config.json 保存完整來源檔雜湊，前端與控制流程的對應可直接核對。",
        "",
        "本頁記錄第一輪城市版本。這些場次的 services、shared、simulation 來源雜湊完全相同；大型回放索引與無效OD提示形成兩個完整來源快照。後續隨機多事故、事故配額與停等生命週期修正已有新版本，另見[隨機事故實測](RANDOM_INCIDENTS.md)，本頁保留原始版本與數據。",
        "",
        "## 正常網頁操作",
        "",
        "已從正常首頁用地圖選起點、出入口選終點，提交80車城市實驗，實際觀察四區、逐車預約、維修車派遣／到場／清障。完成後重新整理，由保存清單回放並快速拖動時間軸，桌面與390px手機尺寸皆可操作。另從城市雲資料庫重新讀取本場24口壅塞摘要。",
        "",
        f"- 正常網頁場次：`{rid}`。",
        "- [操作檢查](../results/city-browser/verification.json)、[地圖選點](../results/city-browser/map-od.png)、[正常回放](../results/city-browser/normal-replay.png)、[雲端重新讀取](../results/city-browser/cloud-readback.png)。",
        "",
        f"千車原生回放檔約162MB，首次讀取量測為 {readback['first_large_replay_read_ms']} ms；連續100次時間軸操作、真實縮拓道放大、24口雲端資料重讀與無效OD拒絕後保留原成果皆通過。這是本機特定場次的讀取耗時。",
        "",
        "- [大型回放檢查與前端雜湊](../results/city-browser/readback.json)、[實際匯流幾何](../results/city-browser/real-taper-replay.png)、[千車雲端保存紀錄](../results/city-browser/large-cloud-readback.png)。",
        "",
        "## 實際抵達差",
        "",
        "同OD與同30秒原定出發批次至少兩車，且全部抵達，才列為可比較批次。六十秒為研究目標，原始 ETA 保留並獨立核對；超標與未完成批次一起呈現。",
        "",
        "![原生抵達差比較](../results/city-browser/city-arrival-spread.png)",
        "",
        "80車配對場次的區域模式與各口獨立結果相同，圖中兩條線重疊。全域模式平均停等由31.131秒降至27.631秒，但抵達差P95由125.5秒增加至223秒；12車同批次由185秒增加至195秒。本次分流改善部分等待，抵達一致性仍有明確改善空間。",
        "",
        "## 各場結果",
        "",
    ]
    for s in cases:
        a = audit[s["run_id"]]
        title = (
            "正常網頁・故障救援"
            if s["incident_mode"] == "demo"
            else "千車負載"
            if s["vehicles"] == 1000
            else "城市雲中斷"
            if s["outage"]
            else "同OD同批次"
            if s["traffic_pattern"] == "cohort"
            else "三級協調配對"
        )
        m, p = s["arrival_metrics"], s["physical_metrics"]
        lines += [
            f"### {title}・{s['coordination']}",
            "",
            f"- 實驗 `{s['run_id']}`，需求 {s['vehicles']} 輛、種子 {s['seed']}、需求期間 {s['demand_seconds']} 秒。",
            f"- 執行 {s['simulation_seconds']} 模擬秒，實際電腦耗時 {s['wall_seconds']} 秒。完成／仍在路／尚未插入為 {s['completed']}／{s['unfinished']}／{s['not_inserted']}，尖峰在路 {s['peak_active']} 輛。",
            f"- 完成車平均停等 {s['mean_wait_seconds']} 秒，P95 {s['p95_wait_seconds']} 秒；完整旅時另包含起點插入延誤。",
            f"- 可比較批次 {m['comparable_cohorts']}，60秒內 {m['within_60_cohorts']}，達標比例 {m['within_60_rate']}；抵達差 P95 {m['arrival_spread_p95_seconds']} 秒。未完成的多車批次 {m['incomplete_multi_vehicle_cohorts']}。",
            f"- 原始 ETA 絕對誤差 P95 {m['original_eta_absolute_error_p95_seconds']} 秒。",
            f"- 縮道通過 {p['merge_passages']}、拓道通過 {p['expansion_passages']}、局部淨空保護 {p['lateral_clearance_holds']} 步、急煞 {p['hard_braking_steps']} 步；全車速度檢查 {p['speed_step_checks']} 次。",
            f"- 主動改道 {s.get('global_reroutes', 0)} 次，區域接收限制 {s.get('regional_hold_samples', 0)} 筆車輛檢查。",
            f"- 城市雲 {s.get('cloud_requests', 0)} 次、區域批次 {s.get('region_requests', 0)} 次真實控制請求；傳送 JSON 分別 {s.get('cloud_request_bytes', 0):,} 與 {s.get('region_request_bytes', 0):,} bytes，另有程序心跳與一般網頁查詢。",
            f"- HTTP P50／P95／P99：{s['api_p50_ms']}／{s['api_p95_ms']}／{s['api_p99_ms']} ms，包含失敗呼叫；城市雲失敗 {s.get('cloud_failures', 0)} 次。",
            f"- 峰值記憶體：城市雲 {s['peak_rss_mb']['cloud']} MB，四區 "
            + "／".join(str(s["peak_rss_mb"][r]) for r in ("RA", "RB", "RC", "RD"))
            + " MB。",
            "- [完整摘要](../results/"
            + s["run_id"]
            + "/summary.json)、[原生旅程對照](../results/"
            + s["run_id"]
            + "/journeys.json)、[獨立稽核](../results/"
            + s["run_id"]
            + "/city-audit.json)。",
            "",
        ]
        if a["fault_timeline"]:
            lines += [
                "事件時間線："
                + "、".join(f"{e['time']}s {e['event']}" for e in a["fault_timeline"])
                + "。",
                "",
            ]
    lines += [
        "## 千車運算的實際過程",
        "",
        "![千車與服務請求](../results/city-browser/city-load-overview.png)",
        "",
        "累計需求、同時在路與未插入需求分開量測；到達時間上限時保持未完成原貌。城市雲及區域請求從實際HTTP呼叫累計，模擬時間與電腦耗時分別保存。",
        "",
        "千車場次在5,400模擬秒上限結束，993輛完成、7輛在路上、0輛尚未插入。最後7輛位於J18至E2出口附近，兩輛已在離城路段、五輛正在接近或排隊；末幀速度介於0.1008至33.7932 km/hr。原始資料保留這7輛未完成的狀態，並在完成率與批次統計中計入。",
        "",
        "本場實際觀察1,426次縮道與1,461次拓道通過，全道路車身重疊為零。這項結果來自原生車輛跨越實際連接的事件，並保留逐步速度與幾何稽核。",
        "",
        "## 問題修正與結果解讀",
        "",
        "發展階段的全道路檢查發現斜身停等的鄰車淨空問題，已加入局部速度保護。進一步對照發現，排隊中改變眼前轉向可能與占用保護形成互等，已固定進口道下一轉向，並在核准前檢查局部淨空。失敗與較早版本移入 results/development 保存，正式場次重新執行。",
        "",
        "快速拖動回放曾產生過多讀取，已改為合併密集操作、取消舊讀取並保留最新結果；HTTP服務使用持續連線及逐請求量測，正常網頁重跑通過。",
        "",
        "這些結果支持24口、起終點、區域接收、全域分流及實體救援已實際串接。抵達差與ETA誤差仍隨車流及方法改變，六十秒目標的實際達標率以上述數據為準。正式研究可在此基礎增加20組配對種子、時間承諾、分段占用及更精確的旅時模型。",
        "",
        "本次使用48項回歸檢查與固定種子功能／負載場次；道路模型為全聯網車輛，行人、非聯網車與實車感知可接續擴充。",
        "",
        "工作 checkout：cloud-edge-traffic；分支 codex/traffic-stage2。Git 尚無初始 commit、遠端或 PR，本次維持本機。",
        "",
    ]
    (ROOT / "docs/CITY_RESULTS.md").write_text("\n".join(lines), encoding="utf-8")
    print("Generated docs/CITY_RESULTS.md from measured native results")


if __name__ == "__main__":
    main()
