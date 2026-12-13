# 第二階段實作與驗證說明

本頁保存前一版單車道直行研究設計。最新預設路網已加入 3／2／1 車道、轉彎與故障救援，請先閱讀 [最新說明](REALISM.md)。重跑舊腳本時也會使用目前程式，歷史數據以原始 run_id、路網與設定檔為準。

本版是實際 Eclipse SUMO 四路口、四個邊緣程序及一個城市雲程序組成的本機研究系統。正常入口為 `http://127.0.0.1:8080`。目前依使用者要求先驗證本機，尚未部署公有雲。

## 啟動與操作

在專案根目錄執行：

```powershell
python -m venv .venv
./.venv/Scripts/python.exe -m pip install -r requirements.txt
./.venv/Scripts/python.exe -B -m runtime.app
```

也可執行 `Start-FlowLab.ps1`。停止時在啟動的終端按 Ctrl+C，入口會停止自己管理的城市雲及四個邊緣程序。服務預設綁定 loopback，讓本機研究流程使用。啟動前請確認 8000、8080、8101–8104 沒有其他服務占用。

由首頁表單選擇固定號誌、路側自適應或雲端協調，設定累計車輛、種子、需求期間及模擬上限，再按「開始 SUMO 實驗」。四個路口、車輛位置、速度、排隊與完成數都來自真正 SUMO。地圖支援縮放、車輛點選及鍵盤操作的車輛清單。

「已保存的實驗」可開啟原始車輛位置回放，時間軸可使用鍵盤或觸控操作。回放與即時畫面分別標示。手機版使用相同服務與資料，結果表在容器內橫向捲動。

## 實際運算方式

- 路網：J1–J4 組成 2×2 路網，八個外部入口／出口，單向一車道。此階段明確使用直行路徑；每輛車經過兩個路口。
- SUMO：1 秒步進、Krauss 跟車、固定車輛參數、正常安全檢查、啟用路口碰撞檢查、停用壅塞自動 teleport。
- 固定號誌：東西、南北交替，綠燈 30 秒、黃燈 3 秒、全紅 1 秒。
- 路側自適應：依自身排隊、接近車輛及最久等待計算方向需求。
- 雲端協調：各邊緣用真實 HTTP 傳送路口資料，城市雲依本路口需求、等待及其他路口的下游排隊計算建議。超過 10 模擬秒的鄰點資料排除。
- 安全切換：每個建議都經過邊緣的最短綠燈、最長綠燈、黃燈、全紅程序。城市雲提供建議，不直接跳過清空時間。
- 既有 `/reserve` 逐車衝突區預約 API 繼續保留，這一階段的 SUMO 路口由號誌控制。逐車預約接管 SUMO 入口是後續獨立工作，不能把這版號誌結果稱為無號誌自主路口。

## 故障處理與量測

首頁可勾選 120–180 模擬秒停止城市雲。這會停止真實城市雲程序，再重新啟動。邊緣連線失敗時使用明確的 `edge-safe-degraded` 本地需求策略，失去的是跨路口下游協調；黃燈與全紅規則持續使用。恢復後重新取得 `city-cloud-pressure` 決策。每秒每路口的決策來源會保存，故障事件也記入檔案。

HTTP 延遲分成兩種：結果中的 API P50／P95／P99 是模擬器到邊緣的真實往返時間，包含雲端協調時的額外往返；服務 `/performance` 與 `/metrics` 是該服務的處理量測。兩者的範圍不同。固定號誌由 SUMO 本地控制，所以其 API 數為 0。

目前 SUMO 在每次 HTTP 決策完成後才前進下一個模擬步，因此 API 延遲會增加真實執行時間、降低模擬加速比。網路延遲尚未作為模擬時間中的獨立事件推進，這版結果不能用來推論遠端延遲造成的車輛錯過時段；後續可加入非同步決策與訊息抵達事件進一步研究。

CPU 使用程序累積 CPU 秒表示；記憶體使用 RSS MB，保留每場開始、結束與採樣尖峰。Windows 的 venv 啟動器會另建真正 Python 子程序，系統已改為直接啟動服務解譯器並量測實際程序。SUMO 的 CPU 在關閉前擷取。這些資料可對照 wall time，但不是每秒 CPU 百分比。

## 重跑驗證

```powershell
./.venv/Scripts/python.exe -B -m unittest discover -s tests -v
./.venv/Scripts/python.exe -B experiments/run_stage2.py --seeds 42 43 44
./.venv/Scripts/python.exe -B experiments/load_test.py --requests 1000 --concurrency 1 8 32
./.venv/Scripts/python.exe -m pip install -r requirements-dev.txt
./.venv/Scripts/python.exe -B experiments/verify_browser.py --start
```

後三個指令需要正常入口運行。矩陣、HTTP 壓測及瀏覽器啟動實驗依序執行，避免兩場實驗爭用相同路口。`verify_browser.py` 使用獨立無頭 Chrome，僅操作本機研究入口，經過真實表單、API、SUMO、保存及重新讀取，不操作桌面或既有分頁。

`run_stage2.py` 對照同一批 1,000 輛、相同 600 秒需求期間的三種方法，再執行 3,000 輛高負載與實際故障案例。累計需求、尖峰同時在線、尚未進入道路與未完成車輛均各自記錄。HTTP 壓測是獨立合成遙測請求，不能當作同時有一千輛物理車輛。

## 保存成果

每場 `results/<run_id>/` 保存 `config.json`、SUMO 路網、需求檔、`sumo.log`、`tripinfo.xml`、`events.ndjson`、`frames.ndjson`、`summary.json`。`results/stage2-matrix.json` 為本次矩陣，`results/http-load.json` 為 API 壓測，`results/browser-verification/` 為實際瀏覽器截圖與驗證記錄。

早期開發紀錄也可能位於 results 中，正式比較以驗證報告明確列出的 run_id 與矩陣為準。`experiments/run_experiment.py` 是早期合成事件測試；其固定號誌的剩餘相位時間計算已修正，不能直接和舊報告數字混合比較。

## 下一階段

完成本機驗證並取得使用者驗收後，才進行遠端城市雲部署。現有入口保留 `--cloud-url https://...` 接口。公有雲的身分驗證、TLS、資料保存、跨網路延遲及負載成本要另外測量。本機 loopback API 延遲不能當作公有雲延遲。
