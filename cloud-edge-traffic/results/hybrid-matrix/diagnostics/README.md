# 開發測量與失敗紀錄

這個資料夾保存正式比較之前的診斷；正式十二場與三十六格以外層 `study.json`、`comparison.json` 為準。原始 SUMO 場次皆保留在 `results/<run_id>/`。

- `prototype-v1-study.json`：兩場開發測量。無燈號原型完成 1,440 輛；智慧號誌原型完成 1,423 輛，其餘 17 輛受錯車道隊首阻塞。兩者後續共用上游車道準備重新比較。
- `prototype-v2-failed-study.json`、`two-step-lane-diagnosis.json`：三車道左轉的第一段完成後，準備狀態被誤判為太晚。修正為保留跨兩段相鄰換道的準備狀態。
- `prototype-v3-failed-study.json`、`intermediate-stop-diagnosis.json`：第二段等待安全空隙時，匯流流程過早移除停等點，產生未授權進入。修正為保留路口前停等點至實際安全換道，另加停等狀態查核。
- `prototype-v4-stalled-study.json`、`stalled-upstream-gap.json`：J16 的換道隊首停在八十公尺準備點，鄰車正常減速後仍太靠近，無法取得側向間隙。保存即時快照後停止原生開發場次；修正為隊首先往前拉開距離，保留六十五公尺停等點。
- `prototype-v5-stalled-study.json`、`close-neighbour-lock.json`、`close-neighbour-before-fix.log`：近鄰目標車道車輛也被零速讓位指令鎖住，停滯可由原生密集鄰車案例重現。修正為只直接約束同車道後車，目標車道保留貼近車先通過、遠車安全停等留空隙的安排。
- `prototype-v6-failed-study.json`、`active-stop-insertion.json`：車輛已在上游讓位點停住時，路口停等點被插入到已到達停點之前，SUMO 正確拒絕。共用工具改為保留當前上游停點、在它之後加入路口停點，同時維持未來維修停點的路徑順序。
- `prototype-v7-stalled-study.json`、`final-tail-gridlock.json`、`v7-data-quality.json`：五個無近鄰車阻擋的換道隊首都停在計算上的65公尺邊界，補上浮點邊界容差及原始距離診斷。該場另含長時間計時中斷與4次城市雲連線失敗，曾使用既有路側本地安全控制及最近區域狀態，排除正式比較。
- `prototype-v8-study.json`、`native-signal-alignment-state.json`、`two-change-distance-before-fix.log`：無燈號完成1440輛的開發測量保留；智慧號誌對照揭露第一段延後到65公尺才開始，第二段準備空間不足。修正為依剩餘換道段數提早保留距離，並讓原生重試採相同標準；三種控制統一重跑。
- `prototype-v2-browser-verification.json`：修正前小車流的正常首頁自測，保留作開發紀錄。正式版本的網頁證據以外層 `browser/` 為準。
- `prototype-v9-study.json`、`v9-owned-stop-root-cause.json`：車輛退出當輪候選時，仍有效的讓位停車點失去管理紀錄。修正為用完整在途集合管理停車點；相同原生案例的v000248保有紀錄至460.5秒，再精確移除停車點繼續前進。
- `prototype-v10/`、`v10-outside-lease-stall.json`：長服務時間候選揭露線外入場授權互鎖。候選無燈號在2785秒快照中完成996輛、在途444輛，確認根因後停止。J11內部車輛為0，兩張授權仍被停在入口前0.101m的車持有。正式無燈號加入線外停車驗證與協調撤回後重跑。該智慧號誌場次曾經執行路徑核對後沿用於V11，該輪證明保存在 `prototype-v11/`；目前V13三種控制皆重新執行。
- `old-v2-browser/`：兩張舊版開發截圖，檔案完整保留；本輪正常網頁證據使用外層 `browser/` 中新產生的畫面。

原生回歸測試包含相鄰方向交換、後車讓位、連續兩段換道、目標車道堵住後再開放，以及指令未啟動時的零速等待與重試。正式驗收要求碰撞、車身重疊、未授權進入、異常加減速與服務錯誤皆為零。

- `prototype-v11/`、`v11-opposing-lane-false-block.json`：普通號誌故障候選出現一次城市雲逾時，該場排除正式對照。尾端另發現對向靜止車被對稱旋轉半徑誤當作目標車道阻擋；新增實際目標掃過範圍與對向橫向鎖定，保留原有同向前後安全餘裕。
- `prototype-v12/`、`v12-retry-boundary.json`：智慧號誌集中車潮完成1297輛、殘留143輛。v000347於68.3公尺、10.8 km/hr提出換道，原生指令未開始，一秒後取消時剩65.3公尺，正常煞車後停在64.8公尺而無法重試。V13預留5公尺指令與煞車空間；同一原生回歸案例在零預留規則失敗，預留5公尺後完成。另一隊首v001005受等寬直路對向車缺少合法性資料影響，已改從SUMO原生lane_connections匯出完整連接。V12無燈號候選在確認根因後由agent停止，保留為診斷。
- V13：所有十二場從同一份來源重新執行；外層資料才是本輪正式比較，舊版開發場次保留作根因與版本查核。
