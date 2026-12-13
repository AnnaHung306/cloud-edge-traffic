# 1 GitHub交付與資料範圍

本儲存庫對應24路口雲邊協同無燈號交通專題，程式位於 `cloud-edge-traffic/` 子目錄。Git版本保存程式與研究成果，SUMO與服務由本機正常入口啟動。

## 1.1 儲存庫內容

- `services/`、`runtime/`、`simulation/`、`shared/`、`web/`：可執行的服務、原生交通模擬與操作網頁。
- `tests/`、`experiments/`：回歸檢查與實驗工具。
- `docs/`、`deploy/`、`observability/`：方法、分工、部署設定與監控。
- `results/hybrid-matrix/`：正式十二場比較、三十六格數據、稽核及實際圖像。
- `results/presentation-videos/`：四種情境的實際模擬影片。
- `deliverables/雲邊交通專題_簡報與報告/`：Word、PDF、Markdown、簡報預覽、講稿與完整數據。

## 1.2 可直接操作的完整回放

儲存庫保留 `results/20261213-083716-reservation-465700/` 完整場次，包含24輛車、離峰需求、逐車預約與原生軌跡。此場次為正常入口的功能驗證，24輛全數抵達；正式36格比較採用的場次與種子另列於研究報告。

啟動正常網頁後，在已保存實驗列表找到該編號並按「回放」。影格、預約、指令、路線及SUMO輸出皆隨同保存，支援時間軸跳轉與車輛選取。

## 1.3 本機保留資料

歷史原始軌跡、事件及控制更新合計約106GB，保存於原開發電腦。Git保留對應的彙整結果、圖片、影片及來源版本；下載儲存庫後可直接查看正式比較結果，新增實驗會在本機產生自己的完整紀錄。歷史正式場次的完整回放使用原機資料，或在同版本及設定下重新執行產生。

`.venv/`、`work/`、本機資料庫、環境檔、金鑰及編輯器交易快取均由版控排除。部署憑證使用 `deploy/init_cloud_env.py` 於本機產生；設定方式見 [雲端部署說明](CLOUD_DEPLOYMENT.md)。

## 1.4 執行與驗證

從儲存庫根目錄進入程式目錄後執行：

```powershell
cd cloud-edge-traffic
python -m venv .venv
./.venv/Scripts/python.exe -m pip install -r requirements-dev.txt
./.venv/Scripts/python.exe -B -m unittest discover -s tests
./.venv/Scripts/python.exe -B -m runtime.app
```

安裝Chrome後，可從正常入口執行一場新實驗，再重新載入與回放。正式實驗工具保存設定、種子、來源雜湊與統計結果；部分歷史診斷與報告工具讀取既有大型原始資料，使用時先依各工具指定的場次準備資料。

來源檔案保留原換行位元組，並以來源封存及雜湊對照實驗版本。研究數據和交通控制邏輯沿用本機已完成的版本。
