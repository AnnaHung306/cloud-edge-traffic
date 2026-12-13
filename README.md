# 雲邊協同無燈號交通系統

使用 Eclipse SUMO 建立24路口城市，由路側、區域與城市層共同處理逐車通行、壅塞分流及隨機故障救援。比較普通號誌、智慧號誌與無燈號自適應控制，保存12場實驗與36格路口尺度結果。

![24路口城市實際回放](cloud-edge-traffic/deliverables/雲邊交通專題_簡報與報告/assets/city.png)

## 開始操作

程式位於本儲存庫的 `cloud-edge-traffic/` 子目錄。在儲存庫根目錄執行：

```powershell
cd cloud-edge-traffic
python -m venv .venv
./.venv/Scripts/python.exe -m pip install -r requirements.txt
./.venv/Scripts/python.exe -B -m runtime.app
```

開啟 [本機正常入口](http://127.0.0.1:8080)，設定起終點、車流、控制方式及故障條件，再啟動真正的SUMO實驗。新下載版本包含一場24輛車的完整原生紀錄，可直接由實驗列表進入回放。

## 程式與成果

- [專案操作與架構](cloud-edge-traffic/README.md)
- [GitHub交付與資料範圍](cloud-edge-traffic/docs/GITHUB_HANDOFF.md)
- [書面報告 Word](cloud-edge-traffic/deliverables/雲邊交通專題_簡報與報告/書面報告.docx)
- [書面報告 PDF](cloud-edge-traffic/deliverables/雲邊交通專題_簡報與報告/書面報告.pdf)
- [簡報預覽](cloud-edge-traffic/deliverables/雲邊交通專題_簡報與報告/上台簡報_預覽.pdf)
- [實驗結果與36格數據](cloud-edge-traffic/results/hybrid-matrix/README.md)
- [四情境模擬影片](cloud-edge-traffic/results/presentation-videos/README.md)

## 資料保存

上傳內容包含程式、設定範本、研究文件、報告、彙整數據、驗證圖像，以及一場可操作的完整回放。約106GB的歷史原始軌跡、執行環境、工作資料庫及憑證保留於本機；正式結果的彙整資料與來源版本資訊保存在儲存庫中。

`.gitattributes` 保留原有檔案位元組與換行方式，讓實驗來源雜湊維持可核對狀態。GitHub儲存庫保存程式與成果；交通服務由使用者啟動於本機。
