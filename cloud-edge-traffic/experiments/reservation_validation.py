"""Write the final verification record only after native and normal-page checks pass."""

import json
from pathlib import Path

from experiments.peak_storage import atomic_json
from experiments.reservation_sources import verify_sources

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/reservation-improvement"


def main():
    read = lambda path: json.loads(path.read_text(encoding="utf-8"))
    study, audit = read(OUT / "study.json"), read(OUT / "audit.json")
    browser, unit = read(OUT / "browser/verification.json"), read(OUT / "unit-tests.json")
    visual = read(OUT / "visual-review.json")
    container = read(OUT / "browser/container-verification.json")
    load_probe = read(OUT / "cloud-indexed-http-load.json")
    assert study["status"] == "complete" and len(study["cases"]) == 18
    assert audit["status"] == browser["status"] == unit["status"] == "passed"
    assert visual["status"] == "passed" and len(visual["artifacts"]) == 10
    assert container["status"] == load_probe["status"] == "passed"
    assert container["source_hash"] == load_probe["source_hash"] == study["source_hash"]
    assert (
        browser["local_merge_instruction_reread"] and browser["cloud_outage_degraded_and_recovered"]
    )
    source_checks = verify_sources(study)
    assert study["source_hash"] == browser["source_hash"] == unit["source_hash"]
    assert visual["source_hash"] == study["source_hash"]
    by = {r["case_id"]: r for r in study["cases"]}
    assert by["ablation-legacy"]["legacy_arrivals_match_original"]
    study.setdefault("registered_holdout_seeds", study.get("holdout_seeds", []))
    study["holdout_seeds"] = []
    study["development_validation_seeds"] = [71, 72, 73]
    study["seed_scope_amendment"] = (
        "Seed73 was initially reserved, then also inspected during native correctness regressions. All three are development-validation seeds; traffic inputs and measured results are unchanged."
    )
    atomic_json(OUT / "study.json", study)
    paragraphs = [
        "# 逐車預約瓶頸修正：驗證紀錄",
        "",
        f"凍結來源：`{study['source_hash']}`。本次使用原專案checkout，工作分支為`codex/traffic-stage2`；此Git目錄尚無首筆commit，未上傳、未開PR、未部署遠端。",
        "來源核對："
        + json.dumps(source_checks, ensure_ascii=False)
        + (
            "。城市雲只移除不會採用的路徑搜尋；沿用的17場逐筆核對整段雲端請求與完整輸出。"
            if study.get("source_amendment")
            else "。本輪使用同一份凍結來源。"
        ),
        "",
        "## 真正完成的檢查",
        "",
        f"- 正式18場原生SUMO，共{sum(r['config']['vehicles'] for r in study['cases']):,}筆需求。所有場次保留原始事件、每0.5秒車流、原生tripinfo、路線、換道與來源快照。",
        f"- {unit['tests']}項單元及HTTP／原生模擬整合測試通過；執行命令與工具觀測結果保存在unit-tests.json。",
        "- 起終點、出發時間及初始路線檔逐位元對照歷史場次；精確舊版重跑的逐車抵達時間也與原場次相同。",
        "- 正式三種控制方法共用merge_safe匯流防護與legal_detour車端規劃。所有預約場次的號誌數為零，號誌對照組為24。",
        "- 逐場核對原生抵達、燃料、全需求經過時間、每步停等與回堵積分、實際HTTP決策、服務CPU及來源雜湊。",
        "- 碰撞、車身交疊、未授權進入、傳送、超加速度及超煞車均為零；連續換道沒有被截斷。",
        "- 原車身、煞車及淨空核心計算與歷史來源做AST核對；新增出口前50m預防換道與匯流內部段檢查涵蓋另列。",
        "",
        "## 逐車並行的原始證據",
        "",
        f"- 同路徑跟進：獨立核對{sum(r.get('same_path_headway_pairs_verified', 0) for r in audit['cases']):,}組實測車距，包含前車速度、進度、車長與煞車餘裕。",
        f"- 平行直行：獨立核對{sum(r.get('parallel_straight_pairs_verified', 0) for r in audit['cases']):,}組實測姿態與尺寸；每場另核對64組原生非衝突直線車道證書。",
        "- 轉彎、交叉與匯流維持互斥。每台車各有預約編號，實際車尾離開才釋放。",
        f"- 縮道前的本地連續換道：獨立核對{sum(r.get('continuous_taper_merges_verified', 0) for r in audit['cases']):,}次完成事件，核對至少三秒持續時間、開始時的剩餘距離與速度。路內上游留空檔及隊首前移都使用原生車輛動作。",
        f"- 正式場次的原生換道未啟動重試共{sum(r.get('native_unstarted_retries_verified', 0) for r in audit['cases']):,}次，核對取消舊指令與停穩再發。新增的替代流程可能增加等待，等待時間完整計入；獨立8車故障注入另驗證空檔關閉後的重試，與正式平均分開。",
        "",
        "## 正常網頁操作",
        "",
        f"使用獨立Chrome {browser['browser_version']}，從http://127.0.0.1:8080的原本表單啟動四場各48輛的真實SUMO。四場分別操作改善預約、舊版、接近速限與感應號誌，逐場核對48筆需求的完成、在路與未插入數。改善預約與感應小場次各要求48輛完成；歷史基準的截止結果照原數顯示。",
        "重新載入歷史結果、讀取正式480輛場次，再回放1,440輛壓力場次；選取實際平行預約車輛，核對指令及預約編號，再選正在縮道的車輛，核對低速連續換道指令。三張量測圖從正常API載入，另查詢24個路口的本機城市雲保存紀錄。390px寬度沒有橫向溢出，減少動態效果設定與JavaScript錯誤檢查通過。",
        "助理另逐張檢視三張統計圖及七張正常網頁截圖，圖檔雜湊與檢視紀錄保存於visual-review.json。",
        "正常網頁曾發現歷史查詢掃描整份約1.8GB資料庫，讀取4.3209秒而超過2秒期限。新增部署啟動索引後，同一份歷史資料讀取約0.0039秒、完整內容雜湊相同，473,786筆事件保留；正常入口與本機容器都會自動執行冪等遷移。資料庫與計算核心的版本分別保存。",
        "修正前後四組各48車的需求、初始路線與逐車抵達時間完全相同，原第一次驗證的歷史查詢失敗紀錄另存。索引完成後，另以實際766車快照、認證HTTP與既有資料庫執行五次獨立雲端負載測試，回應約219–254毫秒，均符合原一秒期限；此測試沒有啟動SUMO，也不加入交通平均。",
        "另外從正常表單選擇本機容器worker，完成一場48車無號誌SUMO。實際Linux worker的初始規劃輸出與SUMO原生路線逐筆相同，重新載入歷史與容器城市雲的24路口紀錄也通過。此項驗證新的容器啟動及資料庫遷移入口，與18場正式比較分開保存。",
        "",
        "第一場正常表單另在120–180秒刻意中斷本機城市雲，實際觀察既有region-cloud-degraded替代模式，路側保留衝突檢查，雲端恢復後讀回保存狀態。此項替代模式僅在刻意中斷測試中使用。",
        "",
        "畫面與機器紀錄在[browser資料夾](../results/reservation-improvement/browser/)。操作檢查由助理完成，使用者的最終認可另由使用者確認。",
        "",
        "## 結果的適用範圍",
        "",
        "- 研究使用24路口特定幾何、三組通勤種子及一組集中目的地壓力需求；完成分母、城外等待與截止殘留一起呈現。",
        "- 合法繞行是新增的替代處理：錯車道隊首停等10秒後，沿當前車道合法方向回到同一目的地。它會增加部分車輛的路程，實際時間與距離全部計入，三種主要控制法共用同一規則。",
        "- 隨機故障保留獨立事件種子與實體維修車。既有park_and_walk救援方式包含人員步行時間模型；它與維修車的原生行駛紀錄分開保存。",
        "- 城市雲與區域服務本次都在本機，SUMO為同步步進。此資料比較控制策略，遠端WAN與公有雲延遲另需實測。",
        "- 所有開發失敗與診斷另存development-*，正式平均只採study.json列出的完成場次及明確標記的歷史基準。",
        "",
        "[完整結果](RESERVATION_IMPROVEMENT.md)・[實驗協議](RESERVATION_EXPERIMENT_PROTOCOL.md)・[獨立稽核](../results/reservation-improvement/audit.json)・[逐場CSV](../results/reservation-improvement/metrics.csv)",
    ]
    (ROOT / "docs/RESERVATION_VALIDATION.md").write_text(
        "\n".join(paragraphs) + "\n", encoding="utf-8"
    )
    index = [
        "# 逐車預約改善：正式資料入口",
        "",
        "本資料夾以study.json列出的18場作正式比較，開發反例與被排除的執行中斷樣本分開保存。",
        "",
        "[完整結果](../../docs/RESERVATION_IMPROVEMENT.md)・[驗證紀錄](../../docs/RESERVATION_VALIDATION.md)・[實驗規則](../../docs/RESERVATION_EXPERIMENT_PROTOCOL.md)・[逐場CSV](metrics.csv)・[獨立稽核](audit.json)",
        "[1,440筆逐車抵達配對](paired-arrivals.csv)・[執行環境](environment.json)・[正常網頁操作證據](browser/verification.json)",
        "[城市雲完整輸出核對](cloud-equivalence.json)・[計算剖析](cloud-deadline-profile.txt)"
        if study.get("source_amendment")
        else "",
        "",
        f"交付來源：`{study['source_hash']}`。逐場來源另列metrics.csv及config.json。正常網頁：http://127.0.0.1:8080。",
        "",
        "## 正式場次",
        "",
    ]
    for row in study["cases"]:
        result = row["summary"]
        index.append(
            f"- **{row['case_id']}**：完成{result['completed']}/{result['vehicles']}、在路{result['unfinished']}、未插入{result['not_inserted']}；[原始資料](../{row['run_id']}/)。"
        )
    index += [
        "",
        "## 診斷與保存",
        "",
        "- browser保存正常網頁操作與回放截圖；單元測試暫存由測試自行清理。",
        "- development-*保存開發與環境反例，正式平均只使用上列場次。",
        "- native-retry-counterexample.json保存換道未啟動的原生故障注入反例；該測試與正式車流分開。",
        "- study.json中的excluded_attempts記錄非預期中斷樣本，完整原始檔留在對應run_id資料夾。",
        "- reproduction.json記錄本機重跑套件與SHA-256；大份原生輸出保留在原專案results資料夾。",
        "",
    ]
    (OUT / "README.md").write_text("\n".join(index), encoding="utf-8")
    readme_path = ROOT / "README.md"
    text = readme_path.read_text(encoding="utf-8")
    start = text.index("最新操作見")
    end = text.index("\n\n", start)
    text = (
        text[:start]
        + f"最新操作見[城市實作說明](docs/CITY_IMPLEMENTATION.md)。本次完成18場同車流正式比較、{unit['tests']}項測試及正常網頁操作檢查，結果見[逐車預約瓶頸修正與重跑](docs/RESERVATION_IMPROVEMENT.md)，證據見[本次驗證紀錄](docs/RESERVATION_VALIDATION.md)，重跑規則見[實驗協議](docs/RESERVATION_EXPERIMENT_PROTOCOL.md)，資料見[正式資料入口](results/reservation-improvement/README.md)。較早31場主實驗與2場容量補測保留於[尖離峰歷史比較](docs/PEAK_RESULTS.md)，作改善前基準；[城市歷史結果](docs/CITY_RESULTS.md)及原四路口功能一併保留。"
        + text[end:]
    )
    readme_path.write_text(text, encoding="utf-8")
    print("Final native and normal-page verification record written", flush=True)


if __name__ == "__main__":
    main()
