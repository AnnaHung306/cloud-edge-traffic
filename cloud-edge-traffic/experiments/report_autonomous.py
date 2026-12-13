"""Generate a concise reproducible report from saved summaries and independent audits."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    audits = json.loads((ROOT / "results/autonomous-audit.json").read_text(encoding="utf-8"))
    browser = json.loads(
        (ROOT / "results/autonomous-browser/verification.json").read_text(encoding="utf-8")
    )
    readback = json.loads(
        (ROOT / "results/autonomous-browser/readback.json").read_text(encoding="utf-8")
    )
    assert len(audits) == 5 and all(a["all_safety_checks_passed"] for a in audits)
    assert not browser["errors"] and not readback["errors"]
    lines = [
        "# 無號誌逐車預約：本機實測紀錄",
        "",
        (
            "資料來源為正常應用實際啟動的 SUMO 1.29.0、四個路側與城市雲程序。"
            "本報告由 `experiments/report_autonomous.py` 讀取保存摘要與獨立稽核產生。"
        ),
        "",
        "共同運算來源快照：`" + audits[0]["implementation_hash"] + "`。"
        "各場 `config.json` 保存載入時的模組雜湊。運算來源在這五場期間保持一致；"
        "之後的前端預約編號顯示與回放請求修正，另以 `readback.json` 的前端 SHA-256 記錄並操作驗證。",
        "",
        (
            "37 項單元及 HTTP 回歸測試通過。五場均核對零號誌程式、"
            "每方向三／二／一車道、車身占用、有效預約與實際入口對應。"
            "原生碰撞、獨立車身重疊、teleport、加速度違規、未授權進入均為零。"
        ),
        "",
    ]
    for a in audits:
        s = json.loads(
            (ROOT / "results" / a["run_id"] / "summary.json").read_text(encoding="utf-8")
        )
        title = (
            "相容右轉並行"
            if a["flow_case"] == "parallel_right"
            else "交叉直行錯開"
            if a["flow_case"] == "crossing"
            else "180 車故障救援"
            if s["incident_mode"] == "demo"
            else "城市雲中斷"
            if s["outage"]
            else "千車負載"
        )
        lines += [
            "## " + title,
            "",
            "- 實驗：`" + a["run_id"] + "`。",
            (
                f"- 累計需求 {s['vehicles']} 輛、種子 {s['seed']}、需求期間 {s['demand_seconds']} 秒；"
                f"實際執行至 {s['simulation_seconds']} 模擬秒，電腦耗時 {s['wall_seconds']} 秒。"
            ),
            (
                f"- 已完成 {s['completed']}、路上未完成 {s['unfinished']}、尚未進入路網 {s['not_inserted']}；"
                f"尖峰同時在路 {s['peak_active']} 輛。三項車輛數合計等於需求量。"
            ),
            (
                f"- 完成車輛平均停等 {s['mean_wait_seconds']} 秒，P95 {s['p95_wait_seconds']} 秒。"
                "這是 SUMO 的停等時間，完整旅時及未完成資料另保存在 tripinfo.xml。"
            ),
            (
                f"- 路側 HTTP {s['api_requests']} 次；P50/P95/P99 為 "
                f"{s['api_p50_ms']} / {s['api_p95_ms']} / {s['api_p99_ms']} 毫秒。"
            ),
            f"- 實體入口核對 {a['physical_entry_count']} 次；路口內最大同時車輛 "
            + "、".join(f"{j}：{n}" for j, n in sorted(a["max_concurrent_inside"].items()))
            + "。",
            (
                "- 正式承諾後的入口目標絕對誤差 P95／最大值為 "
                f"{a['entry_target_absolute_error_p95_seconds']} / "
                f"{a['entry_target_absolute_error_max_seconds']} 秒；以 0.5 秒模擬步長觀察。"
            ),
            f"- 離線速度增加核對 {a['motion_checks']} 次，全部車輛另在執行時逐步檢查。",
        ]
        if s["vehicles"] == 1000:
            lines += [
                (
                    "- 這場達到指定時間上限後保存結果，剩餘車輛保持原統計。"
                    "未完成與未插入車輛反映高負載壅塞；完成車輛的等待統計只涵蓋已抵達者。"
                ),
                (
                    "- 本場採整條路徑保留與 18 km/hr 控制區速度，結果用來暴露容量限制。"
                    "後續分段占用與批次排程需要在相同種子及需求下重新比較。"
                ),
            ]
        if s["outage"]:
            lines += [
                "- 實際停止與重啟城市雲程序："
                + "、".join(f"{e['time']} 秒 {e['event']}" for e in a["fault_timeline"])
                + "。",
                (
                    f"- 記錄到 {a['decision_sources'].get('edge-safe-degraded', 0)} 筆本地降級決策；"
                    "恢復後重新取得 city-cloud-reservation。此筆數含有效快取的決策回覆，"
                    "真正雲端呼叫可依 cloud_advice.cached=false 與 cloud_roundtrip_ms 分辨。"
                ),
                (
                    "- 雲端程序編號："
                    f"{s['resources_start']['cloud']['pid']} → {s['resources_end']['cloud']['pid']}。"
                ),
            ]
        if s["incident_mode"] == "demo":
            counts = a["physical_events"]
            lines += [
                "- 救援時間線："
                + "、".join(f"{e['time']} 秒 {e['event']}" for e in a["fault_timeline"])
                + "。",
                (
                    f"- 完成避讓合流 {counts.get('merge_completed', 0)} 次，遠車改道 "
                    f"{counts.get('detour_applied', 0)} 次；救援持久化紀錄重新讀取為 cleared。"
                ),
            ]
        lines += [
            "- 峰值記憶體："
            + "、".join(f"{name} {value} MB" for name, value in s["peak_rss_mb"].items())
            + "。",
            "- [本場完整摘要](../results/" + a["run_id"] + "/summary.json)。",
            "",
        ]
    lines += [
        "## 使用者視角檢查",
        "",
        (
            "從正常首頁表單啟動 180 車場次，實際點選預約、觀察維修車派遣／到場／清障，"
            "完成後重新整理並由保存清單回放。桌面與 390px 手機尺寸均完成選車、"
            "時間軸快速操作與預約編號顯示，頁面沒有水平溢出，減少動態效果設定生效。"
            "操作使用獨立 headless Chrome，範圍限於本機專題網頁。"
        ),
        "",
        (
            "快速拖動時間軸曾產生未處理的舊請求錯誤，已改為取消舊讀取、"
            "僅顯示最新回應並呈現實際讀取失敗。修正後桌面及手機重跑，JavaScript 錯誤為零。"
        ),
        "",
        (
            "[首次完整操作](../results/autonomous-browser/verification.json)、"
            "[最新介面與保存資料複查](../results/autonomous-browser/readback.json)、"
            "[五場獨立稽核](../results/autonomous-audit.json)。"
        ),
        "",
        "## 結果的適用範圍",
        "",
        (
            "這五場是功能、物理限制及負載驗證，每種案例使用一組固定種子。"
            "目前資料支持逐車控制已實際接入、相容行向能並行、相交行向錯開及故障流程完成。"
            "通過效率提升的研究結論將以同場景號誌對照、更多種子與參數分析建立。"
        ),
        "",
        (
            "所有服務仍在本機，真實 HTTP 的電腦耗時與 SUMO 模擬時間分開量測。"
            "本次城市雲中斷會啟用已標示的本地安全降級；路側連線中斷的停等處置"
            "具有實作與占用恢復單元測試，獨立路側斷線的整場測試列為下一輪驗證。"
        ),
        "",
        (
            "工作位置為 cloud-edge-traffic，沿用 codex/traffic-stage2；Git 尚無初始 commit、"
            "遠端或 PR。本次未推送、未上雲，使用者確認後再安排後續工作。"
        ),
        "",
    ]
    (ROOT / "docs/AUTONOMOUS_RESULTS.md").write_text("\n".join(lines), encoding="utf-8")
    print("Generated docs/AUTONOMOUS_RESULTS.md from five verified runs")


if __name__ == "__main__":
    main()
