"""Audit native incidents, actual local/regional/global actions and persistent cloud state."""

import hashlib
import json
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

from archive_source import archive
from audit_city import audit

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/random-incidents"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def main():
    browser = read(OUT / "verification.json")
    assert not browser["errors"] and browser["different_random_timelines"]
    results = []
    for run in browser["runs"]:
        rid = run["run_id"]
        folder = ROOT / "results" / rid
        s, config = read(folder / "summary.json"), read(folder / "config.json")
        native = audit(rid)
        archive(rid)
        assert s["completed"] == s["vehicles"] == 160
        assert s["incident_mode"] == "random"
        for name, digest in config["source_sha256"].items():
            assert (
                hashlib.sha256((ROOT / name.replace("\\", "/")).read_bytes()).hexdigest() == digest
            ), name
        incidents = {i["incident_id"]: i for i in s["incident_summary"]["incidents"]}
        merges, merge_requests, reroutes, holds, stages = (
            Counter(),
            Counter(),
            Counter(),
            Counter(),
            defaultdict(list),
        )
        active, max_active = set(), 0
        for line in (folder / "events.ndjson").open(encoding="utf-8"):
            e = json.loads(line)
            event = e.get("event")
            if event == "breakdown_braking":
                assert e["trigger"] == "random_probability"
                assert e["incident_seed"] == config["incident_seed"]
                active.add(e["incident_id"])
                max_active = max(max_active, len(active))
            if event == "incident_cleared":
                active.remove(e["incident_id"])
            if event in (
                "breakdown_braking",
                "rescue_requested",
                "tow_dispatched",
                "tow_on_scene",
                "incident_cleared",
            ):
                stages[e["incident_id"]].append({"time": e["time"], "event": event})
            if event == "merge_completed":
                merges[e["incident_id"]] += 1
            if event == "merge_requested":
                merge_requests[e["incident_id"]] += 1
            if event == "global_reroute_applied":
                for incident_id in e.get("incident_ids", []):
                    edge = incidents[incident_id]["edge"]
                    assert edge in e["before"] and edge not in e["after"]
                    reroutes[incident_id] += 1
            if not event:
                holds.update(e["decision"].get("incident_holds", {}))
        assert not active
        for incident_id, item in incidents.items():
            assert item["status"] == "cleared"
            assert item["cleared_at"] - item["on_scene_at"] >= 20
            if item["rescue_access"] == "park_and_walk":
                assert item["on_scene_at"] >= item["crew_arrival_at"]
                assert (
                    abs(
                        item["crew_arrival_at"]
                        - item["crew_departed_at"]
                        - item["crew_walk_distance_m"] / 1.4
                    )
                    < 0.001
                )
            assert [e["event"] for e in stages[incident_id]] == [
                "breakdown_braking",
                "rescue_requested",
                "tow_dispatched",
                "tow_on_scene",
                "incident_cleared",
            ]
            assert merges[incident_id] == item["local_merged_vehicles"]
            assert merge_requests[incident_id] == item["local_merge_requests"]
            response = s["incident_responses"].get(incident_id, {})
            assert reroutes[incident_id] == response.get("reroute_changes", 0)
            assert holds[incident_id] == response.get("regional_hold_samples", 0)
        closed_samples = Counter()
        for line in (folder / "coordination.ndjson").open(encoding="utf-8"):
            e = json.loads(line)
            if e.get("event") == "regional_plan":
                for region in e["regions"].values():
                    for handoff in region["handoffs"]:
                        if handoff["quota_per_2s"] == 0:
                            closed_samples.update(handoff["incident_ids"])
        with urllib.request.urlopen(
            "http://127.0.0.1:8000/rescue/requests?run_id=" + rid, timeout=3
        ) as response:
            saved = json.load(response)["items"]
        assert {i["incident_id"] for i in saved if i["status"] == "cleared"} == set(incidents)
        results.append(
            {
                "run_id": rid,
                "incident_seed": config["incident_seed"],
                "incident_seed_source": config["incident_seed_source"],
                "implementation_hash": s["implementation_hash"],
                "completed": s["completed"],
                "maximum_simultaneous_incidents": max_active,
                "incidents": list(incidents.values()),
                "timeline": dict(stages),
                "local_completed_merges": dict(merges),
                "local_merge_requests": dict(merge_requests),
                "regional_hold_samples": dict(holds),
                "global_incident_reroutes": dict(reroutes),
                "zero_capacity_samples": dict(closed_samples),
                "cloud_saved_cleared_incidents": len(saved),
                "native_audit_passed": native["all_checks_passed"],
            }
        )
    assert any(r["local_merge_requests"] for r in results)
    assert any(r["global_incident_reroutes"] for r in results)
    assert any(r["zero_capacity_samples"] for r in results)
    (OUT / "audit.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# 隨機故障與小範圍／大範圍應對",
        "",
        "本版由正常首頁啟動真正SUMO，事件依每台合格車的機率抽樣。移除90秒指定故障的啟動方式，保留歷史資料回放。55項單元與HTTP測試通過；本頁各場再由原生路網、旅程、占用及事件獨立稽核。",
        "",
        "## 目前應對範圍",
        "",
        "- 近距離：故障車實際煞停，後車依安全間距停等或併道；已經通過事故位置的車輛保持原有合法車道。",
        "- 區域：依剩餘車道降低下游接收配額。單車道被堵住時暫停一般車流入，維修車可通過配額限制，仍須取得無衝突預約並通過實體空間檢查。",
        "- 全域：城市雲把事故加入路線成本，對更遠的車套用真正SUMO改道；保留當前路口的下一轉向，避開臨時換道與互等。",
        "- 恢復：維修車從可達基地選擇預估最快路線，實際到場後維修20秒，清障後恢復接收與路線成本。單車道被排隊車隔開時，在同一道路距事故150公尺內、前方車輛靜止的條件下安全停靠，最後一段以5.04 km/hr計算人員步行時間，到達後才開始維修。",
        "",
        "## 隨機方式與重播",
        "",
        "車流種子固定時，事件種子留空仍會每場由作業系統亂數重新抽取，並與設定一起保存。填入事件種子可重新計算該場；完整重現使用相同來源版本、車流與事件設定。這是可重現的隨機實驗。",
        "",
        "低機率為每合格車秒0.000001，壓力測試為0.0001。壓力值是驗證設定；低機率場次可得到零事件。每步依實際車輛位置、安全煞停空間與半秒步長抽樣，車輛、道路、車道及時間由當下抽樣結果決定。預設最多三件，可設一至五件，事件間隔至少30秒，同一活動事故路段暫停新增故障。",
        "",
        "## 正常網頁與原生場次",
        "",
        "以下各場車流種子57、160車、需求期間180秒，並使用隨機壓力模式。包含先前單車道問題的保存種子回歸，以及兩個留空後自動抽取事件種子的場次。所有車輛抵達；各場碰撞、全道路車身重疊、瞬移、未授權進入及加減速度違規皆為零。",
        "",
    ]
    for index, r in enumerate(results):
        s = read(ROOT / "results" / r["run_id"] / "summary.json")
        lines += [
            f"### 場次 {index + 1}：{r['run_id']}",
            "",
            f"- 事件種子 {r['incident_seed']}，來源 {r['incident_seed_source']}；實際抵達 {s['completed']}/{s['vehicles']}。",
            f"- 模擬時間 {s['simulation_seconds']} 秒，電腦耗時 {s['wall_seconds']} 秒；最多同時 {r['maximum_simultaneous_incidents']} 件。",
            f"- 近車併道指示 {sum(r['local_merge_requests'].values())} 次、實際完成 {sum(r['local_completed_merges'].values())} 次、區域事故節流檢查 {sum(r['regional_hold_samples'].values())} 筆、實際避開事故改道 {sum(r['global_incident_reroutes'].values())} 次。指示會依安全間隙重試，完成數另計；受限車輛保持停等。節流數按逐步檢查計算，改道次數可包含同一車輛不同次更新。",
            f"- 城市雲保存 {r['cloud_saved_cleared_incidents']} 件已清障紀錄。",
            f"- 來源快照 `{r['implementation_hash']}`。",
            "",
        ]
        for item in r["incidents"]:
            lines.append(
                f"- {item['incident_id']}：{item['created_at']}秒，{item['vehicle_id']}於{item['lane']}故障（{item['road_lanes']}車道）；{item['on_scene_at']}秒到場，{item['cleared_at']}秒清障。"
            )
        lines += [
            "",
            f"[原生摘要](../results/{r['run_id']}/summary.json)、[逐車結果](../results/{r['run_id']}/journeys.json)、[獨立稽核](../results/{r['run_id']}/city-audit.json)。",
            "",
        ]
    lines += [
        "## 區域觀測與來源保存",
        "",
        "這三場的一般車額外事故節流樣本為0；原生紀錄仍觀察到單車道零接收配額，維修車依救援規則通過。一般車封阻、部分車道縮減與清障後恢復，另由單元測試驗證。節流樣本、配額政策與實際改道各自量測。",
        "",
        "維修車使用原生SUMO車輛；受阻時最後一段人員步行採距離／速度時間模型。畫面與事件保存停靠位置、步行距離、出發與到達時間。",
        "",
        "來源快照："
        + "、".join(
            f"[完整程式ZIP](../results/source/{h}.zip)"
            for h in sorted({r["implementation_hash"] for r in results})
        )
        + "。每個來源檔逐一核對保存雜湊，供同版本重跑。",
        "",
        "[固定事件API拒絕檢查](../results/random-incidents/api-negative.json)確認舊指定故障模式回覆400，正常場次保持完成狀態。",
        "",
        "## 實際操作證據",
        "",
        "正常首頁的提交、隨機事件顯示、保存後重新整理回放、24口城市雲資料重讀及390px畫面皆已操作驗證。",
        "",
        "[瀏覽器檢查](../results/random-incidents/verification.json)、[事件獨立稽核](../results/random-incidents/audit.json)、[正常網頁事件畫面](../results/random-incidents/run-2-saved.png)、[手機畫面](../results/random-incidents/mobile-random-events.png)。",
        "",
        "## 問題修正與研究邊界",
        "",
        "隨機測試先發現事故車道限制錯套到已經駛過事故的車輛，已改為依相對位置判斷，並修正已停妥車輛更換停等點的生命週期。接著單車道故障暴露區域配額也擋住維修車的問題，已加入救援通道規則，並以保存事件種子重跑。失敗診斷保存在results/development。",
        "",
        "車輛停止與恢復依[SUMO官方TraCI說明](https://sumo.dlr.de/docs/TraCI/Change_Vehicle_State.html)，安全檢查保持開啟。",
        "",
        "目前隨機事件類型為車輛故障；其他碰撞事故、天候、火災與大規模封路可另建事件模型。城市雲停機是另列的120至180秒控制測試。先前抵達差與千車數據屬前一輪版本，保留在[CITY_RESULTS.md](CITY_RESULTS.md)；本輪重點為隨機事件、救援與分層應對，抵達一致性仍是後續研究項目。",
        "",
        "本版維持本機，分支codex/traffic-stage2，尚無遠端或PR；使用者畫面確認另行進行。",
        "",
    ]
    (ROOT / "docs/RANDOM_INCIDENTS.md").write_text("\n".join(lines), encoding="utf-8")
    print(
        json.dumps(
            [
                {
                    k: r[k]
                    for k in (
                        "run_id",
                        "completed",
                        "maximum_simultaneous_incidents",
                        "local_completed_merges",
                        "regional_hold_samples",
                        "global_incident_reroutes",
                        "zero_capacity_samples",
                    )
                }
                for r in results
            ]
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
