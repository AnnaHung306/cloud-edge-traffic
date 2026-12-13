# 尖離峰研究資料

- study.json：peak31-v5正式31場研究的設定、執行順序、進度與完成結果。
- development/：修正前失敗場次的診斷索引，原始場次保持在results/<run_id>/。
- smoke*.json：正式矩陣之前的小規模整合檢查，不納入正式比較。
- browser/：正常首頁及實際保存回放的操作驗證與截圖。
- audit.json、metrics.csv、comparison.json與PNG：全部正式場次完成後，由原始資料核對產生。
- reproduction-*.zip與reproduction.json：凍結計算核心、實驗與分析工具、固定套件版本及檔案SHA-256；與大型原始結果分開保存。

上一版使用來源0d4035c852052c1f3db71f8a9be781e568f2e6db2f520bbbfc9443fc08ef48ff及入口上限修正版39f3a6f70492b8c9b93a8b2273347c99ad86a7467daf9c91f3b01e58bd73d792。原20場保留作歷史版本；v2加入30m入口直行緩衝，v3再修正跨道路斜尾淨空、路口內換道及道路末端換道完成限制。v4加入新換道前的車身空間檢查；v5納入車身與換道剩餘目標路徑的提早煞停；正式31場依v5同一完整來源重新執行。各場config.json與來源ZIP保存實際來源，禁止跨物理版本合併正式比較。舊版回放驗證將8,520筆實際路口紀錄對照原生號誌XML，並保存當時前端雜湊。

歷史版本曾因1,440筆初始規劃超過2MB入口中斷，當時已完成19場保留；後續版本只將/city/plan傳輸上限改為16MB，控制與物理計算逐檔核對。各run仍保存各自完整來源；共同計算指紋只對該項指定入口賦值做明確正規化。失敗索引與重啟前無活動工作證據在development，詳細方法見docs/PEAK_EXPERIMENT_PROTOCOL.md。

v2的一場完整固定號誌計算另有換道未完成警告，仍列未通過驗證；感應號誌的跨道路車尾失敗與兩場索引保留在development/study-before-cross-edge-tail-fix.json。v1/v2數據不納入v5正式統計。

v3的低速換道車尾重疊診斷保存在development/study-before-maneuver-admission-fix.json；原始場次20261207-144715-local-952500不納入v4統計。

v4的三場完整計算與單口預約高密度失敗保存在development/study-before-target-corridor-fix.json，各run原始資料保留；v5先重跑此失敗設定。

capacity-boundary.json保存事先登記的低負載補測，主31場設定保持一致。metrics.csv以group區分主實驗與補測；capacity-boundary-plan.json保存於development並納入重跑套件。進度檔使用原子替換與Windows短暫讀取鎖重試，第15離峰場次沿用原始結果恢復，未重算。
