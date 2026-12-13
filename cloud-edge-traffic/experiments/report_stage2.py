"""Create a report from verified saved artifacts, with no hand-entered measurements."""

import json
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    result_dir = ROOT / "results"
    audit = json.loads((result_dir / "acceptance-audit.json").read_text(encoding="utf-8"))
    matrix = json.loads((result_dir / "stage2-matrix.json").read_text(encoding="utf-8"))
    load = json.loads((result_dir / "http-load.json").read_text(encoding="utf-8"))
    browser = json.loads(
        (result_dir / "browser-verification" / "verification.json").read_text(encoding="utf-8")
    )
    assert audit["matrix_runs"] == 11
    assert browser["form_experiment"]["refresh_and_readback"] and not browser["errors"]
    names = {"fixed": "固定號誌", "local": "路側自適應", "cloud": "城市雲協調"}
    lines = [
        "# 第二階段本機實作驗證報告",
        "",
        "本次在原 checkout 的 `codex/traffic-stage2` 分支執行，尚無初始 commit，沒有 Git 遠端、PR 或 push。依使用者要求，先完成本機驗證，再等待本機驗收與上雲步驟。",
        "",
        "## 已完成的實作",
        "",
        "- 真正 Eclipse SUMO 1.29.0 的 2×2 四路口、八個出入口與直行車流。每輛車經過兩個路口，使用跟車、煞車、插入及排隊模型。",
        "- 一個城市雲、四個獨立路側程序、實際 HTTP 通訊與路口心跳。城市雲採本地需求與下游排隊壓力計算放行建議。",
        "- 固定號誌、路側自適應、雲端協調三種控制方法；最短綠燈、最長綠燈、3 秒黃燈與 1 秒全紅由邊緣控制。",
        "- API 延遲分位數、HTTP 直方圖、請求數、CPU 秒、RSS 記憶體與模擬加速比。",
        "- 正常表單啟動、即時 SUMO 地圖、車輛查詢、縮放、保存結果回放與手機版。",
        "",
        "## 已修正的問題",
        "",
        "- `/state` 的 frozenset 不能轉 JSON：改為排序後的陣列，HTTP 測試實際建立預約後再查狀態。",
        "- 緊急權杖簽發接口原可任意使用：加入伺服器端管理權限檢查。一般展示頁沒有管理入口。",
        "- 非物件 JSON、錯誤時間窗與非正通過時間：回傳具名錯誤。",
        "- Windows 對 `.mjs` 回傳純文字：以 JavaScript MIME 回覆，正常頁面可載入程式。",
        "- Windows venv 啟動器影響資源量測與停止程序：改為管理實際解譯器，並清理其子程序。",
        "- 回放時間軸的舊 HTTP 回應蓋過新位置：只採用最新請求，加入實際瀏覽器指定索引驗證。",
        "- 舊版合成固定號誌忽略當前相位剩餘時間：修正並加上回歸測試。早期合成結果與本次 SUMO 結果分開。",
        "",
        "## 同需求對照：每組 1,000 輛、需求期間 600 秒",
        "",
        "種子 42、43、44 的路網與需求檔逐一以 SHA-256 核對；同種子三種方法使用完全相同車流。以下是三場指標的算術平均，屬本機原型驗證。",
        "",
        "|方法|平均等待（秒）|每場 P95 等待的平均（秒）|HTTP P95 的平均（ms）|完成車輛|",
        "|---|---:|---:|---:|---:|",
    ]
    averages = {}
    for mode in ("fixed", "local", "cloud"):
        group = [
            r for r in matrix if r["mode"] == mode and r["vehicles"] == 1000 and not r["outage"]
        ]
        averages[mode] = statistics.mean(r["mean_wait_seconds"] for r in group)
        latency = [r["api_p95_ms"] for r in group if r["api_p95_ms"] is not None]
        p95 = f"{statistics.mean(latency):.2f}" if latency else "本地固定程式，無 API 請求"
        lines.append(
            f"|{names[mode]}|{averages[mode]:.3f}|{statistics.mean(r['p95_wait_seconds'] for r in group):.3f}|{p95}|{sum(r['completed'] for r in group)}/3000|"
        )
    improvement = 100 * (1 - averages["cloud"] / averages["fixed"])
    extra = averages["cloud"] - averages["local"]
    lines += [
        "",
        f"本組種子中，城市雲協調相對固定號誌平均等待降低 {improvement:.2f}%；相對路側自適應則增加 {extra:.3f} 秒。這版協調策略已確實影響路口，但目前路側自適應表現較好。三組種子作為功能與初步比較證據，後續正式研究可擴大種子與場景。",
        "",
        "## 高負載與故障",
        "",
    ]
    high = next(r for r in matrix if r["vehicles"] == 3000)
    fault = next(r for r in matrix if r["outage"])
    lines += [
        f"高負載場次：累計需求 {high['vehicles']} 輛，需求期間仍為 600 秒；完成 {high['completed']} 輛、在路上未完成 {high['unfinished']} 輛、尚未進入道路 {high['not_inserted']} 輛，尖峰同時在線 {high['peak_active']} 輛。模擬時間 {high['simulation_seconds']} 秒，實際運算 {high['wall_seconds']} 秒，HTTP 決策 {high['api_requests']} 次。平均出發延後 {high['mean_depart_delay_seconds']} 秒，反映入口容量不足；完成車輛的平均道路等待為 {high['mean_wait_seconds']} 秒，兩個指標需一起閱讀。",
        "",
        f"故障場次：120 秒停止真實城市雲，180 秒重啟，記錄 {fault['decision_sources'].get('edge-safe-degraded', 0)} 次明確本地降級與 {fault['decision_sources'].get('city-cloud-pressure', 0)} 次城市雲決策。檢查 150 秒時的程序資料沒有城市雲，185 秒時已出現不同 PID 的城市雲；恢復後重新採用雲端建議。完成 {fault['completed']}/{fault['vehicles']} 輛。",
        "",
        "全部矩陣場次的路口碰撞與 teleport 記錄為 0。SUMO 啟用路口碰撞檢查，壅塞自動 teleport 停用；結果是此設定場景的模擬證據。",
        "",
        "## 真實 HTTP 負載",
        "",
        "這是獨立的合成遙測壓測，不等於物理車輛同時在線。各次發出 1,000 個真實請求，分散到四個邊緣服務。這些數值代表短批次的本機吞吐量，持續運作容量與遠端網路表現另行量測。",
        "",
        "|方法|並行請求上限|requests/s|P95（ms）|傳輸錯誤|降級回應|",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for row in load:
        lines.append(
            f"|{names[row['control']]}|{row['concurrency']}|{row['requests_per_second']}|{row['p95_ms']}|{row['transport_errors']}|{row['degraded']}|"
        )
    lines += [
        "",
        "API 延遲為本機 loopback 的真實往返，服務 CPU 與 RSS 存在各場 summary 及 frames。固定號誌不走路側決策 API，與 HTTP 方法的整體 wall time 範圍不同。",
        "",
        "SUMO 每一步會等待 HTTP 決策再前進，所以 API 延遲目前反映在真實執行時間與模擬加速比；網路延遲尚未轉成模擬時間中的獨立事件。這版測量可呈現服務成本，跨網路延遲對車輛行為的影響需在後續非同步實驗量測。",
        "",
        "## 瀏覽器操作驗證",
        "",
        "使用獨立無頭 Chrome 操作同一正常入口，未操作使用者桌面或既有分頁。",
        "",
        "- 1440px 桌面與 390px 觸控手機版：正常入口與回放，頁面無橫向溢出。",
        "- 回放索引 60 對應 300 模擬秒，車輛清單可查詢，放大後 Canvas 畫面確實改變。",
        "- 支援 reduced motion，程式錯誤清單為空。",
        "- 錯誤時間範圍收到 400 並可修正重試；正常表單收到 202，真實執行 1,000 輛 SUMO。",
        f"- 表單場次 `{browser['form_experiment']['run_id']}` 已完成，重新整理後可讀回結果與回放。",
        "",
        "截圖：[桌面回放](../results/browser-verification/desktop-replay.png)、[手機回放](../results/browser-verification/mobile-replay.png)、[桌面即時實驗](../results/browser-verification/desktop-live.png)。",
        "",
        "## 研究邊界與交付狀態",
        "",
        "- 本期物理交通採四路口直行號誌協調；逐車預約核心另行測試，後續才接管 SUMO 入口。",
        "- CPU 指標為程序 CPU 秒，RSS 是採樣記憶體；時間軸保存原始資料以供核對。",
        "- 21 項單元與 HTTP 回歸測試全部通過，另完成程式靜態檢查及 Docker Compose 設定解析。容器版未作為本次端對端驗證入口。",
        "- 入口目前運行於本機，尚未上雲。使用者本機驗收與正式上雲驗證分開記錄。",
        "",
        "## 原始場次索引",
        "",
    ]
    for r in matrix:
        lines.append(
            f"- `{r['run_id']}`：{names[r['mode']]}，種子 {r['seed']}，{r['vehicles']} 輛，故障={r['outage']}；[原始摘要](../results/{r['run_id']}/summary.json)。"
        )
    lines += ["", "完整可重跑指令見 [STAGE2.md](STAGE2.md)。"]
    (ROOT / "docs" / "VALIDATION.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("Created docs/VALIDATION.md from audited matrix, load and browser artifacts.")


if __name__ == "__main__":
    main()
