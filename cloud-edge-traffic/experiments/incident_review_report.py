"""Explain measured facts and borrowed incident-response ideas separately."""

import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from experiments.advance_matrix import ROOT, read
from experiments.incident_review import OUT

NAMES = {"reservation": "無燈號自適應", "local": "智慧號誌", "fixed": "普通號誌"}


def main():
    data = read(OUT / "analysis.json")
    assert data["status"] == "passed"
    rows = [
        next(r for r in data["runs"] if r["mode"] == m) for m in ("fixed", "local", "reservation")
    ]
    plt.rcParams.update(
        {"font.family": "Microsoft JhengHei", "axes.unicode_minus": False, "font.size": 12}
    )
    fig, ax = plt.subplots(figsize=(11, 5), constrained_layout=True)
    left = [0.0, 0.0, 0.0]
    for key, label, color in [
        ("mean_departure_wait_s", "發車前等待", "#788ca4"),
        ("mean_physical_stop_s", "車速不超過0.36 km/hr的停車", "#e69a36"),
        ("mean_nonstopped_s", "其餘行駛時間", "#159c96"),
    ]:
        values = [r[key] for r in rows]
        ax.barh(range(3), values, left=left, label=label, color=color)
        for i, value in enumerate(values):
            if value > 25:
                ax.text(left[i] + value / 2, i, f"{value:.2f}", ha="center", va="center")
        left = [a + b for a, b in zip(left, values)]
    for i, value in enumerate(left):
        ax.text(value + 6, i, f"總計 {value:.2f}s", va="center")
    ax.set_yticks(range(3), [NAMES[r["mode"]] for r in rows])
    ax.invert_yaxis()
    ax.set_xlim(0, 940)
    ax.set_xlabel("每輛車平均秒數：要求發車 → 實際抵達")
    ax.set_title("隨機故障：多出的98.22秒，同時包含停車與較慢的行駛")
    ax.legend(loc="lower right")
    ax.grid(axis="x", alpha=0.15)
    fig.supxlabel("每種控制一組車流種子74、事件種子91573；平均為720輛車的本場結果。", fontsize=9)
    fig.savefig(OUT / "time-decomposition.png", dpi=150)
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(11, 5), constrained_layout=True)
    for r, color in zip(rows, ("#7a8ba5", "#e49430", "#159c96")):
        points = [
            json.loads(line)
            for line in (ROOT / "results" / r["run_id"] / "frames.ndjson").open(encoding="utf-8")
        ]
        ax.plot(
            [p["time"] for p in points],
            [p["arrived"] for p in points],
            color=color,
            label=NAMES[r["mode"]],
        )
        ax.scatter([r["simulation_end_s"]], [720], color=color)
        ax.annotate(
            f"{r['simulation_end_s']:g}s",
            (r["simulation_end_s"], 720),
            xytext=(0, 7),
            textcoords="offset points",
            ha="center",
            color=color,
        )
    ax.axvline(900, color="#3b5065", linestyle="--", label="需求結束900秒")
    ax.axvspan(178.5, 399, color="#e49430", alpha=0.1, label="兩場自適應方法的事故期間範圍")
    ax.set(
        xlabel="模擬時間（秒）",
        ylabel="累積抵達車輛",
        ylim=(0, 790),
        title="無燈號與智慧號誌均於400秒前清障，後段疏散仍有差距",
    )
    ax.legend(loc="lower right")
    ax.grid(alpha=0.15)
    fig.supxlabel("依原生保存影格繪製；不同控制抽到的實際事故位置不同。", fontsize=9)
    fig.savefig(OUT / "arrival-timeline.png", dpi=150)
    plt.close(fig)
    a, b = (next(r for r in rows if r["mode"] == m) for m in ("reservation", "local"))
    lines = [
        "# 隨機故障差距：已測事實、程式邏輯與後續策略",
        "",
        "本文件以已完成的同版本十二場資料為基礎，新增只讀分析與報告錄影；交通控制程式及既有數據保持原版。每種情境目前一組配對車流種子，平均值是本輪車輛平均。",
        "",
        "## 先回答目前哪裡較差",
        "",
        "以整段平均耗時看，故障是無燈號相對智慧號誌明顯落後的情境。離峰僅慢0.636秒、通勤較短24.197秒、集中較短12.934秒。若改看已抵達車輛的累積停車，集中車潮仍較長：191.978對171.107秒；其城外等待也較多。集中智慧號誌仍有47輛未完成，完整比較持續保留這些需求。",
        "",
        "## 已核對的差距",
        "",
        "- 故障：無燈號與智慧號誌均720輛抵達，平均全旅程停車108.330／60.775秒；含發車等待的平均耗時492.050／393.829秒。",
        "- 增加的98.221秒，可拆成停車多47.555秒、其餘行駛時間多50.701秒、發車前等待少0.035秒。這是同一批旅程欄位的算術分解。",
        f"- 實際平均路程{a['mean_actual_route_m']:.3f}／{b['mean_actual_route_m']:.3f}公尺，只差{a['mean_actual_route_m'] - b['mean_actual_route_m']:.3f}公尺。路程長度接近，較慢行駛與排隊消散值得優先檢查。",
        "- 到600秒，兩場均抵達166輛；到900秒為338／389輛，1200秒為523／649輛。差距在事故清除後與後續需求進入時擴大。",
        "- 最後清障為382／399秒，反而是無燈號較早；全需求清空為1724／1366.5秒。救援最後完成時刻，並不能單獨解釋整體差距。需求持續到900秒，因此清障到清空的區間也包含後續車流。",
        "",
        "![耗時分解](time-decomposition.png)",
        "",
        "![抵達曲線](arrival-timeline.png)",
        "",
        "## 比較的限制：同一隨機規則，實際事故不同",
        "",
        "兩者使用相同事件種子91573與每合格車秒0.0001的機率，但抽樣對象是當下符合安全停車條件的行駛車。控制方式改變車速、路線與候選集合，實際事件也會不同。這組結果描述完整系統表現，尚未量出完全相同事故下的純策略因果差。",
        "",
        "|控制|故障路段|發生秒|清除秒|占道秒|到場方式|",
        "|---|---|---:|---:|---:|---|",
    ]
    for r in (a, b):
        for i in r["incidents"]:
            lines.append(
                f"|{NAMES[r['mode']]}|{i['edge']}|{i['created']:g}|{i['cleared']:g}|{i['blocked_lane_seconds']:g}|{i['rescue_access']}|"
            )
    lines += [
        "",
        "## 現有智慧號誌做了什麼",
        "",
        "事故通報、維修車派遣、近端安全併道、區域通知與城市雲遠處改道共用相同程式。智慧號誌沒有另一套隱藏的強化救援模組。兩場各清除三件事故；無燈號完成14輛近端併道、智慧號誌完成6輛，數量較多也不等於全程較快。",
        "",
        "選向的核心分數為：該方向需求＋0.1×最久等待－出口壅塞懲罰。智慧號誌最短綠燈5秒，有競爭需求時檢查45秒服務與60秒等待門檻；無競爭需求可繼續服務。",
        "",
        "無燈號成組模式已呼叫同一個signal_decision函式。差異在於它還要檢查逐車通行授權、實際車尾清空、出口接收空間及安全間隔；最短服務時間另依量到的清空時間調整為5至20秒。兩者共用選向公式，實際放行方式仍然不同。",
        "",
        "程式入口：[智慧號誌選向](../../services/region/signal_policy.py)、[無燈號成組模式](../../services/edge/reservation_hybrid.py)、[共同事故處理](../../simulation/incidents.py)。",
        "",
        "約五秒保存影格的診斷顯示：無燈號停車樣本中，許多車仍附有approach_at_road_limit狀態；它代表依道路速限接近，不能直接解讀成該指令要求停車。成組等待與切換清空也有出現。這些是停車當下的關聯標籤；真正累積停車採原本0.5秒物理速度統計。",
        "",
        "## 可以借用的公開方法",
        "",
        "1. **事故專用與恢復方案**：FHWA介紹在事故期間調整替代道路的時制，讓替代路線取得較多通行時間。我們可以讓城市雲指出要疏通的走廊，再由沿路路側協調成組放行與調速，保留無燈號。來源：[FHWA事故應變與替代時制](https://ops.fhwa.dot.gov/publications/fhwahop10050/appb.htm)。",
        "2. **通過間隔與壅塞辨識**：SUMO公開感應控制的max-gap與jam-threshold設定。可借用『一段時間沒有實際通過，就重新評估服務組別』的觀念；目前已具備出口空間檢查，可再以實際通過量判斷服務是否有效。來源：[SUMO感應號誌文件](https://sumo.dlr.de/docs/Simulation/Traffic_Lights.html#parameters)。",
        "3. **上下游壓力**：Varaiya（2013）的Max Pressure研究依鄰近轉向佇列選擇服務組別。我們可研究在分數中同時考慮下游剩餘儲車空間、事故後剩餘車道與實際通過能力；論文的主要理論採無限儲車點佇列，套用本專案時要保留有限道路與安全限制。論文：[全文](https://xnfz.seu.edu.cn/file/up_document/2023/05/KMzl6Rq6h9c04Q6X.pdf)，[DOI](https://doi.org/10.1016/j.trc.2013.08.014)。",
        "",
        "下一版建議依序比較：目前版本 → 加入事故／恢復狀態 → 加入實際通過量的群組重評估 → 加入走廊協調。每次維持相同車流與安全限制，再用多組事件種子及共同事故的額外對照，分開量出各項改動的效果。這些是依資料提出的改進方向，尚未換入交通控制核心。",
        "",
        "## 報告錄影",
        "",
        "之前保存的是可重播原生資料與截圖，沒有MP4。這次四支影片直接使用表格對應的無燈號場次，每個保存影格都納入，約30倍壓縮時間，包含全城與大中小路口鏡頭；故障片會近看第一起事故。",
        "",
        "這種方式使影片與本輪平均數完全對應，避免從不同版本挑選特別好或特別差的場次。每種情境只有一個正式種子，因此片名與字幕均標示單次實測。後續取得多次同版本資料後，才適合依平均耗時、停車、完成率與城外等待選出最接近中位表現的影片。",
        "",
        "影片與來源：[錄影資料夾](../presentation-videos/README.md)；量測依據：[分析JSON](analysis.json)、[原本36格與十二場報告](../hybrid-matrix/README.md)。",
        "",
        f"來源程式：`{data['source_hash']}`。公開資料已開啟核對，查核日期2026-12-09。",
    ]
    (OUT / "README.md").write_text("\n".join(lines), encoding="utf-8")
    print("Incident review report and two figures written")


if __name__ == "__main__":
    main()
