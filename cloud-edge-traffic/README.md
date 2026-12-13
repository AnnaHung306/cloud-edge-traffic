# 雲邊車協同自主交通原型

目前為 24 路口本機城市研究版本：真正 Eclipse SUMO、大中小車道、56 組縮拓道連接、地圖選起終點、四個區域中心、城市雲主動分流及實體維修車。依使用者要求，部署維持本機。

本輪已完成**無燈號自適應控制**：順暢時在250公尺內提前預約並沿途調速，排隊或等待累積時切換成組放行，需求降低後恢復調速。集中車潮保留正常通勤的同一批96輛社區車，其餘1344輛限定幹道；起步、三秒換道、匯流及隨機故障救援均保留。三種控制以相同版本完成12場真正SUMO實驗，整理成36格，包含發車端與城外等待及未完成需求。171項測試、正常首頁、本機容器及保存回放已自測，成果待使用者確認。完整結果見[本輪實測報告](results/hybrid-matrix/README.md)、[36格資料](results/hybrid-matrix/matrix-36.csv)與[實驗方法](docs/HYBRID_PROTOCOL.md)。

本組集中車潮中，無燈號與普通號誌均完成1440輛，智慧號誌完成1393輛、殘留47輛；無燈號於1924.5秒清空，普通號誌於2426.5秒清空。通勤平均全旅程停車為無燈號5.318秒、智慧號誌24.585秒；隨機故障為108.330秒、60.775秒。離峰整段耗時兩者相近。各情境目前一組配對種子，報告同時呈現較好與較慢的結果；集中車潮的無燈號城外等待較智慧號誌多，已納入全需求比較。前輪遠處預約資料保留於[歷史報告](results/advance-matrix/README.md)。

補充成果：[隨機故障原因分析與公開應對策略](results/incident-review/README.md)、[四情境報告錄影](results/presentation-videos/README.md)。影片使用產生表格的同一場次，保留全部保存影格；本次新增只讀分析與錄影工具，交通控制核心維持原版。

城市操作見[城市實作說明](docs/CITY_IMPLEMENTATION.md)。前一輪18場同車流比較與112項測試保留於[逐車預約瓶頸修正與重跑](docs/RESERVATION_IMPROVEMENT.md)、[該輪驗證紀錄](docs/RESERVATION_VALIDATION.md)、[該輪實驗協議](docs/RESERVATION_EXPERIMENT_PROTOCOL.md)與[該輪資料入口](results/reservation-improvement/README.md)。較早31場主實驗與2場容量補測保留於[尖離峰歷史比較](docs/PEAK_RESULTS.md)，作改善前基準；[城市歷史結果](docs/CITY_RESULTS.md)及原四路口功能一併保留。

道路故障目前使用獨立事件種子，每場自動抽取並保存；正常首頁可選低機率或隨機壓力測試，預設最多三件。近車安全併道、區域依剩餘車道節流、城市雲讓遠車改道，以及維修車到場清障均接入真實SUMO。操作與證據見[隨機事故與多層應對](docs/RANDOM_INCIDENTS.md)。

目前預設為**無燈號自適應控制**：路側依實際車道與轉彎路徑安排逐車時段與速度，壅塞時按保護行向成組放行。大、中、小路口、起步加速度、安全換道及實體維修車均接入同一控制流程。操作、實驗與研究範圍見 [逐車預約實作及驗證](docs/RESERVATIONS.md)。前版號誌基準保留於 [多車道與故障救援說明](docs/REALISM.md)、[第二階段說明](docs/STAGE2.md) 及 [歷史驗證報告](docs/VALIDATION.md)。

## 雲端運算比較與本機容器

較早一輪分開量測單口／區域／全域效果、部署與延遲成本，以及固定或增加CPU資源時的worker擴展。歷史結果見[雲端組件與佇列測試](docs/CLOUD_RESEARCH_RESULTS.md)，方法見[該輪量測協議](docs/CLOUD_EXPERIMENT_PROTOCOL.md)，核對與版本差異見[該輪驗證紀錄](docs/CLOUD_VALIDATION.md)。舊原生waitingTime排除排定停車，本輪尖離峰研究改用逐步物理速度停等與全需求完成分母。

安裝Docker Desktop並啟動後，先停止本專案既有8080程序，執行 `./Start-ResearchCloud.ps1`。它會啟動正常研究網頁、主機城市雲，以及獨立Linux容器控制服務和一個計算worker；首頁可選「容器worker」比較。憑證保存在忽略版控的work/research.env。此流程只在本機執行。

真正上雲時，SUMO與路側控制保留本機，將城市控制API、持久化工作佇列、規劃worker與資料保存部署到遠端主機。套件、HTTPS、權限、私有網路、CPU配額、volume與連線方式見[具體雲端部署](docs/CLOUD_DEPLOYMENT.md)。遠端運算服務部署依後續授權執行。

## 正常入口

```powershell
python -m venv .venv
./.venv/Scripts/python.exe -m pip install -r requirements.txt
./.venv/Scripts/python.exe -B -m runtime.app
```

開啟 **http://127.0.0.1:8080**。也可執行 `Start-FlowLab.ps1`。預設為24口無號誌城市，先點地圖或選單設定起終點，再選協調層級、車流、故障與車輛需求。24口提供無燈號自適應、固定號誌與需求感應號誌的同圖比較，逐口控制位置另以control_location區分。完成後可讀取原生旅程、抵達差、雲端保存紀錄及回放；原四口歷史基準保留於路網選單。

GitHub下載版的程式、報告、彙整結果及一場完整24輛車回放已整理於儲存庫；歷史大型原始軌跡保存於開發電腦。下載後的資料範圍及重跑方式見 [GitHub交付說明](docs/GITHUB_HANDOFF.md)。

以下為原型服務分工，24口版本的完整功能以城市實作說明為準：

- SUMO 車輛：提供真實模擬位置、速度、跟車、排隊與路線。
- 路側邊緣：保存單一路口的短期占用狀態，在低延遲下核准或拒絕預約；雲端失聯時仍能安全運作。
- 城市雲：管理路口註冊、緊急任務權杖、跨路口狀態與長期遙測，不直接取代車端煞停。

逐車預約模式建立零號誌程式的 SUMO 路網，使用 GUIDE、HOLD、CHANGE_LANE 與 ENTER 指示。每筆 ENTER 都對應車輛專屬預約，並以實際車尾清空確認釋放資源。固定號誌與需求感應號誌作為交通控制比較，路側／城市雲作為運算位置比較。

## 已完成的功能

- 以時空衝突區為基礎的路口預約。
- 一般車、共享運輸車、緊急任務車的等級驗證與保存；批次優先排序屬後續功能。
- HMAC 短效緊急任務權杖，可限制車輛、路口及到期時間。
- 重複請求的冪等處理、過期請求拒絕及安全時間緩衝。
- 雲端路口註冊、心跳、全域狀態與事件紀錄。
- 邊緣節點獨立運作及雲端失聯降級。
- Prometheus 格式的 `/metrics`。
- 合成車流實驗：固定號誌與預約式控制比較、延遲與封包遺失注入。
- 單元、HTTP 整合、雲端協調、清空時間及瀏覽器操作驗證。
- 正常入口以獨立程序啟動城市雲與四個區域中心，每區保存六個路口的獨立排程狀態；另保留原四口服務供舊基準使用。Docker Compose 目前提供四路口服務及 Prometheus 設定。

## 快速驗證

在本目錄執行：

```powershell
./.venv/Scripts/python.exe -B -m unittest discover -s tests -v
```

瀏覽器驗證需要先啟動正常入口並安裝 `requirements-dev.txt`，僅使用獨立Chrome操作本機專題。`experiments.verify_hybrid_browser`與歷史矩陣驗證工具會核對研究來源並讀取原始正式場次，使用前依 [GitHub交付說明](docs/GITHUB_HANDOFF.md) 準備對應資料。下載版可直接從正常入口操作新實驗，或回放隨附的24輛車完整場次。24口的配對、同批次、千車與中斷案例，使用 `experiments/run_city.py paired`、`cohort`、`load`、`outage`。舊API未指定路網時沿用四口，首頁則明確送出24口設定，保留既有腳本相容性。

## 舊版逐車預約 API 個別啟動

這組指令僅用於原型 API，請先停止 8080 正常入口，避免埠號占用：

```powershell
python -m services.cloud.app --port 8000
python -m services.edge.app --port 8101 --intersection-id TW-TPE-001 --cloud-url http://127.0.0.1:8000
python -m services.vehicle.simulator --edge-url http://127.0.0.1:8101 --vehicles 30
```

常用端點：

- 城市雲健康檢查：`http://127.0.0.1:8000/health`
- 城市雲路口狀態：`http://127.0.0.1:8000/intersections`
- 邊緣健康檢查：`http://127.0.0.1:8101/health`
- 邊緣逐車預約狀態：`http://127.0.0.1:8101/reservations/state`
- 邊緣 Prometheus 指標：`http://127.0.0.1:8101/metrics`

## Docker Compose

```powershell
docker compose up --build
```

服務：

- `cloud-control`：8000
- `edge-north`：8101
- `edge-south`：8102
- `edge-east`：8103
- `edge-west`：8104
- `prometheus`：9090

## 目錄

```text
cloud-edge-traffic/
  services/cloud/       城市雲控制面
  services/edge/        路側邊緣排程與 API
  services/vehicle/     車端／車流產生器
  shared/               訊息、權杖與衝突模型
  experiments/          可重現效能實驗
  tests/                單元與整合測試
  observability/        Prometheus 設定
  docs/                 架構、分工與後續 SUMO 介接
  simulation/           真正 SUMO 場景、逐車執行、號誌基準與記錄
  runtime/              本機服務管理與正常入口
  web/                  讀取真實模擬的研究介面
  results/              各場實驗與瀏覽器驗證證據
```

## 研究邊界

- 24路口城市包含每向三／二／一車道、左直右合法連接與56組縮拓道連接；車輛跟車、加減速及換道由SUMO計算。原四路口基準持續保留。
- 預約依路徑衝突、目標時段及出口接收空間核准；沿途速度指令保留道路速限、起步加速度與換道安全限制。早期採18 km/hr固定控制上限的場次保存於歷史實驗資料。
- 車端目前讀取 SUMO 狀態；實車感知、通訊誤差與道路安全認證另有對應研究工作。
- HMAC 權杖用於原型驗證；正式系統應改為 PKI、硬體金鑰及撤銷機制。
- 後續擴充遠端雲端、正式多種子比較、路徑分段占用與資源擴展。本機城市雲先以獨立程序完成管理、壅塞彙整與救援紀錄。

