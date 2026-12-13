"""Student-readable outcome report from the native adaptive-control evidence."""

from experiments.advance_matrix import read
from experiments.hybrid_matrix import OUT

SCENARIOS = {"commute": "一般通勤", "offpeak": "離峰", "surge": "集中車潮", "random": "隨機故障"}
MODES = {"fixed": "普通號誌", "local": "智慧號誌", "reservation": "無燈號自適應"}
SIZES = {3: "大（三道）", 2: "中（兩道）", 1: "小（一道）"}


def f(x):
    return "—" if x is None else f"{x:,.3f}"


def main():
    data = read(OUT / "comparison.json")
    for name in [
        "audit.json",
        "scope-audit.json",
        "unit-tests.json",
        "visual-review.json",
        "local-container-source.json",
        "source-path-equivalence.json",
        "browser/verification.json",
        "browser/matrix-verification.json",
        "browser/container-verification.json",
    ]:
        proof = read(OUT / name)
        assert proof["status"] == "passed" and proof["source_hash"] == data["source_hash"], name
    lines = [
        "# 無燈號自適應與幹道車潮：本輪完整實測",
        "",
        "本輪完成十二場真正 SUMO 城市實驗，依大、中、小路口整理成三十六格。三種控制共用相同車流、道路、起步、換道及路口速限；所有服務保持本機。",
        "",
        "十二場皆重新以同一版程式執行，未沿用舊版控制場次。各場保存實際來源雜湊、輸入及原始事件，可從圖表追查到單筆通行指令。",
        "",
        "## 車流與排程各修正了什麼",
        "",
        "前輪截止快照中，小、中、大路口接近道路分別有25、222、136輛靜止車，主要集中在中、大路口。J18另有出口可用卻持續等待的情況：錯誤車道上的近端預測反覆延後其他車。已修正預測占用，實際車身占用仍保留。原始快照見[前輪壅塞分布](previous-gridlock.json)與[實際車道及J18預測紀錄](previous-phantom-calendar.json)。",
        "",
        "另按實際道路寬度核對，同一快照的單車道路段有64輛靜止車、雙車道339輛、三車道222輛，另有10輛在內部連接段。這與路口規模分組採不同範圍，分別保存以供查閱。",
        "",
        "開發對照另發現讓位停車點的管理問題：正在換道的車暫時退出當輪候選清單，卻連同仍有效的停車點紀錄一起被移除，導致SUMO留下長期停車指令。已將在途車輛集合與候選集合分開管理，並用相同故障車流重現修正前後的差異。此項修正共用於三種控制，正式十二場皆使用修正後版本；[根因及重現資料](diagnostics/v9-owned-stop-root-cause.json)保留開發紀錄。",
        "",
        "後續候選場次又重現另一種互鎖：車輛已獲入場授權，卻因出口回堵停在線外，持續占住尚未實際使用的路口資源。現在會確認車輛至少停三秒、車頭保留在線外十公分以上且車身對齊，再協調撤回入場授權。車端重新驗證條件並維持零速，其他方向才接續通行；移動中與路口內車輛保留原授權。撤回與實際車尾清空使用不同事件，原始停滯快照見[線外授權互鎖](diagnostics/v10-outside-lease-stall.json)。",
        "共同換道檢查也已修正對向靜止車的誤擋：新判定依實際目標車道檢查完整車身掃過範圍，只排除合法車道上靜止、車身分離的對向車，並暫時鎖住其橫向移動。三秒換道、前後車安全距離、最後五十公尺限制與全路網車身檢查持續生效；兩種路段案例均經真正SUMO測試。",
        "",
        "原生換道指令延後時，也會保留正常煞車距離：整隊點停在開始界線前至少五公尺，避免尚未橫移便越過重試界線。等寬直路的合法車道另由SUMO原生連接匯出；相關失敗快照與修正前後重現資料均保留於diagnostics。",
        "",
        "本輪集中車潮沿用正常通勤的同一批96輛社區背景，其餘1344輛只走幹道，比正常通勤的384輛幹道車增加960輛；城市雲與車道恢復也遵守幹道範圍。大路口之間的中路口與連接段共同承接主線流量，小路口維持背景需求。核對見[路線與策略查核](scope-audit.json)。前輪全路網集中單出口與本輪幹道情境各自保存，正式橫向比較使用本輪同一組輸入。",
        "",
        "順暢時採250公尺內預約與調速，排隊或等待累積時改為成組放行，切換前等車尾清空；需求降低並持續二十秒後恢復調速。SUMO內維持零紅綠燈物件，成組策略直接給車輛通行指令。各策略保留出口空間、車身檢查、原生起步、三秒換道、縮道與救援限制。三種方法共用上游轉彎車道準備：單段從100公尺準備，兩段提早至130公尺，依剩餘段數保留開始位置，最後一段保持65公尺界線及最後50公尺車道鎖定，減少錯車道隊首擋住整列的情況。詳細門檻見[實驗方法](../../docs/HYBRID_PROTOCOL.md)。",
        "",
        "## 城市整體：全部需求一併計入",
        "",
        "耗時採要求發車至抵達；截止仍未完成的需求累積至3,600秒，最終耗時仍會增加。停車平均只描述完成者，請與完成率及殘留一起判讀。等待車秒包含未成功插入道路的需求；城外是城市邊界起點的子集。",
        "",
        "| 情境 | 控制 | 需求 | 完成 | 路上未完 | 未發車 | 完成者平均停車s | 全需求截點耗時s | 發車端等待車秒 | 其中城外車秒 |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for scenario, label in SCENARIOS.items():
        for mode, method in MODES.items():
            r = next(r for r in data["runs"] if r["scenario"] == scenario and r["mode"] == mode)
            lines.append(
                f"| {label} | {method} | {r['requested']} | {r['cohort_completed']} | {r['cohort_unfinished']} | {r['cohort_not_inserted']} | {f(r['completed_mean_stop_seconds'])} | {f(r['restricted_mean_elapsed_seconds'])} | {f(r['pending_vehicle_seconds'])} | {f(r['exterior_pending_vehicle_seconds'])} |"
            )
    lines += [
        "",
        "![全需求與城外等待](all-demand.png)",
        "",
        "## 本組結果",
        "",
    ]
    for scenario, label in SCENARIOS.items():
        a = next(
            r for r in data["runs"] if r["scenario"] == scenario and r["mode"] == "reservation"
        )
        b = next(r for r in data["runs"] if r["scenario"] == scenario and r["mode"] == "local")
        delta = a["restricted_mean_elapsed_seconds"] - b["restricted_mean_elapsed_seconds"]
        lines.append(
            f"- {label}：無燈號／智慧號誌完成{a['cohort_completed']}／{b['cohort_completed']}輛；全需求截點耗時差為{delta:+.3f}秒（負值代表無燈號較短）。完成者平均停車分別為{f(a['completed_mean_stop_seconds'])}／{f(b['completed_mean_stop_seconds'])}秒。"
        )
    surge = {r["mode"]: r for r in data["runs"] if r["scenario"] == "surge"}
    a, b = surge["reservation"], surge["local"]
    lines += [
        "",
        f"集中車潮的城外累積等待為無燈號{f(a['exterior_pending_vehicle_seconds'])}車秒、智慧號誌{f(b['exterior_pending_vehicle_seconds'])}車秒；全發車端等待分別為{f(a['pending_vehicle_seconds'])}與{f(b['pending_vehicle_seconds'])}車秒。這項代價已納入全需求耗時，應與完成率及清空時間一起判讀。三種控制皆保留道路物理插入限制，額外接收配額保持關閉。",
    ]
    lines += [
        "",
        "各情境目前一組配對種子，數據描述本組車流；策略採即時規則選擇，後續可用多種子比較穩定性。",
        "",
        "## 三十六格路口比較",
        "",
        "通行次數採實際路口接近與清空觀測。相關旅程按初始路線分組，同車可跨大小類別，跨類加總會重複。",
        "",
        "![36格路口停車](matrix-36.png)",
        "",
    ]
    for scenario, label in SCENARIOS.items():
        lines += [
            f"### {label}",
            "",
            "| 路口 | 控制 | 通行完成／未完接近 | 平均／P95停車s | 不停車% | 相關旅程完成／路上未完／未發車 | 全需求耗時s | 發車端等待車秒 | 其中城外車秒 |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for size, sizelabel in SIZES.items():
            for mode, method in MODES.items():
                c = next(
                    c
                    for c in data["cells"]
                    if c["scenario"] == scenario and c["profile"] == size and c["mode"] == mode
                )
                lines.append(
                    f"| {sizelabel} | {method} | {c['completed_passes']}／{c['unfinished_approaches']} | {f(c['mean_approach_stop_seconds'])}／{f(c['p95_approach_stop_seconds'])} | {f(c['stop_free_percent'])} | {c['cohort_completed']}／{c['cohort_unfinished']}／{c['cohort_not_inserted']} | {f(c['restricted_mean_elapsed_seconds'])} | {f(c['pending_vehicle_seconds'])} | {f(c['exterior_pending_vehicle_seconds'])} |"
                )
        lines.append("")
    lines += [
        "## 自適應切換與遠處調速",
        "",
        "| 情境 | 切入成組次數 | 恢復調速次數 | 線外停車撤回次數 | 首次預約樣本／其中行駛中且≥100m | 首次預約距離中位數m |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for r in data["runs"]:
        if r["mode"] == "reservation":
            b = r["advance"]
            m = r["adaptive_transitions"]
            lines.append(
                f"| {SCENARIOS[r['scenario']]} | {m.get('platoon', 0)} | {m.get('advance', 0)} | {r['stationary_outside_withdrawals']} | {b['first_bookings']}／{b['moving_100m_plus']} | {f(b['median_first_distance_m'])} |"
            )
    lines += [
        "",
        f"本輪正式場次的線外授權撤回共{data['withdrawal_verification']['observed_in_matrix']}次，逐筆核對完整保留。這項功能另由真正SUMO的正向回歸案例驗證：車輛在線外維持零速，取得新授權後按原生加速度起步。網頁另核對本輪實際HOLD指令與車速為零的停車狀態。",
        "",
        "切換是逐口發生；時段預約只統計調速策略，成組放行另保留實際通行授權。逐口時間線見scope-audit.json。",
        "",
        "成組服務時間依近期實際車尾清空時間調整：初始十秒，後續以平滑平均的兩倍安排，限制在五至二十秒。這項規則讓有車可通行的群組先完成基本服務，再依需求與等待換組；空組可提早結束。每次換組都繼續檢查真實車尾與出口空間，所有門檻在正式比較前固定。",
        "",
        "## 車道準備與路口控制分開查看",
        "",
        "下表顯示共用上游車道準備的介入量。自車道後車讓位指令車秒採每半秒的實際指令累計，包含減速過程；交通停車時間另外依實際速度量測。它用來辨認車道準備的負擔，與路口停車圖一起查看。",
        "",
        "| 情境 | 控制 | 完成相鄰換道次數 | 自車道讓位指令車秒 |",
        "|---|---|---:|---:|",
    ]
    for r in data["runs"]:
        m = r["approach_alignment_metrics"]
        lines.append(
            f"| {SCENARIOS[r['scenario']]} | {MODES[r['mode']]} | {m.get('completed_lane_changes', 0)} | {f(m.get('cooperative_yield_steps', 0) * 0.5)} |"
        )
    lines += [
        "",
        "## 隨機故障與安全",
        "",
    ]
    for r in data["runs"]:
        if r["scenario"] == "random":
            incidents = r["incidents"]
            coordination = r["coordination_metrics"]
            lines.append(
                f"- {MODES[r['mode']]}：隨機故障{r['breakdowns']}起，已清障{r['cleared_breakdowns']}起；局部完成併道{incidents['merged_vehicles']}輛，區域通知{incidents['regional_notice_receivers']}筆，事故相關全域改道{coordination['incident_route_changes']}次、涉及{coordination['incident_unique_rerouted_vehicles']}輛。"
            )
    lines += [
        "",
        "各正式場次核對碰撞、車身重疊、teleport、加減速及未授權進入，保存原生事件及連續換道輸出。相同情境的OD、初始路線與道路幾何已核對一致。",
        "",
        "隨機故障採相同事件種子與機率，從各場當下符合安全停車條件的車輛抽樣；行駛狀態會影響抽樣位置與時間。各場完整事件與救援過程均有保存，這組比較描述相同隨機規則下的系統表現。",
        "",
        "區域通知每起事故、每個接收路口計一筆；全域改道按實際執行事件計次，同一動作關聯多起事故仍計一次，涉及車輛數則跨事故去重。",
        "",
        "## 檔案與正常網頁",
        "",
        "- 正常入口：http://127.0.0.1:8080，策略預設為無燈號自適應，車流配置可選本輪幹道或歷史混合。",
        "- [程式、分析與測試重現包](reproduction.zip)、[檔案雜湊清單](reproduction.json)；原始大型SUMO紀錄保留在各場results資料夾。",
        "- [36格CSV](matrix-36.csv)、[城市整體12場CSV](citywide-12.csv)、[逐車配對抵達差](paired-arrivals.csv)、[耗時P95及最大值](elapsed-tail.csv)、[完整JSON](comparison.json)。",
        "- [設定與場次](study.json)、[正式資料核對](audit.json)、[完整測試](unit-tests.json)、[路線限制與逐口切換](scope-audit.json)。",
        "- [正常首頁操作](browser/verification.json)、[36格與策略回放](browser/matrix-verification.json)、[本機容器操作](browser/container-verification.json)。",
        "- [實際成組放行畫面](browser/adaptive-platoon.png)、[策略狀態](browser/adaptive-status.png)、[原生城市回放](browser/native-commute-city.png)。",
        f"- 本輪來源：`{data['source_hash']}`；原始資料位於專案`results/<run_id>/`。正常網頁、儲存重讀、回放及畫面已自測，成果待使用者確認。",
        "",
    ]
    (OUT / "README.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
