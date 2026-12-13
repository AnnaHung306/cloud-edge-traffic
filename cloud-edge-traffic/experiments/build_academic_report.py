"""The written counterpart of the Canva deck, using the same observations."""

from __future__ import annotations

import html
import json
import re

from experiments.build_academic_deliverables import (
    CELL,
    HASH,
    MO,
    MODES,
    OUT,
    PAPER,
    RUN,
    SC,
    SCENARIOS,
    architecture,
    bars,
    citymap,
    heatmap,
    legend,
)

PAGES = []


def page(text):
    PAGES.append(text.strip())


def prose():
    page("""
# 24 路口雲邊協同無燈號交通系統

## 本機實作與效能評估

2026 年 12 月 10 日

![集中車潮的 J11 大路口實際回放](assets/surge.png)

圖 0-1　集中車潮在 J11 大路口的實際畫面。網頁以 SUMO 原生軌跡呈現車輛位置，J11 每方向三車道。

### 摘要

本專題完成一套 24 路口的雲邊協同交通研究原型。系統以 SUMO 建立大、中、小多車道路口，以路側控制器安排逐車預約、行駛速度及成組放行，並由區域服務與城市層共同處理壅塞、路線分配、故障通報及救援。車輛在距離路口 250 公尺內開始滾動預約，停止後依加速度限制重新起步，大小道路之間依車道空間與間距逐車匯流。

實驗以普通號誌、智慧號誌及無燈號自適應三種方法，交叉比較一般通勤、離峰、集中車潮及隨機故障，共完成 12 場實驗與 36 格路口尺度數據。無燈號在通勤的全需求平均觀測耗時為 251.934 秒，集中車潮 1,440 輛在 1,924.5 秒全數抵達；隨機故障耗時為 492.050 秒，較智慧號誌增加 98.221 秒。所有結果以同版本原始資料、網頁回放及逐車紀錄對照。

關鍵詞：雲端運算、邊緣運算、SUMO、無燈號路口、交通預約、事故救援
""")
    page("""
## 目錄

1. 研究目標與完成範圍
   - 1.1 研究動機與問題
   - 1.2 已完成的研究範圍
   - 1.3 研究基礎與本專題做法
2. 系統架構與部署分工
   - 2.1 車端、路側、區域與城市層
   - 2.2 訊息交換與實際控制流程
   - 2.3 本機服務與容器運算
3. 交通控制與事故處理
   - 3.1 城市道路與車道規則
   - 3.2 遠處預約與沿途調速
   - 3.3 自適應成組通行
   - 3.4 起步、換道與大小道路匯流
   - 3.5 隨機故障、救援與城市分流
   - 3.6 實驗資料與事件追蹤
4. 實驗設計與效能結果
   - 4.1 對照條件與量測定義
   - 4.2 全城市耗時與停車結果
   - 4.3 集中車潮與城外等待
   - 4.4 大、中、小路口 36 格比較
   - 4.5 隨機故障結果分析
   - 4.6 分流後的抵達時間差
   - 4.7 預約距離與服務效能
5. 操作展示與完成成果
   - 5.1 正常網頁操作與回放
   - 5.2 四種情境的實際錄影
   - 5.3 測試、資料與交付成果
6. 參考資料

### 閱讀方式

本報告與上台簡報採相同的六章順序。圖 2-1 至圖 5-1 依系統架構、技術與結果逐步展開；同一張圖在兩份文件使用相同數值。圖表讀取凍結的 hybrid-matrix-v13 資料，畫面取自同版本正常網頁回放。文件中的「城市雲端角色」指城市層服務的運算責任；本輪服務在本機及本機 Docker 執行。
""")
    page("""
## 1 研究目標與完成範圍

### 1.1 研究動機與問題

自駕交通除了辨識道路，也需要協調不同車輛何時通過交叉路口。單台車知道目的地，路口則掌握多個方向的需求；若兩者提早交換資訊，車輛便能在接近途中調整速度，依安排進入路口。當道路壅塞或發生故障時，控制範圍又會從一個路口延伸到相鄰道路與整座城市，因此本專題將問題分成車端、路側、區域及城市四個層次。

本專題的核心問題是：路側如何給每台車明確的時間與速度指令、城市層如何處理跨路口資訊，以及這種分工在不同車流下呈現何種效果。交通表現使用耗時、停車、完成數與城外等待觀察；運算表現使用 API 延遲、控制器 CPU 時間及容器工作紀錄觀察。兩類資料由相同 run_id 串接，形成交通與運算共同量測的實作。

### 1.2 已完成的研究範圍

城市地圖包含 24 個十字路口、四個區域及八個城市出入口。大、中、小路口分別具有單向三、二、一車道，路段間設置縮道與展開連接。一般車依設定加速度起步，換道以連續過程執行；路口在通行前檢查合法行向、衝突占用、前後間距及出口接收空間。無燈號方法以遠處預約和成組放行配合不同流量。

系統已串接 SUMO、TraCI、HTTP 區域控制、城市協調、故障救援、歷史資料、正常網頁及本機 Docker。正式比較包含三種控制、四種情境及三種路口尺度。每種情境使用一組配對車流種子 74，圖表呈現本輪車輛與路口事件的統計值。實作、資料及錄影構成同一個可回查的研究原型。

### 1.3 研究基礎與本專題做法

Dresner 與 Stone 的研究把車輛與路口視為代理，利用預約協調路口資源 [1]；本專題沿用提前交換需求與逐車授權的概念，結合多車道、安全限制及壅塞時的成組控制。SUMO 提供逐車道路模擬 [2]，TraCI 提供讀取狀態與調整速度、路線的介面 [3]。路側與城市層的分工參考邊緣運算將服務放在不同位置的概念 [4]，並以實際服務請求和容器紀錄呈現分工。
""")
    page("""
## 2 系統架構與部署分工

### 2.1 車端、路側、區域與城市層

![系統架構與運算分工](assets/fig-2-1.png)

圖 2-1　車端、路側與城市層的資料流。24 個路口邏輯控制器由四個區域服務承載，每區管理六口。

車端代理透過 TraCI 取得 SUMO 的位置、速度、車道與路線，整理成路側需要的狀態。每個路口控制器保存該口的占用、車流組別和授權，決定車輛接近、停等或進入；區域服務將六個路口的請求合成一批處理，維持各路口獨立狀態。城市層彙整壅塞與事件、計算候選路線及保存歷史紀錄，處理範圍較大的資訊。

運算更新使用兩種時間尺度。路側控制以 0.5 模擬秒執行一輪，每輪向四個區域送出 HTTP 批次；城市層約每 10 模擬秒更新壅塞與路線。這個安排把逐車進入判斷留在短週期，路線分配及資料整理則在城市層執行。圖中的邏輯分層和實際服務承載方式分別標示，資料可以追查至所屬路口與區域。

### 2.2 訊息交換與實際控制流程

一次控制循環包含狀態回報、路側決策、TraCI 執行與結果回報。狀態含車號、路口、行向、位置、速度及抵達估計；決策含動作、速度上限、目標時段及原因。GUIDE 表示沿途調速，HOLD 表示保持安全停等，ENTER 表示取得進入授權。執行後再回報位置與車尾清空事件，路側據此更新占用。

整個循環保存 run_id、車輛編號、路口編號與模擬時間。研究者能從統計圖找到某一場、某台車和當時決策，也能從畫面回查預約與真實速度。預約目標時間和實際進入事件分開保存，使計畫安排與實際行動有各自的量測欄位。
""")
    page("""
### 2.3 本機服務與容器運算

一般研究流程使用本機正常網頁啟動 SUMO，透過四個區域服務承載路側控制器，再連接城市層的壅塞整理與路線協調。網頁提供地圖、起終點設定、情境選擇、實驗進度、回放及統計，已保存的實驗可重新讀取。研究資料和畫面共用同一組執行編號，正常操作入口為本機 8080 服務。

系統另以 Docker 建立 Control API 與 Worker，實際承接運算工作。Control API 接收工作、保存狀態並提供查詢；Worker 從工作佇列取得需求，計算初始全域路線分配，再將結果送回。Control 與 Worker 各設定 1 vCPU 配額，記憶體分別為 512 MiB 與 256 MiB。計算工作和交通模擬依責任分開，CPU 時間、工作耗時與結果雜湊都有紀錄。

本輪容器整合驗證使用 48 輛車。Worker 輸出的 48 筆路線，逐車核對後與 SUMO 原生輸入一致；當場有 4,014 次控制請求實際送進容器 API。Worker 的計算時間為約 0.001713 秒，工作整體經過約 0.030632 秒，工作期間紀錄的峰值常駐記憶體為 26.461 MiB。這組數值描述該次初始路線分配，持續城市更新與模擬迴圈另外記錄。

![本機容器串接後的正常網頁實際畫面](assets/container-city.png)

圖 2-3　本機容器工作與 SUMO 串接後的正常網頁回放。48 輛原生路線已與 Worker 結果逐車核對。

容器驗證完成後，正常網頁重新載入既有紀錄，讀回城市層歷史和車輛預約。這項流程同時檢查服務輸出、SUMO 實際接收資料與網頁重讀結果，呈現本專題雲端運算角色的具體工作：工作派送、獨立計算、結果保存與服務查詢。
""")
    page("""
## 3 交通控制與事故處理

### 3.1 城市道路與車道規則

![24路口與車道尺度配置](assets/fig-3-1.png)

圖 3-1　24 路口四列六行配置。標示的車道數為每方向車道數，RA 至 RD 為四個管理區域。

城市包含 4 個大路口、12 個中路口及 8 個小路口；大路口為單向三車道，中路口為單向雙車道，小路口為單向單車道。八個城市出入口連接城外，路網共 192 條有向道路，路口間距採 400 公尺，並設置 56 處方向性縮道與展開連接。車輛可由地圖選定起點與終點，路徑依實際道路連通關係進入或離開城市。

八個出入口分別為北側 N1、N2，南側 S1、S2，西側 W1、W2 與東側 E1、E2。它們連接 J02、J05、J20、J23、J07、J13、J12 及 J18，車輛依選定路線跨越城市邊界。RA、RB 分別管理北側左右兩區，RC、RD 管理南側左右兩區；每區六個路口的狀態與決策由同一個區域服務承載，跨區需求由城市層共同查看。

路口轉向依車道連接設定執行。大路口具有左轉、直行及右轉的車道配置；中路口採雙車道允許的轉向組合，小路口使用單一道路空間處理合法行向。控制器先檢查車輛所在車道是否對應目標出口，再處理授權。J11、J08 是三車道大路口，J07、J16 是雙車道中路口，J03 是單車道小路口，實驗畫面依原生拓樸標示。

集中車潮的新增需求安排於幹道，並在初始路線和動態改道時維持幹道範圍。一般通勤與集中情境保留相同的 96 筆社區旅程，讓小路口承擔既定的社區需求。需求設定、道路幾何與路線檔均隨實驗保存，流量規劃可以由輸入檔重新核對。
""")
    page("""
### 3.2 遠處預約與沿途調速

車輛進入距離路口 250 公尺的範圍後，開始提出滾動預約。路側利用行向、到達估計、已有占用和出口狀態計算候選時段，再把目標時間和速度上限傳回。車端沿途更新自身位置，路側也依新狀態調整引導。接近入口時再通過進入檢查，取得正式授權後前進；車尾清空之後釋出相應占用。

這個做法讓預約和車輛的接近過程同時進行。實際車輛 v000016 在模擬 12 秒時，距離路口 249.4 公尺、速度為 38.88 km/hr，已取得首次預約；15 秒時距離 216.133 公尺，動作為 GUIDE，速度上限為 39.9024 km/hr。該次紀錄的目標進入時間為 35 秒，規劃時段結束為 42 秒。畫面中的時間是該次預約安排，軌跡另保存實際進入時刻。

![正常網頁保存的預約時段](assets/appointment.png)

![正常網頁保存的調速指令](assets/command.png)

圖 3-3　同一車輛的預約與 GUIDE 指令。首次預約、當前位置、目標時段與速度上限分別保存。

路側在距離入口 45 公尺內進行較近端的進入限制，成組模式再以入口附近 10 公尺的條件處理授權。遠處指令負責平順接近，近端檢查負責實際車道、間距與占用。車輛被安排停下後，下一次前進仍依原生加速度和煞車限制，時間安排與車輛物理行為一起作用。

本輪一般通勤記錄 2,321 筆「車輛—路口」首次預約樣本，全部在移動中且距離至少 100 公尺時取得；首次距離中位數為 183.665 公尺。這些樣本按同一台車經過不同路口逐次累計，和城市內的獨立車輛數使用不同統計欄位。
""")
    page("""
### 3.3 自適應成組通行

無燈號控制包含遠處預約與成組通行兩種運作模式。低流量時，路側為個別車輛安排時間，允許不衝突行向使用合適的空檔；排隊達 6 輛，或最久等待達 12 秒時，控制器切入成組模式，選擇相容方向連續服務。兩種模式都使用逐車授權，無燈號實驗的 SUMO 交通號誌物件數為 0。

成組選向的核心分數為「方向需求＋0.1×最久等待－出口壅塞懲罰」，與智慧號誌共用選向函式。系統依車尾清空時間的移動估計調整最低服務時間，範圍為 5 至 20 秒。換組前確認已授權車輛的實際車尾離開，再處理下一組；安靜條件持續 20 秒後回到遠處預約。這種方式把個別車輛效率與大量車流的連續服務結合在同一控制器。

![J07中路口實際成組通行](assets/junction-medium.png)

圖 3-4　集中需求下 J07 中路口的實際成組回放，路口每方向兩車道。

成組放行仍先檢查出口是否保有接收空間。當下游被占用時，控制器維持安全等待；輪到其他相容方向後再依授權放行。已核准的通行和車尾事件持續保存，讓切換發生的時間與原因都能從事件紀錄查詢。智慧號誌與無燈號共用需求評分，並各自依號誌或逐車授權的流程執行。
""")
    page("""
### 3.4 起步、換道與大小道路匯流

一般車加速度設定為 1.8 m/s²，維修車為 1.2 m/s²；停止後按此限制逐步增加速度。換道時間設定為 3 秒，車輛在開始換道前檢查目標車道前後空間，並維持 3 公尺加上 1.5 秒反應距離的跟車需求。這些設定在三種控制中共用，使比較保有相同的車輛能力。

車輛在上游依轉向需求對齊車道，一次跨一道或兩道的操作採不同距離門檻。入口後前 30 公尺保留直行緩衝，靠近車道末端的最後 50 公尺限制新增換道；程式也保留煞車與指令的距離餘裕。這些規則配合實際車道長度，將轉彎準備放在上游完成。

![J11大路口的實際多車道畫面](assets/junction-large.png)

圖 3-2　J11 大路口原生軌跡的網頁回放。車道連接與移動限制在 SUMO 中實際執行。

大小道路間的匯流以目標車道、速度與間距共同判斷。多車道縮成較少車道時，車輛依剩餘空間逐車併入；道路展開後，再依合法行向選擇後續車道。程式以每 0.5 秒的車身矩形檢查覆蓋全路網，將路口內、匯流段及一般路段納入碰撞與重疊量測。正式十二場的車身重疊、碰撞、加速超限和未授權進入紀錄皆為零。

無燈號控制使用目標時間引導車輛，執行仍交由原生移動與安全條件完成。這項安排讓遠處預約、停車起步、換道及匯流各有自己的判斷與紀錄，系統能由每一段實際軌跡檢查控制結果。
""")
    page("""
### 3.5 隨機故障、救援與城市分流

隨機故障以當下符合條件的車輛逐車抽樣。故障情境採每合格車秒 0.0001 的測試機率，事件種子為 91573，每場最多三件；一般操作可使用新產生的事件種子，正式比較保存明確種子以便重現。抽樣對象隨車速、位置與路線變化，各場實際事故的路段和時間都另外列入紀錄。

事故發生後，路側先保護故障位置並安排近端安全併道；區域服務通知受影響路口，城市層調整路段成本並為較遠的車輛改道。維修車從基地沿原生道路前往事故點，到場方式包含直接停靠與停車後步行接近。清障完成後更新道路狀態與後續路線。故障車、維修車和工作人員均有各自的位置與事件時間。

![J16的隨機故障與救援回放](assets/fault.jpg)

圖 3-5　無燈號隨機故障場的 J16 實際畫面；故障標記、救援狀態和車輛軌跡來自同場資料。

本輪無燈號場完成三件故障清除、14 輛近端併道，以及 50 次事故相關實際改道，涉及 49 輛不同車輛。區域通知記錄 72 組「事故—接收路口」配對。城市層負責遠處路線與壅塞摘要，路側持續處理當下逐車通行與併道，形成局部、區域和全域的連續應對。
""")
    page("""
### 3.6 實驗資料與事件追蹤

輸入資料包含車流需求、起終點、亂數種子、控制方式、故障設定與路網。過程資料包含狀態回報、預約、授權、進入、離開、併道、改道及救援事件；結果則整理全需求耗時、停車、城外等待、完成數與服務指標。每層資料使用相同 run_id，並搭配車號、路口及模擬時間建立對照。

研究矩陣保存比較摘要、36 格路口 CSV、12 場全城市 CSV、逐車抵達紀錄與查核結果。每場原始需求檔和路網有雜湊，配對方法在相同道路與車流上執行；圖表由摘要欄位生成。資料既可由統計往回追查單筆事件，也可從一台車的預約和軌跡往前對照最終耗時。

## 4 實驗設計與效能結果

### 4.1 對照條件與量測定義

實驗交叉組合普通號誌、智慧號誌及無燈號自適應，配合一般通勤 480 輛、離峰 48 輛、集中車潮 1,440 輛及隨機故障 720 輛。每情境使用一組配對車流種子 74；集中需求期間為 600 模擬秒，其餘情境為 900 模擬秒，每場觀察上限 3,600 模擬秒，合計十二場。道路、車輛能力、起步與換道限制在三種方法中共用；額外入城配額關閉，保留原生道路可插入條件。

- 全需求平均觀測耗時：預定出發至抵達；截止仍未完成的需求累積至 3,600 秒，分母保留全部需求。
- 全旅程平均停車：已抵達車輛在整段旅程中的停車累積，再對已抵達車輛平均。
- 城外等待：城市入口車輛等待插入道路的時間總和，單位為車秒；它同時計入全需求耗時。
- 路口平均停車：每次接近某一尺度路口的停車時間，按路口事件平均；P95 為同組事件的第 95 百分位。
- 未完成：分別記錄在途車輛與尚未插入車輛；路口尺度另記尚未完成的接近事件。

因此，全旅程、路口事件與城外車秒分別使用自己的分母。跨尺度旅程會經過多個路口，同一台車的不同通過事件分次累計。智慧號誌在集中車潮截止時有 47 輛在途，該場耗時採截止觀測值，並在所有圖表列出完成數。
""")

    summary = []
    for s in SCENARIOS:
        vals = "；".join(
            f"{MO[m]} {RUN[s, m]['restricted_mean_elapsed_seconds']:.3f} 秒" for m in MODES
        )
        stops = "／".join(f"{RUN[s, m]['completed_mean_stop_seconds']:.3f}" for m in MODES)
        summary.append(f"- {SC[s]}：{vals}。已抵達車全旅程平均停車依序為 {stops} 秒。")
    page(
        """
### 4.2 全城市耗時與停車結果

![四種情境的全需求平均觀測耗時](assets/fig-4-1.png)

圖 4-1　全需求平均觀測耗時，單位為秒。集中智慧號誌 47 輛在途車的觀測累積至 3,600 秒。

"""
        + "\n\n".join(summary)
        + """

一般通勤的無燈號耗時較智慧號誌少 24.197 秒，約減少 8.76%；全旅程平均停車由 24.585 秒降至 5.318 秒。離峰兩種方法的耗時相差 0.636 秒。集中車潮的無燈號平均觀測耗時較智慧號誌少 12.934 秒，並完成全部需求。隨機故障的無燈號耗時較智慧號誌多 98.221 秒，兩場均完成 720 輛。結果依四種情境分別呈現，與抵達數及城外等待一起判讀。
"""
    )
    page("""
### 4.3 集中車潮與城外等待

集中車潮共 1,440 輛。無燈號在 1,924.5 秒全數抵達，普通號誌在 2,426.5 秒全數抵達；智慧號誌在 3,600 秒截止時抵達 1,393 輛，另有 47 輛在途。三種方法在截止時的尚未插入需求皆為零。無燈號全城清空比普通號誌提早 502 秒，同時保留全部需求的發車前等待。

![集中車潮的城外累積等待](assets/fig-4-3.png)

圖 4-3　集中車潮的城外累積等待，單位為車秒；三種方法依普通、智慧、無燈號順序排列。

城外等待分別為 268,264.5、6,230 與 85,130 車秒。無燈號的城外等待高於智慧號誌，其全城清空又較早完成；這兩項結果分別反映入口承接與全路網消散。全需求耗時把每一輛的預定出發時刻納入，因此尚在入口等待的車輛仍計入分母和時間。

![無燈號集中車潮最終結算](assets/surge-end.jpg)

圖 4-2　同一場無燈號實驗的最終結算：1,440 輛抵達，清空時刻 1,924.5 秒。圖表與畫面採相同 run_id。
""")
    # All 36 cells receive full numerical transcription below their charts.
    for n, scenarios in enumerate([["commute", "offpeak"], ["surge", "random"]]):
        body = (
            "### 4.4 大、中、小路口 36 格比較\n\n"
            if n == 0
            else "### 4.4.1 集中車潮與隨機故障路口結果\n\n"
        )
        body += (
            f"![{('通勤及離峰' if n == 0 else '集中及故障')}平均停車](assets/fig-4-{4 + n}.png)\n\n"
        )
        body += f"圖 4-{4 + n}　單次接近事件的平均停車秒數。欄位依大、中、小路口，列依普通號誌、智慧號誌、無燈號自適應。\n\n"
        body += "下列每列為一格：列出平均停車／P95（秒）、免停車比例及完成／未完成接近事件數。\n\n"
        for s in scenarios:
            body += f"#### {SC[s]}\n\n"
            for m in MODES:
                for p in [3, 2, 1]:
                    c = CELL[s, m, p]
                    name = {3: "大", 2: "中", 1: "小"}[p]
                    body += f"- {MO[m].replace('自適應', '')}—{name}：{c['mean_approach_stop_seconds']:.2f}／{c['p95_approach_stop_seconds']:.2f} 秒；免停 {c['stop_free_percent']:.1f}%；完成 {c['completed_passes']}／未完 {c['unfinished_approaches']}。\n\n"
        body += "完整欄位、來源執行編號及車流種子保存在 [36格完整數據.csv](36格完整數據.csv)。路口事件數按實際通過次數統計，旅程尺度群組則依初始路線建立，兩種欄位分別保存。"
        page(body)

    page("""
### 4.5 隨機故障結果分析

故障情境中，三種方法都完成 720 輛。無燈號全需求平均耗時 492.050 秒，智慧號誌為 393.829 秒，差 98.221 秒。依同一批旅程欄位拆解，差距包含停車增加 47.555 秒、其餘行駛增加 50.701 秒，以及發車前等待減少 0.035 秒。兩場平均路程分別為 2,428.504 與 2,425.342 公尺，相差 3.162 公尺。

![故障耗時差的欄位拆解](assets/fig-4-6.png)

圖 4-6　無燈號相對智慧號誌的耗時差，依停車、其餘行駛與發車等待相加；單位為秒／車。

兩場使用相同抽樣機率和事件種子，事故依各場當下的合格車輛產生。無燈號三件發生於 J16_M15x16、J13_M13x14 與 J07_M07x08，發生時刻為 179、253.5 與 283.5 秒，清除時刻為 382、364.5 與 361.5 秒。智慧號誌三件發生於 M09x10_J10、E2_J18 與 W1_J07，發生時刻為 178.5、254.5 與 284.5 秒，清除時刻為 399、302 與 348.5 秒。

兩種控制共用事故通報、救援、近端併道和城市改道。無燈號完成 14 輛近端併道與 50 次事故改道，智慧號誌完成 6 輛併道與 46 次改道。最後清障時刻分別為 382 與 399 秒，全城清空時刻則為 1,724 與 1,366.5 秒。需求持續至 900 秒，清障後的資料仍包含後續車流進入與排隊消散。

上述拆解把已量測的差距分布在停車與其餘行駛兩部分，並列出實際事故位置與時間。本報告以這輪完整系統結果呈現故障表現，交通控制程式保持正式矩陣的原版本。
""")
    arrival = []
    for s in SCENARIOS:
        vals = []
        for m in MODES:
            r = RUN[s, m]
            vals.append(
                f"{MO[m]} P95 {r['arrival_spread_p95_seconds']:.1f} 秒，60 秒內 {r['within_60_cohorts']}/{r['comparable_cohorts']} 組（{r['within_60_rate'] * 100:.2f}%），未完整 {r['incomplete_multi_vehicle_cohorts']} 組"
            )
        arrival.append(f"- {SC[s]}：" + "；".join(vals) + "。")
    page(
        """
### 4.6 分流後的抵達時間差

城市層在候選路線之間分配需求，實驗再以同起終點、同 30 秒出發桶形成批次。兩輛以上且全數抵達的批次列為完整可比批次，抵達差為組內最晚抵達減最早抵達。未完整的多車批次另記數量；每台車原始預估抵達時間的誤差也另存欄位，和批次抵達差分別計算。

![完整批次抵達時間差P95](assets/fig-4-7.png)

圖 4-7　完整多車批次的抵達差 P95，單位為秒。智慧號誌集中場有 88 組完整與 12 組未完整批次，其餘兩種方法各 100 組完整。

"""
        + "\n\n".join(arrival)
        + """

通勤的無燈號批次抵達差 P95 為 116 秒，60 秒內比例為 81.32%；離峰四組批次全數落在 60 秒內。集中與故障的分布較寬，圖表與文字同時列出尾端差距和批次完整性。這些資料把城市分流後的抵達協調轉成可查核的實際數字。
"""
    )
    advance = []
    for s in SCENARIOS:
        a = RUN[s, "reservation"]["advance"]
        advance.append(
            f"- {SC[s]}：首次預約 {a['first_bookings']:,} 筆；移動中且距離至少 100 公尺 {a['moving_100m_plus']:,} 筆；距離中位數 {a['median_first_distance_m']:.3f} 公尺，P95 {a['p95_first_distance_m']:.3f} 公尺。"
        )
    service = []
    for s in SCENARIOS:
        service.append(
            f"- {SC[s]}：API P95 依普通／智慧／無燈號為 "
            + "／".join(f"{RUN[s, m]['api_p95_ms']:.3f}" for m in MODES)
            + " 毫秒。"
        )
    page(
        """
### 4.7 預約距離與服務效能

首次預約按「車輛—路口」配對取樣，同一台車經過不同路口各記一次。四種情境的無燈號首次預約距離中位數均約 183 至 184 公尺，P95 約 249 公尺，對應 250 公尺的遠處預約範圍。各場樣本如下。

"""
        + "\n\n".join(advance)
        + """

路側 HTTP 延遲由每場實際請求統計，P95 表示該場請求延遲的第 95 百分位。三種控制都透過區域服務處理，無燈號另包含逐車預約與授權判斷。此處時間為本機服務量測的牆鐘時間，交通耗時則為 SUMO 模擬時間，兩者在結果檔中使用各自的單位。

"""
        + "\n\n".join(service)
        + """

無燈號控制器的累積 CPU 時間在離峰、通勤、隨機故障與集中車潮分別為 0.547、5.406、11.688 與 22.688 秒。這些資料顯示流量提高時的控制計算量，並與第 2.3 節的獨立容器工作紀錄共同呈現運算角色。十二場矩陣和 48 輛容器驗證分別保存來源及目的，圖表使用對應場次的數據。

服務效能、車輛耗時與入口等待各有不同意義。API 延遲呈現一次控制請求的處理表現；CPU 時間呈現計算用量；全需求耗時呈現車流結果。本專題以同一執行編號保存這些量測，使交通與運算可以一起查看。
"""
    )
    page("""
## 5 操作展示與完成成果

### 5.1 正常網頁操作與回放

操作由原本的正常網頁進入。使用者在城市地圖選定起終點，設定控制方式、情境與需求後啟動；系統執行 SUMO，再顯示車輛、路口模式、預約、事故及統計。既有實驗可由執行編號載入，時間軸支援回放與跳轉，城市視角和個別路口視角使用同一批原生軌跡。

![正常網頁的24路口回放](assets/city.png)

圖 5-1　正常網頁呈現本輪一般通勤實驗的 24 路口原生位置資料；畫面包含城市出入口與區域標示。

本輪保存的驗證完成正常入口設定、啟動、預約查看、統計查看、實驗重讀及本機容器串接。容器場重新載入後，網頁讀回車輛 v000012 的 GUIDE 指令：15 秒時距路口 239.75 公尺，速度上限 39.2544 km/hr；首次預約距離為 249.783 公尺。城市層歷史也由保存資料重新取得。

### 5.2 四種情境的實際錄影

四支影片均從同一輪無燈號實驗的正常網頁回放取得，每種情境一支。保存影格依時間順序全部納入，約 30 倍時間壓縮，輸出格式為 1440×1080、H.264、30 fps、無音軌。一般通勤長 46.83 秒、離峰 44.17 秒、集中車潮 71.33 秒、隨機故障 64.67 秒；每情境使用本輪車流種子 74，影片與表格使用相同場次。

錄影保留全城與指定路口鏡頭；故障期間近看 J16。影片可用來展示連續車流、排隊、成組切換、事故及維修車到場，簡報中的靜態畫面也取自同一組紀錄。
""")
    page("""
### 5.3 測試、資料與交付成果

研究原型已完成 171 項單元測試。正式十二場的碰撞車輛事件、車身重疊、傳送、加速超限及未授權進入皆為零，查核結果與每場來源雜湊一併保存。正常網頁的資料重讀、36 格數據頁、車輛指令與本機容器工作均有實際操作紀錄。測試、靜態查核、原生軌跡及正常網頁驗證各自保存證據。

交付資料包括本書面報告、同架構可編輯 Canva 簡報、上台講稿、36 格完整數據、12 場全城市數據、實際截圖與四支情境 MP4。報告與簡報使用同一份來源資料，章節對照檔記錄每頁簡報對應的主題與講稿；圖片來源檔列出原始位置與雜湊，圖表可由製作程式重新輸出。

- 程式結構：車端模擬、路側控制、區域服務、城市協調、工作佇列、監控與網頁各依責任分開。
- 實驗資料：每場保存需求、設定、事件、軌跡、比較摘要與版本，支援由統計回查單車。
- 展示材料：架構與控制流程採可編輯圖文；量測以圖表呈現，實驗以真實回放截圖呈現。
- 完成成果：24 路口、三種尺度、三種控制、四種情境、隨機故障救援及局部到城市層協調已串成完整流程。

## 6 參考資料

### 6.1 直接相關研究與技術文件

[1] Dresner, K., & Stone, P. (2008). A Multiagent Approach to Autonomous Intersection Management. Journal of Artificial Intelligence Research, 31, 591–656. 預約與代理式路口管理的研究基礎。

論文網頁：https://www.cs.utexas.edu/~pstone/Papers/bib2html/b2hd-JAIR08-dresner.html

全文 PDF：https://www.cs.utexas.edu/~pstone/Papers/bib2html-links/JAIR08-dresner.pdf

[2] Alvarez Lopez, P., Behrisch, M., Bieker-Walz, L., et al. (2018). Microscopic Traffic Simulation using SUMO. IEEE International Conference on Intelligent Transportation Systems, 2575–2582. DOI: 10.1109/ITSC.2018.8569938。逐車交通模擬與本專題使用的 SUMO 工具基礎。

論文網頁：https://elib.dlr.de/127994/

全文 PDF：https://elib.dlr.de/127994/1/08569938.pdf

[3] Eclipse SUMO. TraCI — Traffic Control Interface. 模擬狀態讀取與即時車輛控制介面。

官方文件：https://sumo.dlr.de/docs/TraCI/index.html

[4] ETSI. Multi-access Edge Computing (MEC). 分散服務與路側邊緣運算的技術背景。

官方頁面：https://www.etsi.org/technologies/ict-infrastructure-operations/
""")
    # Keep provenance and file access separate from the citations so links remain usable.
    page(f"""
### 6.2 本專題數據與畫面來源

本報告使用 hybrid-matrix-v13，來源雜湊為 `{HASH}`。正式資料包含十二場、三十六格，車流種子為 74；故障情境的事件種子為 91573。資料來源及查核方式如下。

- `results/hybrid-matrix/comparison.json`：十二場與三十六格的計算結果及指標定義。
- `results/hybrid-matrix/audit.json`：配對輸入雜湊與安全查核結果。
- `results/hybrid-matrix/scope-audit.json`：集中需求範圍及社區旅程對照。
- `results/hybrid-matrix/unit-tests.json`：171 項單元測試紀錄。
- `results/hybrid-matrix/browser/verification.json`：正常網頁操作、預約與資料讀回紀錄。
- `results/hybrid-matrix/browser/container-verification.json`：48 輛容器計算、4,014 次請求及原生路線核對。
- `results/hybrid-matrix/browser/`：本報告城市、路口、預約與指令的原始截圖。
- `results/presentation-videos/source/`：四支影片的來源場次、逐格時間與影像雜湊。

### 6.3 交付檔案

- [可編輯 Canva 簡報](https://www.canva.com/d/Opt7E0bGq6xN9ec)：23 頁，含逐頁講稿、獨立文字與圖形。
- [36 格完整數據](36格完整數據.csv)：逐尺度平均停車、P95、免停車比例、接近事件完成數與旅程群組欄位。
- [12 場全城市數據](12場全城市數據.csv)：全需求耗時、停車、入口等待、完成數、事故及服務效能。
- [上台講稿](上台講稿.md)：與簡報逐頁對應的口頭說明。
- [一般通勤 MP4](videos/01-commute.mp4)。
- [離峰 MP4](videos/02-offpeak.mp4)。
- [集中車潮 MP4](videos/03-surge.mp4)。
- [隨機故障 MP4](videos/04-random-failure.mp4)。

章節對照與素材來源另以 JSON 保存。圖表直接讀取凍結資料產生，截圖保留原始畫面；文字以已完成的流程與本輪量測值敘述。外部文獻與官方技術文件於 2026 年 12 月 10 日逐項開啟查核，全文連結與論文資訊分開列出。
""")


def markdown_to_html(md):
    """Small deterministic renderer for this document's intentionally simple Markdown."""
    result, para, in_list = [], [], False

    def inline(s):
        s = html.escape(s)
        s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
        s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', s)
        s = re.sub(r'(?<!["=])(https://[^\s<]+)', r'<a href="\1">\1</a>', s)
        return s

    def flush():
        if para:
            result.append("<p>" + inline(" ".join(para)) + "</p>")
            para.clear()

    for line in md.splitlines():
        if line.startswith(("- ", "   - ")):
            flush()
            if not in_list:
                result.append("<ul>")
                in_list = True
            result.append("<li>" + inline(line.strip()[2:]) + "</li>")
            continue
        if not line.strip():
            flush()
            continue
        if in_list:
            result.append("</ul>")
            in_list = False
        if line.startswith("#"):
            flush()
            n = len(line) - len(line.lstrip("#"))
            result.append(f"<h{n}>" + inline(line[n:].strip()) + f"</h{n}>")
        elif line.startswith("!["):
            flush()
            m = re.match(r"!\[([^\]]*)\]\(([^)]+)\)", line)
            result.append(f'<figure><img src="{m[2]}" alt="{m[1]}"></figure>')
        else:
            para.append(line)
    flush()
    if in_list:
        result.append("</ul>")
    return "\n".join(result)


def figures():
    """Standalone editable HTML graphs are rendered as report figures."""
    figs = {
        "fig-2-1": (architecture(), 1280, 655),
        "fig-3-1": (citymap(), 1280, 655),
        "fig-4-1": (
            legend(y=28) + bars("restricted_mean_elapsed_seconds", y=100, h=410),
            1280,
            535,
        ),
        "fig-4-3": (
            legend(y=28)
            + bars("exterior_pending_vehicle_seconds", ["surge"], y=125, h=200, decimals=1),
            1280,
            350,
        ),
        "fig-4-4": (heatmap("commute", 60, 25) + heatmap("offpeak", 675, 25), 1280, 370),
        "fig-4-5": (heatmap("surge", 60, 25) + heatmap("random", 675, 25), 1280, 370),
        "fig-4-7": (legend(y=28) + bars("arrival_spread_p95_seconds", y=100, h=410), 1280, 535),
    }
    from experiments.build_academic_deliverables import rect, txt

    vals = [
        ("停車", 47.555, "#008C82"),
        ("其餘行駛", 50.700556, "#142B3B"),
        ("發車等待", -0.034722, "#87939A"),
    ]
    f = ""
    for i, (name, v, color) in enumerate(vals):
        y = 45 + i * 75
        f += (
            txt(name, 60, y, 180, 28)
            + rect(260, y + 5, max(abs(v) * 14, 2), 30, color)
            + txt(f"{v:+.3f}", 1020, y, 200, 28, color, 600)
        )
    figs["fig-4-6"] = (f, 1280, 280)
    (OUT / "figures").mkdir(exist_ok=True)
    for name, (body, w, h) in figs.items():
        # Crop top whitespace out of the architecture and map without changing data.
        crop = 155 if name in ("fig-2-1", "fig-3-1") else 0
        doc = f"""<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><style>*{{box-sizing:border-box}}body{{margin:0;background:{PAPER};font-family:'Microsoft JhengHei',sans-serif}}.canvas{{width:{w}px;height:{h - crop}px;overflow:hidden;position:relative}}.inner{{position:absolute;left:0;top:-{crop}px;width:{w}px;height:{h}px}}.t,.shape{{position:absolute}}.t{{line-height:1.4;overflow-wrap:break-word}}</style><div class="canvas"><div class="inner">{body}</div></div></html>"""
        (OUT / "figures" / f"{name}.html").write_text(doc, "utf-8")


def write():
    prose()
    PAGES[1] = """## 目錄

### 1 研究目標與完成範圍　03

1.1 研究動機與問題；1.2 已完成的研究範圍；1.3 研究基礎與本專題做法。

### 2 系統架構與部署分工　04–05

2.1 車端、路側、區域與城市層；2.2 訊息交換與實際控制流程；2.3 本機服務與容器運算。

### 3 交通控制與事故處理　06–11

3.1 城市道路與車道規則；3.2 起步、換道與大小道路匯流；3.3 遠處預約與沿途調速；3.4 自適應成組通行；3.5 隨機故障、救援與城市分流；3.6 實驗資料與事件追蹤。

### 4 實驗設計與效能結果　11–18

4.1 對照條件與量測定義；4.2 全城市耗時與停車結果；4.3 集中車潮與城外等待；4.4 分流後的抵達時間差；4.5 大、中、小路口 36 格比較；4.6 隨機故障結果分析；4.7 預約距離與服務效能。

### 5 操作展示與完成成果　19–20

5.1 正常網頁操作與回放；5.2 四種情境的實際錄影；5.3 測試、資料與交付成果。

### 6 參考資料　20–21

6.1 直接相關研究與技術文件；6.2 本專題數據與畫面來源；6.3 交付檔案。

### 閱讀方式

本報告與上台簡報採相同章節與敘述順序。架構與流程以圖文解釋，量測以圖表呈現，實驗畫面使用同版本正常網頁回放。所有圖表由 hybrid-matrix-v13 生成；城市雲端角色的服務於本機及本機 Docker 執行。
"""
    # The written technical walkthrough follows the slides: geometry and vehicle
    # constraints, then advance guidance, grouping and incidents; arrival spread
    # precedes the intersection-size charts in the results chapter.
    lane = next(p for p in PAGES if p.startswith("### 3.4 起步"))
    PAGES.remove(lane)
    PAGES.insert(next(i for i, p in enumerate(PAGES) if p.startswith("### 3.2 遠處")), lane)
    arrival = next(p for p in PAGES if p.startswith("### 4.6 分流"))
    PAGES.remove(arrival)
    PAGES.insert(next(i for i, p in enumerate(PAGES) if p.startswith("### 4.4 大")), arrival)
    replacements = {
        "3.4 起步": "3.2 起步",
        "3.2 遠處": "3.3 遠處",
        "3.3 自適應": "3.4 自適應",
        "4.4.1 集中": "4.5.1 集中",
        "4.4 大": "4.5 大",
        "4.5 隨機": "4.6 隨機",
        "4.6 分流": "4.4 分流",
    }
    pattern = re.compile("|".join(map(re.escape, replacements)))
    PAGES[:] = [pattern.sub(lambda m: replacements[m[0]], p) for p in PAGES]
    PAGES[1] = (
        PAGES[1]
        .replace(
            "   - 3.3 遠處預約與沿途調速\n   - 3.4 自適應成組通行\n   - 3.2 起步、換道與大小道路匯流",
            "   - 3.2 起步、換道與大小道路匯流\n   - 3.3 遠處預約與沿途調速\n   - 3.4 自適應成組通行",
        )
        .replace(
            "   - 4.5 大、中、小路口 36 格比較\n   - 4.6 隨機故障結果分析\n   - 4.4 分流後的抵達時間差",
            "   - 4.4 分流後的抵達時間差\n   - 4.5 大、中、小路口 36 格比較\n   - 4.6 隨機故障結果分析",
        )
    )
    md = "\n\n".join(PAGES) + "\n"
    (OUT / "書面報告.md").write_text(md, "utf-8")
    contents = []
    for i, p in enumerate(PAGES):
        kind = "cover" if i == 0 else "toc" if i == 1 else ""
        # Inline compact font for dense numerical and bibliographic pages.
        if "4.5 大、中" in p or "4.5.1" in p:
            kind += " numeric"
        if "6 參考資料" in p:
            kind += " compact"
        contents.append(
            f'<section class="rpage {kind}"><header>24 路口雲邊協同無燈號交通系統　｜　本機實作與效能評估</header><article>{markdown_to_html(p)}</article><footer>{i + 1:02d}　／　{len(PAGES):02d}</footer></section>'
        )
    css = """*{box-sizing:border-box}html,body{margin:0;padding:0;background:#d9d9d9;color:#20323D;font-family:'Microsoft JhengHei','Noto Sans TC',sans-serif}.rpage{width:794px;height:1123px;position:relative;background:#F7F5EF;padding:60px 64px 64px;break-after:page;overflow:hidden}.rpage header{font-size:11px;letter-spacing:.3px;color:#62717A;position:absolute;top:26px;left:64px;right:64px;border-bottom:1px solid #BBC3C5;padding-bottom:8px}.rpage article{height:986px;overflow:visible}.rpage footer{position:absolute;bottom:26px;left:64px;right:64px;font-size:11px;color:#62717A;text-align:right;border-top:1px solid #BBC3C5;padding-top:8px}h1{font-size:35px;line-height:1.5;font-weight:700;color:#142B3B;margin:12px 0 18px}h2{font-size:25px;line-height:1.45;color:#142B3B;margin:5px 0 18px}h3{font-size:20px;line-height:1.5;color:#008C82;margin:21px 0 12px}h4{font-size:17px;color:#142B3B;margin:12px 0 5px}p,li{font-size:15.5px;line-height:1.82;letter-spacing:.1px}p{margin:0 0 16px;text-align:left}ul{margin:0 0 15px;padding-left:23px}li{margin:0 0 6px}figure{margin:15px 0 10px}figure img{display:block;max-width:100%;width:100%;max-height:348px;object-fit:contain}a{color:#00776F;overflow-wrap:anywhere;text-decoration:none}code{font-size:12px;overflow-wrap:anywhere}.cover figure img{max-height:330px}.cover h3{margin-top:18px}.toc p,.toc li{line-height:1.36;font-size:13.5px}.toc li{margin-bottom:3px}.toc ul{margin:2px 0 5px}.numeric p,.numeric li{font-size:15px;line-height:1.6}.numeric li{margin-bottom:4px}.numeric ul{margin-bottom:12px}.numeric h3{margin:8px 0 12px}.numeric h4{margin:10px 0 6px}.compact p,.compact li{font-size:13px;line-height:1.6;margin-bottom:10px}.compact figure img{max-height:230px}.compact h3{margin-top:12px}.compact h4{font-size:15px}.compact ul{padding-left:18px}.rpage img[src*='appointment'],.rpage img[src*='command']{max-height:95px}.rpage img[src*='fig-4-3']{max-height:210px}.rpage img[src*='surge-end']{max-height:340px}@media print{body{background:white}.rpage{margin:0}}@page{size:A4;margin:0}"""
    (OUT / "書面報告.html").write_text(
        '<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><title>24 路口雲邊協同無燈號交通系統</title><style>'
        + css
        + "</style><body>"
        + "".join(contents)
        + "</body></html>",
        "utf-8",
    )
    figures()
    print(
        json.dumps(
            {"report_pages": len(PAGES), "characters": len(md), "output": str(OUT)},
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    write()
