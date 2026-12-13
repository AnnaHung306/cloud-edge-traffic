"""Write the complete student-readable Markdown report from audited evidence."""

from experiments.advance_matrix import OUT, ROOT, read

SCENARIOS = {"commute": "一般通勤", "offpeak": "離峰", "surge": "集中車潮", "random": "隨機故障"}
MODES = {"fixed": "普通紅綠燈", "local": "智慧紅綠燈", "reservation": "遠處逐車預約"}
SIZES = {3: "大（三道）", 2: "中（兩道）", 1: "小（一道）"}


def f(value, digits=3):
    return "—" if value is None else f"{value:,.{digits}f}"


def main():
    data = read(OUT / "comparison.json")
    assert read(OUT / "audit.json")["status"] == "passed"
    tests = read(OUT / "unit-tests.json")
    browser = read(OUT / "browser/verification.json")
    matrix_browser = read(OUT / "browser/matrix-verification.json")
    assert tests["status"] == browser["status"] == matrix_browser["status"] == "passed"
    assert all(x["source_hash"] == data["source_hash"] for x in (tests, browser, matrix_browser))
    container = read(OUT / "browser/container-verification.json")
    assert container["status"] == "passed" and container["source_hash"] == data["source_hash"]
    visual = read(OUT / "visual-review.json")
    assert visual["status"] == "passed" and visual["source_hash"] == data["source_hash"]
    lines = [
        "# 遠處預約改善與 36 格完整實測",
        "",
        "本次完成 12 場真正 SUMO 城市實驗，按大、中、小路口整理成 36 格。各組共用道路、車輛物理條件與路線規劃規則，路口通行依各自控制方法安排。同情境的起終點、發車時間、初始路線及道路幾何已核對一致；原始版本與事故支線修正完整保存。所有服務維持本機。",
        "",
        "## 來源核對",
        "",
        "號誌路網曾因 schema 名稱不同，額外執行局部繞路，讓部分車輛在專用車道上收到不同轉彎路線。本次把判斷改為城市區域資訊，統一由城市雲保留當前轉彎，並修正單車道故障被恢復路線當成整條道路封閉的判斷。多車道靜止車陣也採目前車道停靠，再依實際距離步行救援。三種隨機故障控制均重新執行。",
        "",
        "其餘保留場次已逐位元組核對程式封存：四個檔案只有事故路線判斷、封閉道路純函式及其調用位置、隊尾救援停靠改變。無事故場次的事故處理支線全程未執行，新舊封閉道路輸入皆為空集合。原始 summary 與來源雜湊維持原樣，CSV 逐列保留實際版本。[來源差異證明](source-amendment.json)、[保留場次核對](source-equivalent-cases.json)及[錯誤繞路原始事件](signal-diversion-diagnostic.json)可直接查閱。",
        "",
        "## 已完成的改動",
        "",
        "- 車輛在 250 公尺範圍內取得預定時段，沿途以加減速估計調整速度；接近路口前再檢查實際安全放行。",
        "- 保留起步加速度、三秒連續換道、縮道保護、出口實際空間、車身衝突檢查與隨機故障救援。",
        "- 尚未放行的預定時段可隨新狀態調整；已放行占用維持到實際車尾清空。",
        "- 三種控制統一路口速限 18 km/hr，關閉額外接收配額；全部未發車需求繼續納入比較。",
        "- 每種情境固定 20% 既定需求為社區穿越 OD，總車輛數維持設定，三種控制共用相同需求。",
        "",
        "## 城市整體：12 場全部需求",
        "",
        "平均停車採每半秒實際速度計算，包含排定停車；發車端等待採原生發車時刻精算。完成、路上未完、未發車三項加總等於全部需求。",
        "",
        "| 情境 | 控制 | 需求 | 完成 | 路上未完 | 未發車 | 完成者平均停車 s | 全需求截點耗時 s | 發車端等待 車秒 | 其中城外 車秒 |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for group, group_label in SCENARIOS.items():
        for mode, mode_label in MODES.items():
            r = next(r for r in data["runs"] if r["scenario"] == group and r["mode"] == mode)
            lines.append(
                f"| {group_label} | {mode_label} | {r['requested']} | {r['cohort_completed']} | {r['cohort_unfinished']} | {r['cohort_not_inserted']} | {f(r['completed_mean_stop_seconds'])} | {f(r['restricted_mean_elapsed_seconds'])} | {f(r['pending_vehicle_seconds'])} | {f(r['exterior_pending_vehicle_seconds'])} |"
            )
    lines += [
        "",
        "截點耗時採「要求發車至抵達」，未完成需求累積至共同 3,600 秒截止。未完成車輛的最終耗時仍會增加，請連同完成數一起判讀。以下比較屬每種情境一組配對種子的結果。",
        "",
        "![全部需求與發車端等待](all-demand.png)",
        "",
    ]
    lines += ["## 本組結果如何解讀", ""]
    for group, label in SCENARIOS.items():
        advanced = next(
            r for r in data["runs"] if r["scenario"] == group and r["mode"] == "reservation"
        )
        adaptive = next(r for r in data["runs"] if r["scenario"] == group and r["mode"] == "local")
        delta = (
            advanced["restricted_mean_elapsed_seconds"]
            - adaptive["restricted_mean_elapsed_seconds"]
        )
        change = "縮短" if delta < 0 else "增加"
        lines.append(
            f"- {label}：遠處預約／智慧紅綠燈的完成者平均停車為 {f(advanced['completed_mean_stop_seconds'])}／{f(adaptive['completed_mean_stop_seconds'])} 秒；全需求截點耗時{change} {f(abs(delta))} 秒。兩組完成數為 {advanced['cohort_completed']}／{adaptive['cohort_completed']}，其餘需求一併保留在上表。"
        )
    lines.append("")
    surge = next(
        r for r in data["runs"] if r["scenario"] == "surge" and r["mode"] == "reservation"
    )
    if surge["cohort_unfinished"] or surge["cohort_not_inserted"]:
        lines += [
            f"集中車潮的逐車預約在共同截止時完成 {surge['cohort_completed']}／{surge['requested']} 輛，路上尚有 {surge['cohort_unfinished']} 輛，另有 {surge['cohort_not_inserted']} 輛未發車。這組結果顯示，提前取得單一路口時段仍會遇到上下游互相堵住出口的路網瓶頸。完成者平均停車只描述已離開城市的車輛，整體成效應以完成數、全部需求耗時及城外等待共同判讀。後續改善方向為區域間的出口容量與路網互鎖處理，並沿用本次全需求分母驗證。",
            "",
        ]
    for group, label in SCENARIOS.items():
        lines += [
            f"## {label}：九格路口比較",
            "",
            "「通行」以實際路口觀測計算；「相關旅程」以初始路線穿越該類路口分組。同車可以出現在多類，跨路口類型加總會重複。",
            "",
            "| 路口 | 控制 | 完成通行／未完接近 | 路口平均／P95停車 s | 不停車通過 % | 相關旅程 完成／路上未完／未發車 | 全需求截點耗時 s | 發車端等待 車秒 | 其中城外 車秒 |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for size in (3, 2, 1):
            for mode, mode_label in MODES.items():
                c = next(
                    c
                    for c in data["cells"]
                    if c["scenario"] == group and c["mode"] == mode and c["profile"] == size
                )
                lines.append(
                    f"| {SIZES[size]} | {mode_label} | {c['completed_passes']}／{c['unfinished_approaches']} | {f(c['mean_approach_stop_seconds'])}／{f(c['p95_approach_stop_seconds'])} | {f(c['stop_free_percent'], 2)} | {c['cohort_completed']}／{c['cohort_unfinished']}／{c['cohort_not_inserted']} | {f(c['restricted_mean_elapsed_seconds'])} | {f(c['pending_vehicle_seconds'])} | {f(c['exterior_pending_vehicle_seconds'])} |"
                )
        lines.append("")
    lines += [
        "## 36 格停車時間圖",
        "",
        "圖中數字是已完成路口通行的平均接近停車時間；截止時仍在接近的次數另外列在每格。",
        "",
        "![36 格同車流比較](matrix-36.png)",
        "",
        "## 遠處預約與時刻追蹤",
        "",
        "| 情境 | 首次預約樣本 | 行駛中且 ≥100m 建立 | 預約距離中位數 m | 實際進入與目標之絕對差 P95 s |",
        "|---|---:|---:|---:|---:|",
    ]
    for group, group_label in SCENARIOS.items():
        r = next(r for r in data["runs"] if r["scenario"] == group and r["mode"] == "reservation")
        b = r["advance"]
        lines.append(
            f"| {group_label} | {b['first_bookings']} | {b['moving_100m_plus']} | {f(b['median_first_distance_m'])} | {f(r['entry_target_abs_error_p95_seconds'])} |"
        )
    lines += [
        "",
        "預定時刻會隨尚未放行的排程更新，實際進入另受車身、出口空間與故障影響。誤差採實際放行票所帶的目標時刻對照原生進入事件。",
        "",
        "正常首頁加測的車輛 `v000029` 在距路口 249.4 公尺、速度 38.88 km/hr 時，取得 38 秒的預定進入時刻，當下收到 39.9348 km/hr 的速度上限與 `GUIDE` 指令。接近路口後再執行安全放行，展示畫面與保存回放均能查閱。",
        "",
        "![正常網頁的實際遠處預約指令](browser/advance-command.png)",
        "",
        "## 抵達差與未完成批次",
        "",
        "同起終點、30 秒發車區間的需求視為一個批次；至少兩輛且全部抵達的批次，才計入完整抵達差。未完成的多人批次另列。",
        "",
        "| 情境 | 控制 | 完整可比批次 | 未完成多人批次 | 抵達差 P95 s | 60 秒內批次比例 |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for group, group_label in SCENARIOS.items():
        for mode, mode_label in MODES.items():
            r = next(r for r in data["runs"] if r["scenario"] == group and r["mode"] == mode)
            lines.append(
                f"| {group_label} | {mode_label} | {r['comparable_cohorts']} | {r['incomplete_multi_vehicle_cohorts']} | {f(r['arrival_spread_p95_seconds'])} | {f(100 * r['within_60_rate'], 2) + '%' if r['within_60_rate'] is not None else '—'} |"
            )
    lines += [
        "",
        "## 隨機故障、救援與安全",
        "",
        "三種控制使用同一事件機率與事件種子，事故由當下合格車輛隨機抽樣。不同控制會改變車輛位置，因此實際觸發時間與對象可不同；每起事件均保存原始紀錄。",
        "",
    ]
    for r in data["runs"]:
        if r["scenario"] == "random":
            incident = r["incidents"]
            lines += [
                f"- {MODES[r['mode']]}：隨機故障 {incident['breakdowns']} 起，已清空 {incident['cleared']} 起。"
            ]
            for i in incident["incidents"]:
                lines.append(
                    f"  - `{i['incident_id']}`：車輛 `{i['vehicle_id']}`，道路 `{i['edge']}`，最終狀態 `{i['status']}`；完整時間線見原場次的 `events.ndjson`。"
                )
    lines += [
        "",
        "12 場均通過碰撞、車身重疊、teleport、加速度、正常減速度及未授權進入檢查。連續換道紀錄也已核對。這些結果對應本次路網、車流與模型設定，後續擴充沿用相同驗證方式。",
        "",
        "## 正常網頁與檔案",
        "",
        "- 正常入口：<http://127.0.0.1:8080>。向下找到「遠處預約 · 36 格橫向比較」，按「讀取完整比較」，可篩選四種情境。",
        "- 已保存的實驗可按「回放」，選取車輛查看首次預約距離、預定進入時刻、速度指令與實際放行狀態。",
        "- [36 格完整 CSV](matrix-36.csv)、[城市整體 12 場 CSV](citywide-12.csv)、[逐車抵達配對 CSV](paired-arrivals.csv)、[完整 JSON](comparison.json)。",
        f"- [核對版本程式封存](../source/{data['source_hash']}.zip)；各原始場次的版本維持原記錄。",
        "- 逐車配對差值為「預約抵達時刻 − 對照抵達時刻」；負值表示預約較早。任一組未完成時保留空值，完成狀態仍逐筆列出。",
        "- [實驗設定及場次清單](study.json)、[資料核對](audit.json)、[測試紀錄](unit-tests.json)、[正常表單操作](browser/verification.json)、[36 格網頁核對](browser/matrix-verification.json)。",
        "- [方法與操作](../../docs/ADVANCE_MATRIX_PROTOCOL.md)。原始資料保存在專案 `results/<run_id>/`，所有舊版及診斷資料一併保留。",
        "- [本機容器實際程式核對](local-container-source.json)、[正常表單的容器控制驗證](browser/container-verification.json)、[worker 輸出與原生路線核對](browser/container-worker-plan.json)。這項加測把全域規劃及路口控制放在本機容器，SUMO 仍在主機執行。",
        "- 本輪 12 場交通比較固定運算位置，目的為比較控制方式。容器加測驗證真正的 API、佇列、worker 與控制服務串接；雲端擴展與單機加速幅度由獨立的負載實驗量測。",
        "- [正常網頁的九格車潮表](browser/matrix-surge.png)、[通勤城市回放](browser/native-commute-city.png)、[三車道路口近看](browser/native-commute-junction.png)、[事故派遣回放](browser/native-rescue.png)、[圖表與畫面檢視紀錄](visual-review.json)。",
        "",
        f"核對後的共同來源：`{data['source_hash']}`；各場次的原始來源見 CSV 與等價核對紀錄。完整測試 {tests['tests']} 項通過；正常 Chrome 表單、保存、重新讀取、回放、四情境篩選、390px 手機寬度與減少動態效果均完成自動操作核對。使用者驗收由使用者確認。",
        "",
    ]
    (OUT / "README.md").write_text("\n".join(lines), encoding="utf-8")
    doc = "# 遠處預約與完整比較結果\n\n本次結果與全部 36 格，請見[完整實測報告](../results/advance-matrix/README.md)。\n\n實作、資料分母與重跑方式見[實驗方法](ADVANCE_MATRIX_PROTOCOL.md)。\n"
    (ROOT / "docs/ADVANCE_RESULTS.md").write_text(doc, encoding="utf-8")
    print("Wrote the complete Markdown report")


if __name__ == "__main__":
    main()
