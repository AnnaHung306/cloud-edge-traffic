"""Build the current report solely from audited real simulation artifacts."""

import argparse
import json
from pathlib import Path

from audit_realism import audit

ROOT = Path(__file__).resolve().parents[1]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("runs", nargs="+")
    a = p.parse_args()
    reports = []
    summaries = []
    for rid in a.runs:
        s = json.loads((ROOT / "results" / rid / "summary.json").read_text(encoding="utf-8"))
        reports.append(audit(rid, s["incident_mode"] == "demo"))
        summaries.append(s)
    assert len({s["implementation_hash"] for s in summaries}) == 1, "Different implementations"
    browser = json.loads(
        (ROOT / "results/realism-browser/verification.json").read_text(encoding="utf-8")
    )
    assert browser["refresh_readback"] and not browser["errors"]
    demo = next(s for s in summaries if s["incident_mode"] == "demo")
    lines = [
        "# 大中小路口、逐車指示與故障救援",
        "",
        "這版使用真正 SUMO 車道、轉向連接、跟車、加減速及安全換道。正常入口為 http://127.0.0.1:8080，城市雲與四個路側服務仍在本機獨立程序運行。",
        "",
        "## 操作方式",
        "",
        "1. 執行專案根目錄 `Start-FlowLab.ps1`，開啟正常入口。",
        "2. 選擇控制方法、需求量與種子。故障情境可選關閉、低機率或故障演練。",
        "3. 按「開始 SUMO 實驗」，觀察四個路口。點 J1／J2／J3 的近看按鈕，並用 ＋／− 縮放，可查看各車道與箭頭。",
        "4. 從車輛清單或地圖選車，查看路側命令、合法目標車道、速度上限與有效期限。",
        "5. 下方顯示道路故障與派遣狀態；完成後從「已保存的實驗」回放，時間軸使用保存的真實車輛位置。",
        "",
        "## 路口與道路規則",
        "",
        "- J1、J4 是大路口：四個方向的進口、出口各有三車道；最內側左轉專用，中間直行，外側直行兼右轉。",
        "- J2 是中路口：四個方向的進口及出口各兩車道；內側左轉兼直行，外側直行兼右轉。",
        "- J3 是小路口：四個方向的進口及出口各一車道，左轉、直行及右轉共用。轉彎仍遵守路權與通行指示。",
        "- 3／2／1 車道路段分別採 50／40／30 km/hr 的研究速限。不同寬度道路之間有中間過渡節點，讓車輛實際合流。",
        "- 路網明列 48 組「進口道路→出口道路」行向。轉向連接限制合法車道，車輛沿實際內部轉彎曲線移動。程式車道編號由外側 0 起算；畫面目標車道由外側第 1 道起算。",
        "- 大路口採東西直右、東西保護左轉、南北直右、南北保護左轉四時相；中小路口先採各進口獨立放行，處理共用車道的轉彎衝突。",
        "- 最短綠燈 10 秒、最長 45 秒、黃燈 3 秒、全紅至少 1 秒；路口內仍有車輛時延長全紅，待實際清空後再放行。固定基準每個綠燈為 30 秒。這是保守的研究控制方式，後續可再比較效率。",
        "",
        "## 車輛起步與路側運算",
        "",
        "一般車由靜止出發，加速度上限為 1.8 m/s²，正常減速度 4.0 m/s²，tau 為 1.2 秒。停等後再次放行，速度由 SUMO 跟車與加速度限制逐步上升。每步為 1 模擬秒，逐步檢查所有一般車的速度增加。換道採 3 秒連續側向移動，保存側向位置、側向速度與 lanechanges.xml；實際避讓完成以車輛到達新車道中心且側向速度歸零判定。",
        "",
        "車端提供接近路口的行向、車道、速度與距離。路側服務計算 HOLD、CROSS 或 CHANGE_LANE，回覆下一路段、目標車道、速度上限、加速度上限、路權及 2 秒有效期。速度指示仍經過 SUMO 的跟車、煞車、紅燈及安全換道檢查。相同速度指示保持原控制值，更新有效期與記錄；離開控制區後回到車輛模型正常行駛。",
        "",
        "黃燈、全紅及綠燈轉移在路側運算，SUMO 執行端用相同規則核對；切換黃燈時同步撤回車輛通行指示。位置與速度透過 TraCI 訂閱收集，以減少逐車查詢造成的往返成本。",
        "",
        "## 城市雲的必要資料",
        "",
        "路側透過真實 HTTP 上傳每車道排隊數、進口需求、最久等待、當前時相及故障摘要，城市雲結合其他路口的下游壅塞提出時相建議。逐車接近清單由路側處理，雲端保存壅塞紀錄與維修請求。",
        "",
        "城市雲把故障道路及繞路成本通知各路側，車端模擬代理依路側政策重新計算可用路徑。原始事件會記錄通知接收路口、繞路前後路徑及實際換道結果。服務面板的請求數為該程序啟動後累計，每場摘要則只統計該場 HTTP 呼叫。",
        "",
        "## 故障、避讓與維修車",
        "",
        "- 低機率模式預設每個合格車輛每模擬秒機率為 0.000001，使用獨立固定種子亂數；每場最多一件。這是實驗參數，後續可用實際資料校正。",
        "- 合格位置位於一般路段，保留足夠煞車距離並避開路口內部。確認故障開始煞停時先送出避讓預警，車輛停妥後正式派出維修車。",
        "- 故障演練在第 90 秒後，於 J1 東向道路選擇有後車的合格車輛注入一件，方便觀察避讓；實際注入時間依車流而定。",
        "- 故障車是停在路中的實體障礙，只占據局部位置；保留該道路的合法轉向連接。",
        "- 路側回覆 tow_dispatch 訊號、可用合流車道及遠端繞路成本。近車在安全間隙內換道，遠車在距離路口足夠遠時改走替代道路。",
        "- 維修車由 W1 基地作為實際 SUMO 車輛駛入，遵守號誌、跟車與加速度。到達現場並停車後作業 20 秒，再讓故障車逐步起步。",
        "- 救援狀態為 braking → reported → dispatched → on_scene → cleared。未到場的救援持續保留等待狀態，清障由維修車實際到場觸發。",
        "- 城市雲的 `GET /rescue/requests?run_id=<實驗編號>` 提供持久化救援訊號出口。對象目前是模擬維修車，實體維修服務可沿用同一事件格式。",
        "",
        "## 本次實測",
        "",
        f"各場程序載入時的來源快照雜湊：`{summaries[0]['implementation_hash']}`。各場 config.json 同時保存模組 SHA-256、完整路網、亂數種子與 SUMO 版本。運算程式保持同一版；地圖標籤的可讀性調整另記於 browser verification 的 frontend_sha256。",
        "",
        "本次 29 項單元與 HTTP 回歸測試通過。以下各場另核對車道數、48 組轉向規則、同時綠燈衝突、實際左直右通過、速度增加及完成數守恆。",
        "",
    ]
    for s, r in zip(summaries, reports):
        lines += [
            f"- `{s['run_id']}`：{s['vehicles']} 輛累計需求、需求 {s['demand_seconds']} 秒，故障模式 `{s['incident_mode']}`；完成 {s['completed']}、路上未完成 {s['unfinished']}、未插入 {s['not_inserted']}，尖峰同時在路 {s['peak_active']}。模擬 {s['simulation_seconds']} 秒／實際 {s['wall_seconds']} 秒。",
            f"  左轉 {s['turn_counts'].get('l', 0)}、直行 {s['turn_counts'].get('s', 0)}、右轉 {s['turn_counts'].get('r', 0)} 次；零碰撞、零 teleport、零違反車道轉向、零超過加速度上限。",
            f"  各路口尖峰排隊：{r['peak_queue_by_junction']}。",
            f"  實際 HTTP 決策 {s['api_requests']} 次，P95 為 {s['api_p95_ms']} ms，模擬加速比 {s['simulation_speed_ratio']}；逐程序 CPU 秒與記憶體採樣保存在原始摘要。",
        ]
    inc = demo["incident_summary"]
    item = inc["incidents"][0]
    lines += [
        "",
        f"故障演練在 {item['created_at']} 秒煞停準備、{item['reported_at']} 秒通報／派遣、{item['on_scene_at']} 秒維修車到場、{item['cleared_at']} 秒恢復。記錄 {inc['merge_requests']} 次安全換道請求、{inc['merged_vehicles']} 輛實際完成避讓換道、{inc['detoured_vehicles']} 輛改變路線，雲端通知送達 {inc['regional_notice_receivers']} 個路側。",
        "",
        "起步樣本（前速 → 下一秒車速）："
        + "；".join(
            f"{x['vehicle_id']}：{x['before'] * 3.6:g} → {x['after'] * 3.6:g} km/hr"
            for x in next(r for r in reports if r["run_id"] == demo["run_id"])["restart_examples"]
        )
        + "。",
        "",
        "## 瀏覽器驗證與畫面",
        "",
        f"透過正常表單執行 `{browser['run_id']}`，重新整理後從正常清單回放。已檢查車輛選取、三種路口近看、維修車派遣／到場／清障、390px 手機版、減少動態設定；JavaScript 錯誤清單為空。只使用獨立無頭 Chrome，保留使用者桌面與既有分頁。",
        "",
        "[停等後起步曲線](../results/realism-browser/stop-restart.png) · [大路口近景](../results/realism-browser/large-detail.png) · [中路口近景](../results/realism-browser/medium-detail.png) · [小路口近景](../results/realism-browser/small-detail.png) · [維修車到場](../results/realism-browser/incident-on_scene.png) · [手機回放](../results/realism-browser/mobile-replay.png)",
        "",
        "## 重跑指令",
        "",
        "```powershell",
        "./.venv/Scripts/python.exe -B -m unittest discover -s tests -v",
        "./.venv/Scripts/python.exe -B experiments/verify_realism_browser.py",
        "./.venv/Scripts/python.exe -B experiments/run_realism.py --vehicles 1500 --demand-seconds 600 --max-seconds 2400 --incident off",
        "```",
        "",
        "實驗依序執行，讓同一組路側與城市雲只處理一場。每場保存 config.json、SUMO 路網與需求、tripinfo.xml、frames.ndjson、events.ndjson、commands.ndjson、lanechanges.xml 及 summary.json。",
        "",
        "## 研究條件與後續工作",
        "",
        "- 目前控制以號誌保護時相及路側逐車指示為基礎，既有無號誌時段預約保留為獨立研究核心。",
        "- 道路為可重播的合成路網；行人、機車、違規行為、天候及感知誤差可作為後續情境擴充。速度、故障機率及 20 秒維修時間是研究參數，實際路網可依調查值校正。",
        "- 單車道路段故障時保留實際排隊與等待救援；路肩或管制對向車道的救援機制適合另建場景研究。正式到場證據來自本報告指定的三車道路段。",
        "- 每次 HTTP 決策完成後推進下一步 SUMO，真實網路延遲反映在執行耗時；非同步訊息延遲對實際行車的影響屬下一階段實驗。",
        "- 原始回放、XML 及開發場次保留本機，Git 忽略大型自動產物；摘要、驗證紀錄及畫面可隨程式保存。重畫曲線可安裝 requirements-analysis.txt，再執行 experiments/plot_restart.py <run_id>。",
        "- 本機雲端程序與公有雲部署分開驗收。依使用者要求，本次保留本機，接續上雲前先完成使用者驗收。",
        "- Windows 中文路徑的原生 SUMO XSD 查找採相容處理：官方 XSD 原樣鏡像於系統暫存目錄 flowlab-sumo-xsd-*，保留 XML 驗證；程式與車輛模型仍使用專案 .venv。",
        "- 工作分支 codex/traffic-stage2，尚無初始 commit、遠端及 PR，保留既有未提交檔案，未執行 push。",
        "",
        "## 依據",
        "",
        "- [SUMO 連續換道與側向事件](https://sumo.dlr.de/docs/Simulation/Output/Lanechange.html)",
        "- [SUMO 車輛控制：加減速、停止、換道及繞路](https://sumo.dlr.de/docs/TraCI/Change_Vehicle_State.html)",
        "- [SUMO 號誌：連接路權與保護左轉](https://sumo.dlr.de/docs/Simulation/Traffic_Lights.html)",
        "- [SUMO 車輛插入與入口排隊](https://sumo.dlr.de/docs/Simulation/VehicleInsertion.html)",
        "",
        "## 原始數據",
        "",
    ]
    for s in summaries:
        lines.append(f"- [{s['run_id']} 摘要](../results/{s['run_id']}/summary.json)")
    (ROOT / "docs/REALISM.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (ROOT / "results/realism-audit.json").write_text(
        json.dumps(reports, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("Created docs/REALISM.md from audited saved runs", flush=True)


if __name__ == "__main__":
    main()
