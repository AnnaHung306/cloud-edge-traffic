"""Build the presentation and report from the frozen v13 observations.

This authoring tool reads research outputs; it does not run or change traffic control.
All outputs are collected under deliverables, including review proofs.
"""

from __future__ import annotations

import html
import json
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "deliverables/雲邊交通專題_簡報與報告"
ASSETS = OUT / "assets"
QA = OUT / "qa"
SOURCE = ROOT / "results/hybrid-matrix"
DATA = json.loads((SOURCE / "comparison.json").read_text("utf-8"))
HASH = DATA["source_hash"]
SCENARIOS = ["commute", "offpeak", "surge", "random"]
MODES = ["fixed", "local", "reservation"]
SC = {"commute": "一般通勤", "offpeak": "離峰", "surge": "集中車潮", "random": "隨機故障"}
MO = {"fixed": "普通號誌", "local": "智慧號誌", "reservation": "無燈號自適應"}
COL = {"fixed": "#87939A", "local": "#142B3B", "reservation": "#008C82"}
RUN = {(r["scenario"], r["mode"]): r for r in DATA["runs"]}
CELL = {(r["scenario"], r["mode"], r["profile"]): r for r in DATA["cells"]}
NAVY, TEAL, INK, GRAY, PAPER = "#142B3B", "#008C82", "#20323D", "#62717A", "#F7F5EF"


def esc(s):
    return html.escape(str(s), quote=True)


def txt(s, x, y, w, size=26, color=INK, weight=400, h=None, align="left", **kw):
    css = f"left:{x}px;top:{y}px;width:{w}px;font-size:{size}px;color:{color};font-weight:{weight};text-align:{align};"
    if h:
        css += f"height:{h}px;"
    return f'<div class="t" style="{css}" data-check="text">{esc(s).replace(chr(10), "<br>")}</div>'


def rule(x, y, w, color="#BBC3C5", thick=1):
    return f'<div class="shape" style="left:{x}px;top:{y}px;width:{w}px;height:{thick}px;background:{color}"></div>'


def rect(x, y, w, h, color, border=None):
    return f'<div class="shape" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px;background:{color};{f"border:1px solid {border};" if border else ""}"></div>'


def line(x1, y1, x2, y2, color=TEAL, thick=2):
    import math

    length, angle = math.hypot(x2 - x1, y2 - y1), math.degrees(math.atan2(y2 - y1, x2 - x1))
    return f'<div class="shape" style="left:{x1}px;top:{y1}px;width:{length}px;height:{thick}px;background:{color};transform-origin:0 0;transform:rotate({angle}deg)"></div>'


def arrow(x1, y1, x2, y2, color=TEAL):
    import math

    a = math.atan2(y2 - y1, x2 - x1)
    s = line(x1, y1, x2, y2, color)
    for shift in (-0.55, 0.55):
        s += line(x2, y2, x2 - 10 * math.cos(a + shift), y2 - 10 * math.sin(a + shift), color)
    return s


def pic(file, x, y, w, h, fit="contain"):
    return f'<img src="assets/{esc(file)}" alt="{esc(file)}" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px;object-fit:{fit}">'


def bullet(items, x, y, w, size=26, gap=70):
    out = ""
    for i, item in enumerate(items):
        out += txt(f"{i + 1:02d}", x, y + i * gap + 2, 40, 18, TEAL, 600)
        out += txt(item, x + 52, y + i * gap, w - 52, size)
    return out


SLIDES = []


def slide(title, chapter, content, notes, foot="", dark=False):
    n = len(SLIDES) + 1
    chapter_name = chapter[3:] if chapter[:2].isdigit() else chapter
    header = txt(
        chapter_name, 60, 30, 1070, 36 if title else 16, NAVY if title else TEAL, 600
    ) + txt(f"{n:02d}", 1150, 30, 70, 16, GRAY, align="right")
    if title:
        header += txt(title, 60, 77, 1160, 21, GRAY, 600) + rule(60, 143, 1160)
    if foot:
        header += txt(foot, 60, 667, 1160, 16, GRAY, h=40)
    SLIDES.append(
        {
            "title": title or "封面",
            "chapter": chapter,
            "notes": notes,
            "html": f'<section class="slide" data-document-role="page" data-label="{esc(title or "封面")}" data-speaker-notes="{esc(notes)}">{header}{content}</section>',
        }
    )


def legend(x=60, y=180):
    s = ""
    for i, mode in enumerate(MODES):
        s += rect(x + i * 210, y + 6, 18, 18, COL[mode]) + txt(
            MO[mode], x + 30 + i * 210, y, 180, 20
        )
    return s


def bars(key, scenarios=SCENARIOS, x=60, y=235, w=1160, h=370, maxval=None, decimals=1):
    maxval = maxval or max(RUN[s, m][key] for s in scenarios for m in MODES) * 1.12
    plotx = x + 150
    plotw = w - 270
    group = h / len(scenarios)
    bh = min(20, (group - 24) / 3)
    out = ""
    for j, scenario in enumerate(scenarios):
        yy = y + j * group
        out += txt(SC[scenario], x, yy + 13, 135, 23, NAVY, 600)
        for i, mode in enumerate(MODES):
            val = RUN[scenario, mode][key]
            by = yy + i * (bh + 4)
            length = val / maxval * plotw
            out += rect(plotx, by + 3, max(1, length), bh, COL[mode])
            out += txt(f"{val:,.{decimals}f}", plotx + length + 10, by - 2, 105, 20, INK, 500)
        out += rule(plotx, yy + group - 13, plotw + 40, "#DADEDA")
    return out


def heatmap(scenario, x, y, w=545, metric="mean_approach_stop_seconds", title=None):
    """A fully editable 3x3 grid; each value is an approach episode metric."""
    out = txt(title or SC[scenario], x, y, w, 27, NAVY, 600)
    xx, yy, cw, rh = x + 112, y + 72, (w - 112) / 3, 70
    for j, size in enumerate([3, 2, 1]):
        out += txt(
            {3: "大／3道", 2: "中／2道", 1: "小／1道"}[size],
            xx + j * cw,
            y + 43,
            cw,
            18,
            GRAY,
            align="center",
        )
    maxval = max(c[metric] for c in DATA["cells"])
    for i, mode in enumerate(MODES):
        out += txt(MO[mode].replace("自適應", ""), x, yy + i * rh + 22, 110, 19, COL[mode], 600)
        for j, size in enumerate([3, 2, 1]):
            v = CELL[scenario, mode, size][metric]
            a = 0.08 + 0.78 * v / maxval if maxval else 0.1
            out += rect(xx + j * cw + 2, yy + i * rh, cw - 4, rh - 4, f"rgba(0,140,130,{a:.3f})")
            out += txt(
                f"{v:.2f}",
                xx + j * cw,
                yy + i * rh + 17,
                cw,
                24,
                "#FFFFFF" if a > 0.55 else INK,
                600,
                align="center",
            )
    return out


def architecture():
    out = ""
    labels = [
        (60, 180, 270, "車端與模擬層", "SUMO ＋ TraCI", "位置、速度、行向\n預約／調速／車尾回報"),
        (
            410,
            180,
            360,
            "路側與區域層",
            "24 個邏輯控制器",
            "4 個區域服務，各管理 6 口\n衝突、接收空間與逐車授權",
        ),
        (880, 180, 340, "城市雲端角色", "全域協調服務", "壅塞彙整、候選路線\n事件保存與歷史查詢"),
    ]
    for x, y, w, small, main, body in labels:
        out += txt(small, x, y, w, 21, TEAL, 600)
        out += rule(x, y + 43, w, NAVY, 2)
        out += txt(main, x, y + 66, w, 30, NAVY, 600)
        out += txt(body, x, y + 125, w, 23)
    out += arrow(335, 340, 397, 340) + txt("狀態／指令", 320, 391, 110, 16, GRAY)
    out += arrow(775, 340, 865, 340) + txt("摘要／協調", 777, 391, 110, 16, GRAY)
    out += rule(60, 445, 1160)
    out += txt("0.5 秒", 60, 485, 240, 44, NAVY, 600) + txt("路側控制迴圈", 60, 548, 270, 22)
    out += txt("4 批 HTTP", 410, 485, 360, 44, NAVY, 600) + txt(
        "每輪按區域送出狀態", 410, 548, 360, 22
    )
    out += txt("約 10 秒", 880, 485, 340, 44, NAVY, 600) + txt(
        "城市層更新與分流", 880, 548, 340, 22
    )
    return out


def citymap():
    profiles = [1, 2, 1, 1, 2, 1, 2, 3, 2, 2, 3, 2, 2, 3, 2, 2, 3, 2, 1, 2, 1, 1, 2, 1]
    out = ""
    for r in range(4):
        for c in range(6):
            x, y = 100 + c * 205, 240 + r * 105
            if c < 5:
                out += line(x, y, x + 205, y, "#BFC6C5", 3)
            if r < 3:
                out += line(x, y, x, y + 105, "#BFC6C5", 3)
    for r in range(4):
        for c in range(6):
            i = r * 6 + c
            x, y = 100 + c * 205, 240 + r * 105
            # Functional node symbols: symbol width encodes lane count.
            p = profiles[i]
            out += rect(
                x - (p * 7 + 9) / 2,
                y - 10,
                p * 7 + 9,
                20,
                TEAL if p == 3 else NAVY if p == 2 else "#87939A",
            )
            out += txt(f"J{i + 1:02d} · {p} 道", x - 65, y + 18, 130, 18, INK, 500, align="center")
    for x, y, reg in [(100, 187, "RA"), (715, 187, "RB"), (100, 610, "RC"), (715, 610, "RD")]:
        out += txt(reg, x, y, 100, 21, TEAL, 600)
    for x, y, xx, yy, name in [
        (305, 240, 305, 204, "N1"),
        (920, 240, 920, 204, "N2"),
        (305, 555, 305, 631, "S1"),
        (920, 555, 920, 631, "S2"),
        (100, 345, 48, 345, "W1"),
        (100, 450, 48, 450, "W2"),
        (1125, 345, 1191, 345, "E1"),
        (1125, 450, 1191, 450, "E2"),
    ]:
        out += line(x, y, xx, yy, TEAL, 2) + txt(
            name, xx - 20, yy - 10, 40, 16, TEAL, 600, align="center"
        )
    return out


def prepare_assets():
    for p in (OUT, ASSETS, QA):
        p.mkdir(parents=True, exist_ok=True)
    mapping = {
        "city.png": SOURCE / "browser/native-commute-city.png",
        "junction-large.png": SOURCE / "browser/native-commute-junction.png",
        "junction-medium.png": SOURCE / "browser/adaptive-platoon.png",
        "appointment.png": SOURCE / "browser/advance-calendar.png",
        "command.png": ROOT / "results/speed-unit/browser/advance-command.png",
        "container-city.png": SOURCE / "browser/container-native-city.png",
        "form.png": SOURCE / "browser/normal-form.png",
        "surge.png": ROOT / "results/presentation-videos/verification/03-surge-scene.png",
        "fault.jpg": ROOT
        / "results/presentation-videos/verification/04-random-failure-scene-decoded.jpg",
        "commute-video.png": ROOT / "results/presentation-videos/verification/01-commute-scene.png",
        "offpeak-video.png": ROOT / "results/presentation-videos/verification/02-offpeak-scene.png",
        "surge-end.jpg": ROOT
        / "results/presentation-videos/verification/03-surge-summary-decoded.jpg",
    }
    manifest = []
    import hashlib

    for name, source in mapping.items():
        shutil.copy2(source, ASSETS / name)
        manifest.append(
            {
                "asset": name,
                "source": source.relative_to(ROOT).as_posix(),
                "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                "kind": "實際網頁回放截圖",
            }
        )
    (OUT / "素材來源.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), "utf-8")
    shutil.copy2(SOURCE / "matrix-36.csv", OUT / "36格完整數據.csv")
    shutil.copy2(SOURCE / "citywide-12.csv", OUT / "12場全城市數據.csv")


def build_slides():
    # Cover deliberately uses an actual experiment, with editable typography.
    slide(
        "",
        "CLOUD × EDGE × MOBILITY",
        rect(0, 0, 1280, 720, PAPER)
        + pic("surge.png", 590, 0, 690, 720, "cover")
        + txt("24 路口\n雲邊協同\n無燈號交通", 60, 155, 510, 56, NAVY, 600)
        + rule(60, 455, 420, TEAL, 3)
        + txt("本機實作與效能評估", 60, 490, 480, 27)
        + txt("SUMO 原生交通模擬\n三種控制 × 四種情境 × 三種路口", 60, 555, 470, 21, GRAY)
        + txt("2026.12", 60, 662, 470, 18, GRAY),
        "本專題把自駕城市的構想縮小成已完成的24路口研究原型。畫面是本輪集中車潮在J11的真實回放；系統同時處理逐車調速、區域協調與城市資料。所有服務於本機及本機Docker執行。",
    )

    out = ""
    for i, (title, sub) in enumerate(
        [
            ("研究目標與完成範圍", "從單一車輛到 24 路口"),
            ("系統架構與部署分工", "車端、路側、區域、城市雲端角色"),
            ("交通控制與事故處理", "遠處預約、成組放行、起步與救援"),
            ("實驗設計與效能結果", "12 場實驗與 36 格路口比較"),
            ("操作展示與完成成果", "實際回放、容器串接與交付資料"),
            ("參考資料", "研究基礎與技術來源"),
        ]
    ):
        yy = 182 + i * 86
        out += (
            txt(f"0{i + 1}", 60, yy, 80, 34, TEAL, 600)
            + txt(title, 165, yy, 620, 30, NAVY, 600)
            + txt(sub, 790, yy + 8, 430, 19, GRAY)
            + rule(165, yy + 65, 1055)
        )
    slide(
        "報告路線",
        "目錄",
        out,
        "簡報與書面依這五章進行。先交代目的與完成範圍，再拆開運算責任和控制技術，最後用同一批原始資料比較效能。第六章列出四項直接相關的研究與技術來源。",
    )

    slide(
        "讓路側對每台車下達明確指令",
        "01 研究目標與完成範圍",
        txt("從『看到燈再停等』\n走向『提前接收時間與速度』", 60, 190, 660, 43, NAVY, 600)
        + bullet(
            [
                "24 路口：大、中、小尺度與車道轉向規則",
                "逐車指令：GUIDE、HOLD、ENTER 與車尾清空",
                "事故處理：近端併道、區域通報、遠端改道",
                "量測結果：全需求耗時、城外等待與未完成車輛",
            ],
            60,
            355,
            1130,
            25,
            69,
        ),
        "研究目標是由路側安排車輛何時進入路口、如何沿途調速。已完成範圍以SUMO中的多車道城市、HTTP服務、隨機事故及可追溯實驗為主。車端狀態來自SUMO與TraCI；城市雲端角色負責全域任務和資料。",
        "完成範圍：本機模擬、HTTP 服務、本機 Docker、正常網頁操作與回放。",
    )

    slide(
        "快的控制留在路側，全域任務交給城市層",
        "02 系統架構與部署分工",
        architecture(),
        "從左至右是實際資料流。TraCI讀取SUMO車輛狀態，每半秒按四區批次傳給區域服務。24個邏輯控制器各管一路口，城市層約每十秒整理壅塞和更新路線。24個控制器由四個區域服務承載，各區六個。",
        "圖 2-1｜實際邏輯架構；24 個控制器由 4 個區域服務承載。",
    )

    out = ""
    for x, title in [(100, "車端代理"), (510, "路側控制器"), (940, "SUMO／紀錄")]:
        out += txt(title, x, 184, 250, 27, NAVY, 600) + line(
            x + 100, 240, x + 100, 600, "#BEC6C8", 1
        )
    for y, x1, x2, label in [
        (285, 200, 610, "狀態＋抵達預估＋行向"),
        (370, 610, 200, "時間窗＋GUIDE 速度上限"),
        (455, 200, 1040, "TraCI 執行加速、煞車與換道"),
        (540, 1040, 610, "車尾清空＋事件保存"),
    ]:
        out += arrow(x1, y, x2, y) + txt(
            label, min(x1, x2) + 25, y - 40, abs(x2 - x1) - 50, 22, NAVY, 500
        )
    slide(
        "一筆預約會走完回報、決策與實際移動",
        "02 系統架構與部署分工",
        out,
        "車輛先提供位置、速度、路線與預估抵達時間。路側回傳目標時間和速度上限，車端透過TraCI執行。進入口前再次檢查車道、出口空間和授權；車尾離開後才釋出占用，事件依run_id和車號保存。",
        "圖 2-2｜指令與實際車輛狀態形成閉合流程。",
    )

    slide(
        "本機容器已實際承接路線計算與控制請求",
        "02 系統架構與部署分工",
        txt("48／48", 60, 187, 420, 78, TEAL, 600)
        + txt("Worker 路線與 SUMO 原生輸入逐車一致", 60, 294, 530, 28, NAVY, 600)
        + txt("4,014", 730, 187, 490, 78, NAVY, 600)
        + txt("實際送入容器 API 的控制請求", 730, 294, 490, 28, NAVY, 600)
        + rule(60, 375, 1160)
        + bullet(
            [
                "Control API：工作佇列、查詢與歷史資料",
                "Worker：獨立執行初始全域路線分配",
                "CPU 配額：Control 與 Worker 各 1 vCPU",
                "網頁重新載入後讀回控制紀錄與預約",
            ],
            60,
            405,
            1140,
            25,
            56,
        ),
        "這頁呈現額外的容器整合驗證，與後面的十二場主比較分開。Control與Worker各有一個vCPU配額，Worker完成48輛車的初始路線分配，輸出和SUMO實際路線逐車一致。4014次控制請求確實送到容器API，網頁再讀回已保存結果。",
        "本機 Docker 整合驗證｜48 輛；初始路線分配與持續控制分別記錄。",
    )

    slide(
        "24 個路口把幹道、支線與社區道路連起來",
        "03 交通控制與事故處理",
        citymap(),
        "地圖為四列六行，四個區域。大路口4個、單向三車道；中路口12個、單向雙車道；小路口8個、單向單車道。八個城市出入口支援進出城，大小路段之間包含56處方向性匯流與展開連接。",
        "圖 3-1｜4 大口、12 中口、8 小口；8 個城市出入口、56 處方向性縮道／展開。",
    )

    slide(
        "車道規則與起步速度進入同一套控制流程",
        "03 交通控制與事故處理",
        pic("junction-large.png", 60, 180, 650, 444, "contain")
        + txt("J11｜單向三車道", 750, 185, 470, 30, NAVY, 600)
        + bullet(
            [
                "依車道設定左轉、直行與右轉",
                "一般車加速度 1.8 m/s²",
                "換道過程持續 3 秒",
                "出口先留接收空間，再核准進入",
                "縮道處逐車併入，保留前後間距",
            ],
            750,
            258,
            470,
            23,
            67,
        ),
        "左圖是正常網頁讀取SUMO資料後的J11大路口。車輛依合法車道轉彎，停止後按加速度限制起步；換道花三秒完成。大小道路連接處使用縮道速度限制、前後距離和目標車道檢查，路口也先確認出口收得下車輛。",
        "圖 3-2｜實際 J11 回放；三種控制共用道路、起步與換道安全設定。",
    )

    out = txt("250 m", 60, 184, 420, 79, TEAL, 600) + txt(
        "進入範圍後開始滾動預約", 60, 287, 470, 27, NAVY, 600
    )
    out += txt("249.4 m", 650, 184, 570, 79, NAVY, 600) + txt(
        "實例首次預約距離；當時車速 38.88 km/hr", 650, 287, 570, 25
    )
    out += pic("appointment.png", 60, 357, 1160, 132) + pic("command.png", 60, 507, 1160, 80)
    out += txt(
        "12 秒：送出預約 → 15 秒：距離 216.1 m、GUIDE → 目標進入 35 秒",
        60,
        613,
        1160,
        24,
        NAVY,
        600,
    )
    slide(
        "遠處先取得目標時間，接近途中持續調速",
        "03 交通控制與事故處理",
        out,
        "預約範圍為250公尺。這台車在12秒時距路口249.4公尺、仍以38.88 km/hr行駛就完成首次預約；15秒時距離216.133公尺，動作為GUIDE，速度上限39.9024 km/hr。35秒是當時預約的目標進入時間。",
        "圖 3-3｜正常網頁的預約與指令截圖；數字來自同一車輛 v000016。",
    )

    slide(
        "低流量逐車預約，高壅塞切成相容車流成組通行",
        "03 交通控制與事故處理",
        pic("junction-medium.png", 60, 178, 575, 444)
        + txt("J07｜雙車道成組通行", 690, 184, 530, 30, NAVY, 600)
        + bullet(
            [
                "排隊達 6 輛，或最久等待達 12 秒",
                "需求＋0.1×最久等待－出口壅塞懲罰",
                "授權逐車發送，前組車尾清空再切換",
                "最低服務時間依清空時間調整為 5–20 秒",
                "安靜條件持續 20 秒後回到遠處預約",
            ],
            690,
            250,
            530,
            23,
            72,
        ),
        "無燈號採自適應策略。低流量時滾動預約；排隊六輛或最久等待十二秒就採成組模式，選向沿用智慧號誌的需求與壅塞評分。每台車仍收獨立授權，且等實際車尾清空才換組；SUMO的這個模式含零個交通號誌物件。",
        "圖 3-4｜J07 實際成組畫面；無燈號模式的 SUMO 號誌物件數為 0。",
    )

    slide(
        "事故由近端併道一路連到城市改道與實體救援",
        "03 交通控制與事故處理",
        pic("fault.jpg", 60, 181, 660, 440)
        + bullet(
            [
                "隨機故障：每合格車秒機率 0.0001",
                "路側：保護故障車與近端安全併道",
                "區域：通知受影響路口並協調通行",
                "城市層：更新成本，讓遠處車輛改道",
                "救援：派車、停靠或步行到場後清障",
            ],
            765,
            185,
            455,
            23,
            88,
        ),
        "故障依當下合格車輛逐車抽樣，測試最多三件。事件出現後近端車先安全併道，區域傳遞影響，城市層為遠處車輛改道。維修車沿道路移動，到場後清除故障。右側流程和左側J16實際事故畫面對應。",
        "圖 3-5｜隨機故障回放，J16 中路口；事件種子 91573。",
    )

    slide(
        "同一個 run_id 串起需求、指令、車輛軌跡與圖表",
        "03 交通控制與事故處理",
        txt("輸入", 60, 195, 320, 36, TEAL, 600)
        + txt("車流／種子／道路\n控制方式／故障規則", 60, 265, 320, 28)
        + arrow(340, 320, 450, 320)
        + txt("過程", 480, 195, 320, 36, TEAL, 600)
        + txt("HTTP 決策／預約\nSUMO 軌跡／事件紀錄", 480, 265, 320, 28)
        + arrow(800, 320, 900, 320)
        + txt("結果", 940, 195, 280, 36, TEAL, 600)
        + txt("全需求耗時／停車\n城外等待／未完成", 940, 265, 280, 28)
        + rule(60, 415, 1160)
        + txt("共同識別：run_id ＋ 車輛編號 ＋ 路口編號 ＋ 模擬時間", 60, 465, 1160, 30, NAVY, 600)
        + txt(
            "凍結來源 ad4e7b6d87bd…｜原始事件、36 格 CSV、12 場摘要與網頁驗證一起保存",
            60,
            543,
            1160,
            23,
            GRAY,
        ),
        "保存資料分成輸入、過程和結果。每場車流種子、OD和控制方式都有來源，處理事件含車號和路口，結果則由同一批事件統計。圖表用run_id回查，來源雜湊固定；書面報告與簡報讀同一份資料。",
    )

    slide(
        "同一城市、同一車流，交叉比較三種控制",
        "04 實驗設計與效能結果",
        txt("3 × 4 = 12 場", 60, 188, 700, 62, TEAL, 600)
        + txt("每場按大、中、小路口整理 → 36 格", 60, 285, 1160, 31, NAVY, 600)
        + bullet(
            [
                "控制：普通號誌／智慧號誌／無燈號自適應",
                "需求：通勤 480、離峰 48、集中 1,440、故障 720 輛",
                "同情境配對車流種子 74；每場上限 3,600 模擬秒",
                "集中車潮新增需求走幹道，保留相同 96 筆社區旅程",
            ],
            60,
            370,
            1160,
            25,
            65,
        ),
        "每種情境各用一組配對車流種子，三種方法讀相同需求和道路，合計十二場。每場再按大中小路口統計通過事件，得到三十六格。集中情境把新增需求放在幹道，社區的96筆旅程維持相同，發車等待與未完成需求都列入結果。",
        "全需求平均觀測耗時＝預定出發至抵達；未完成車累積至 3,600 秒，分母保留全部需求。",
    )

    slide(
        "通勤與集中耗時較短，故障情境仍有差距",
        "04 實驗設計與效能結果",
        legend() + bars("restricted_mean_elapsed_seconds"),
        "此圖使用所有需求的平均觀測耗時。通勤無燈號251.934秒、智慧276.131秒。離峰兩者接近。集中無燈號808.678秒、智慧821.612秒，其中智慧在3600秒仍有47輛在途。故障無燈號492.050秒、智慧393.829秒。這組資料呈現各情境不同結果。",
        "圖 4-1｜全需求平均觀測耗時（秒）。集中智慧號誌 47 輛的觀測累積至 3,600 秒。",
    )

    out = txt("1,440／1,440", 60, 186, 680, 67, TEAL, 600) + txt(
        "無燈號集中車潮全數抵達", 60, 282, 680, 31, NAVY, 600
    )
    out += txt("1,924.5 秒", 60, 358, 680, 51, NAVY, 600) + txt(
        "全城清空；普通號誌為 2,426.5 秒", 60, 431, 680, 25
    )
    out += txt("智慧號誌：1,393 輛抵達\n截止時 47 輛仍在途", 60, 514, 650, 28)
    out += pic("surge-end.jpg", 760, 190, 460, 410, "contain")
    slide(
        "集中車潮的改善同時看抵達數與清空時間",
        "04 實驗設計與效能結果",
        out,
        "1440輛集中需求中，無燈號在1924.5秒全數抵達，普通號誌在2426.5秒清空。智慧號誌到3600秒抵達1393輛，還有47輛在途。右圖是無燈號同一場的最終回放結算，完整需求保留在圖表與統計中。",
        "圖 4-2｜集中車潮完成數與清空時刻；右為同一場實際結算畫面。",
    )

    slide(
        "城外等待獨立列出，效能比較保留每一輛需求",
        "04 實驗設計與效能結果",
        legend()
        + bars("exterior_pending_vehicle_seconds", ["surge"], y=270, h=170, decimals=1)
        + txt("無燈號：85,130 車秒", 60, 493, 1160, 35, TEAL, 600)
        + txt("智慧號誌：6,230 車秒；普通號誌：268,264.5 車秒", 60, 553, 1160, 28, NAVY)
        + txt(
            "城外等待是所有入口車輛等待時間的總和；它已包含在全需求耗時。", 60, 611, 1160, 23, GRAY
        ),
        "集中車潮的無燈號城外等待85130車秒，高於智慧6230車秒，也低於普通268264.5車秒。車秒是多車累積的時間，不能當成每車平均。這些時間已計入全需求耗時，所有入口車輛保留，系統關閉額外入城配額，使用道路實際可插入條件。",
        "圖 4-3｜集中車潮城外累積等待（車秒）；額外入城配額關閉，保留物理插入條件。",
    )

    slide(
        "分流後的抵達時間差也逐批量測",
        "04 實驗設計與效能結果",
        legend()
        + bars("arrival_spread_p95_seconds")
        + txt(
            "同起終點、同 30 秒出發桶，取完整多車批次的最早與最晚抵達差。", 60, 615, 1160, 22, GRAY
        ),
        "城市分流除了看全程耗時，也按同起終點和同30秒出發桶比較抵達差。此圖呈現完整多車批次抵達差的P95。通勤無燈號116秒、智慧215秒；通勤60秒內批次比例為74/91、81.32%。集中智慧有12組未完整批次，分開列出；圖使用完整批次。",
        "圖 4-7｜完整批次抵達差 P95（秒）；集中智慧完整 88 組、未完整 12 組，其餘方法各 100 組完整。",
    )

    slide(
        "大、中、小路口：通勤與離峰逐格對照",
        "04 實驗設計與效能結果",
        heatmap("commute", 60, 185)
        + heatmap("offpeak", 675, 185)
        + txt("指標：單次路口接近事件的平均停車秒數", 60, 563, 1160, 29, NAVY, 600)
        + txt(
            "以 0.5 秒速度取樣，依該次通過的路口尺度彙整；顏色越深代表停車越久。",
            60,
            613,
            1160,
            22,
            GRAY,
        ),
        "這兩張圖把全旅程切成每一次路口接近事件，再依單向車道數分成大中小口。數值是平均停車秒數，和全旅程平均停車為不同單位。每一格的通過數、P95、免停車比例及未完成接近數都保存在36格完整CSV中。",
        "圖 4-4｜18 格路口事件數據；三種方法共用相同道路與車流。",
    )

    slide(
        "大、中、小路口：集中與隨機故障逐格對照",
        "04 實驗設計與效能結果",
        heatmap("surge", 60, 185)
        + heatmap("random", 675, 185)
        + txt("新增集中需求沿幹道行駛，社區需求與一般通勤相同", 60, 563, 1160, 29, NAVY, 600)
        + txt(
            "每格包含實際通過事件；跨尺度旅程會經過多個路口，路口事件數逐次累計。",
            60,
            613,
            1160,
            22,
            GRAY,
        ),
        "集中和故障也使用相同分法，合併上一頁一共三十六格。集中新增車流走幹道；中小路口承擔原社區和既有幹支線需求。旅程經過多個路口，所以通過事件數和城市車輛數分別統計。",
        "圖 4-5｜另外 18 格路口事件數據；完整數值列於書面與 CSV。",
    )

    slide(
        "故障差距分布在停車與行駛兩部分",
        "04 實驗設計與效能結果",
        txt("＋98.221 秒／車", 60, 184, 1160, 61, NAVY, 600)
        + txt("無燈號相對智慧號誌的全需求耗時差", 60, 277, 1160, 28)
        + rule(60, 344, 1160)
        + txt("＋47.555 秒", 60, 390, 525, 44, TEAL, 600)
        + txt("累積停車差", 60, 458, 525, 26)
        + txt("＋50.701 秒", 680, 390, 540, 44, NAVY, 600)
        + txt("其餘行駛差", 680, 458, 540, 26)
        + txt("發車前等待差 −0.035 秒；三部分依旅程欄位相加。", 60, 542, 1160, 23, GRAY)
        + txt(
            "兩場各清除 3 件隨機故障；實際位置隨當下合格車輛抽樣而變化。",
            60,
            603,
            1160,
            24,
            NAVY,
            500,
        ),
        "兩方法在故障情境都完成720輛，但無燈號多98.221秒。算術拆分為停車多47.555秒，其餘行駛多50.701秒，發車等待少0.035秒。兩場各清三件事故，位置隨當下合格車輛而不同。最後清障是無燈號382秒、智慧399秒，而全城清空分別1724與1366.5秒。",
        "圖 4-6｜同版本旅程欄位分解，數值四捨五入至小數三位。",
    )

    slide(
        "四種情境都有同場實際回放錄影",
        "05 操作展示與完成成果",
        pic("commute-video.png", 60, 178, 550, 350)
        + pic("fault.jpg", 670, 178, 550, 350)
        + txt("一般通勤｜46.83 秒", 60, 551, 550, 29, NAVY, 600)
        + txt("隨機故障｜64.67 秒", 670, 551, 550, 29, NAVY, 600)
        + txt(
            "離峰 44.17 秒；集中車潮 71.33 秒。保存影格按順序播放，約 30 倍時間壓縮。",
            60,
            615,
            1160,
            23,
        ),
        "四支MP4直接取本輪無燈號實驗的正常網頁回放，每種情境一支，所有保存影格依序進入影片。上台可播放集中車潮看成組放行，再播故障看救援。每情境車流種子74，影片與統計是同一場；長度約44至71秒。",
        "圖 5-1｜來自正常網頁的真實錄影影格；1440×1080、H.264、30 fps。",
    )

    slide(
        "已完成可操作、可回查、可逐格比較的研究原型",
        "05 操作展示與完成成果",
        txt("171", 60, 185, 420, 83, TEAL, 600)
        + txt("項單元測試通過", 60, 301, 470, 30, NAVY, 600)
        + txt("12 場／36 格", 650, 185, 570, 65, NAVY, 600)
        + txt("同一來源版本的完整實驗資料", 650, 301, 570, 29, NAVY, 600)
        + rule(60, 381, 1160)
        + bullet(
            [
                "碰撞、車身重疊、傳送、加速超限與未授權進入：本輪皆為 0",
                "正常入口完成設定、啟動、回放、資料重讀與容器串接",
                "交付同架構報告、可編輯簡報、36 格資料及四支 MP4",
            ],
            60,
            424,
            1160,
            24,
            76,
        ),
        "已完成171項單元測試，十二場矩陣的碰撞、車身重疊、傳送、加速超限和未授權進入事件皆為零。正常網頁操作、資料重讀和本機容器串接均有驗證紀錄。這些成果構成可重現的研究原型，結論對應這一輪場景和參數。",
        "驗證依據：audit.json、unit-tests.json 與 browser/*verification.json。",
    )

    refs = [
        (
            "01",
            "Dresner & Stone, 2008",
            "A Multiagent Approach to Autonomous Intersection Management",
            "JAIR 31: 591–656 · 車輛與路口代理、預約式協調",
        ),
        (
            "02",
            "Alvarez Lopez et al., 2018",
            "Microscopic Traffic Simulation using SUMO",
            "IEEE ITSC · DOI: 10.1109/ITSC.2018.8569938",
        ),
        (
            "03",
            "Eclipse SUMO Documentation",
            "TraCI — Traffic Control Interface",
            "讀取車輛狀態、設定速度、路線與模擬步進",
        ),
        (
            "04",
            "ETSI · Multi-access Edge Computing",
            "Edge service platforms and distributed applications",
            "路側即時處理與城市層服務分工的技術背景",
        ),
    ]
    out = ""
    for i, (n, author, title, use) in enumerate(refs):
        y = 180 + i * 111
        out += (
            txt(n, 60, y, 70, 26, TEAL, 600)
            + txt(author, 155, y, 1065, 24, NAVY, 600)
            + txt(title, 155, y + 36, 1065, 21)
            + txt(use, 155, y + 69, 1065, 19, GRAY)
        )
    slide(
        "研究基礎與資料來源",
        "06 參考資料",
        out,
        "只列與系統直接相關的兩篇研究和兩項官方技術文件。第一篇是預約式路口管理基礎，第二篇是SUMO引用論文，TraCI和ETSI說明模擬介面及邊緣服務概念。書面報告列出可直接閱讀的網頁和全文連結，所有項目已開啟查核。",
        "本專題數據：hybrid-matrix-v13，來源雜湊 ad4e7b6d87bd…；網頁來源查核日 2026-12-10。",
    )


CSS = """
*{box-sizing:border-box}html,body{margin:0;padding:0;background:#ddd;color:#20323D;font-family:'Microsoft JhengHei','Noto Sans TC',sans-serif} .slide{position:relative;width:1280px;height:720px;margin:0 0 24px;background:#F7F5EF;overflow:hidden;break-after:page}.t{position:absolute;line-height:1.4;white-space:normal;word-break:normal;overflow-wrap:break-word}.shape,img{position:absolute}img{display:block} @media print{body{background:white}.slide{margin:0;page-break-after:always}}@page{size:1280px 720px;margin:0}
"""


def write_deck():
    document = (
        '<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><title>24路口雲邊協同無燈號交通系統</title><style>'
        + CSS
        + "</style><body>"
        + "\n".join(s["html"] for s in SLIDES)
        + "</body></html>"
    )
    (OUT / "簡報.html").write_text(document, "utf-8")
    (OUT / "上台講稿.md").write_text(
        "# 上台講稿\n\n"
        + "\n\n".join(f"## {i + 1:02d} {s['title']}\n\n{s['notes']}" for i, s in enumerate(SLIDES)),
        "utf-8",
    )
    (OUT / "章節對照.json").write_text(
        json.dumps(
            [
                {"slide": i + 1, "title": s["title"], "chapter": s["chapter"], "notes": s["notes"]}
                for i, s in enumerate(SLIDES)
            ],
            ensure_ascii=False,
            indent=2,
        ),
        "utf-8",
    )
    with zipfile.ZipFile(OUT / "Canva匯入來源.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.write(OUT / "簡報.html", "index.html")
        for f in ASSETS.iterdir():
            z.write(f, "assets/" + f.name)


if __name__ == "__main__":
    prepare_assets()
    build_slides()
    write_deck()
    print(
        json.dumps(
            {"slides": len(SLIDES), "output": str(OUT), "source_hash": HASH}, ensure_ascii=False
        )
    )
