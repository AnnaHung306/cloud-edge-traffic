# 逐車預約改善：正式資料入口

本資料夾以study.json列出的18場作正式比較，開發反例與被排除的執行中斷樣本分開保存。

[完整結果](../../docs/RESERVATION_IMPROVEMENT.md)・[驗證紀錄](../../docs/RESERVATION_VALIDATION.md)・[實驗規則](../../docs/RESERVATION_EXPERIMENT_PROTOCOL.md)・[逐場CSV](metrics.csv)・[獨立稽核](audit.json)
[1,440筆逐車抵達配對](paired-arrivals.csv)・[執行環境](environment.json)・[正常網頁操作證據](browser/verification.json)
[城市雲完整輸出核對](cloud-equivalence.json)・[計算剖析](cloud-deadline-profile.txt)

交付來源：`164012f909257779264a3e7cc09b08f5dc005c43ae15d25685a0097c1fb0e4e4`。逐場來源另列metrics.csv及config.json。正常網頁：http://127.0.0.1:8080。

## 正式場次

- **random-incidents**：完成720/720、在路0、未插入0；[原始資料](../20261208-001055-reservation-400100/)。
- **commute-72-improved**：完成480/480、在路0、未插入0；[原始資料](../20261208-001332-reservation-862300/)。
- **commute-71-improved**：完成480/480、在路0、未插入0；[原始資料](../20261208-001503-reservation-667800/)。
- **commute-73-improved**：完成480/480、在路0、未插入0；[原始資料](../20261208-001636-reservation-548200/)。
- **commute-71-fixed**：完成480/480、在路0、未插入0；[原始資料](../20261208-001810-fixed-179000/)。
- **commute-73-fixed**：完成480/480、在路0、未插入0；[原始資料](../20261208-002113-fixed-127000/)。
- **commute-71-local**：完成480/480、在路0、未插入0；[原始資料](../20261208-074730-local-487300/)。
- **commute-72-local**：完成480/480、在路0、未插入0；[原始資料](../20261208-075452-local-471700/)。
- **heavy-reservation**：完成829/1440、在路292、未插入319；[原始資料](../20261208-075620-reservation-774300/)。
- **commute-72-fixed**：完成480/480、在路0、未插入0；[原始資料](../20261208-083429-fixed-876700/)。
- **commute-73-local**：完成480/480、在路0、未插入0；[原始資料](../20261208-083707-local-105900/)。
- **ablation-legacy**：完成475/480、在路5、未插入0；[原始資料](../20261208-091754-reservation-886400/)。
- **ablation-cruise**：完成453/480、在路27、未插入0；[原始資料](../20261208-092211-reservation-932900/)。
- **ablation-following-quota**：完成480/480、在路0、未插入0；[原始資料](../20261208-092717-reservation-677600/)。
- **offpeak**：完成48/48、在路0、未插入0；[原始資料](../20261208-092847-reservation-414600/)。
- **heavy-no-coordination**：完成635/1440、在路165、未插入640；[原始資料](../20261208-092941-reservation-406700/)。
- **heavy-fixed**：完成707/1440、在路215、未插入518；[原始資料](../20261208-093943-fixed-417200/)。
- **heavy-local**：完成674/1440、在路766、未插入0；[原始資料](../20261208-104435-local-275500/)。

## 診斷與保存

- browser保存正常網頁操作與回放截圖；單元測試暫存由測試自行清理。
- development-*保存開發與環境反例，正式平均只使用上列場次。
- native-retry-counterexample.json保存換道未啟動的原生故障注入反例；該測試與正式車流分開。
- study.json中的excluded_attempts記錄非預期中斷樣本，完整原始檔留在對應run_id資料夾。
- reproduction.json記錄本機重跑套件與SHA-256；大份原生輸出保留在原專案results資料夾。

## 本機重跑套件

[下載本機ZIP](reproduction-58a6fbae2d7c649d.zip)・[檔案SHA-256與清單](reproduction.json)

套件包含凍結來源、原始配對需求、測試／分析程式、部署遷移與操作證據；原生大檔保留在原專案results/<run_id>。
