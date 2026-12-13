# 如何把本專題部署成可驗證的雲端運算系統

本文件是部署設計與可執行容器套件。現階段已在本機以Linux容器、真實HTTP、持久化佇列與CPU配額執行測試。遠端主機、公開網域、平台帳單與跨網路數據，於正式部署時建立並驗證。

## 上雲後實際移動的工作

SUMO、車端代理及路側區域控制保留在實驗電腦。遠端執行城市控制API、工作佇列、資料保存及規劃worker。初始旅程規劃已接到worker；持續全域重規劃由城市控制程序執行。

初始規劃目前先在本機產生合法候選路徑，worker再依全市預測成本分配這批旅程；worker回傳的路線會寫入SUMO需求檔。報告中的worker CPU秒只量這項分配工作，候選路徑搜尋、傳輸、等待與持續更新分別記錄。多個worker擴展的是獨立規劃批次，同一城市的連續狀態仍由一個城市控制程序管理。

```mermaid
flowchart LR
  subgraph Laptop[本機／路側]
    S[SUMO車輛與道路]
    R[四區・24口逐車預約]
    UI[正常研究網頁]
    S --> R
    R --> S
    UI --> R
  end
  subgraph Cloud[遠端雲端]
    G[HTTPS入口]
    C[城市控制API・1副本]
    D[(持久化SQLite與工作佇列)]
    W[規劃worker・1到4副本]
    G --> C
    C <--> D
    W -->|領取工作與回傳結果| C
  end
  R -->|道路摘要・事故・可改道旅程| G
  G -->|路線與區域建議| R
```

這裡可以逐項查到哪個worker取得工作、使用多少CPU時間、何時完成，以及該結果如何成為SUMO的實際路線。研究網頁與SUMO原始畫面保留在本機，雲端保存控制資料與規劃成果。

## 已實作的服務責任

- **城市控制API**：收取路口摘要、初始需求與事故，保存壅塞及救援紀錄，執行持續分流，並把初始規劃交給worker。
- **持久化工作佇列**：使用SQLite交易原子領取工作，保存輸入摘要、等待／開始／完成時間與結果。工作編號重送會回傳原工作，內容不同則拒絕。
- **規劃worker**：每個工作建立獨立CityPlanner，執行真實初始路線分配，回傳結果、核心CPU秒、耗時、峰值記憶體與CPU配額。
- **故障處理**：worker領取有效期為60秒；失聯工作可重新領取，最多三次。舊領取權的遲到結果會被拒絕。工作失敗與等待逾時有明確錯誤，結果保持可追查。
- **權限**：本機／路側使用CLOUD_API_KEY；worker使用WORKER_API_KEY。worker金鑰只授權領取與完成工作，管理員權限另行驗證。金鑰不送到網頁JavaScript。

城市控制程序目前保存單一活動城市的規劃狀態，資料庫採單寫入者。這個服務維持一個副本；worker可獨立增加副本。需要多個控制副本或多城市同時持續控制時，再把活動狀態與寫入責任移到共用資料服務。

## 情境怎麼分配運算

- 一般通行：每0.5模擬秒由本機四個區域HTTP服務處理24口逐車狀態，各口核准通行與速度。雲端約每10模擬秒收一次道路摘要，原始相機畫面及全道路車身檢查留在車端／路側。
- 尖峰／離峰：全市排隊達40輛時，全域更新加密至2模擬秒；空路口降低控制重算頻率，新車與實際占用立即喚醒。安全檢查維持0.5秒。CPU、傳輸批次及SUMO模型燃油分別量測。
- 區域壅塞：區域先降低滿載下游的接收配額；雲端從全市剩餘路線估計遠端車流，滿足改道條件的車再收到新路線。近期已承諾的通行時段保持有效。
- 隨機故障：近車安全停等、換道；區域依可用車道節流；雲端把事故路段成本提高、讓較遠車輛繞行並保存救援狀態。維修車實際行駛與停靠由SUMO及路側控制完成。
- 大量新需求：初始旅程規劃拆成互相獨立的工作，由worker佇列分配。增加worker可服務更多獨立規劃批次；同一城市持續控制的狀態目前由控制程序負責。
- 回覆過晚或失聯：回覆進入帶有效期的接收流程，過期作廢；區域依本區資訊安全降級。工作領取逾期則重新排隊，舊worker的遲到結果會被拒絕。

SUMO提供車輛位置、速度、車道與旅程狀態，相當於這個模擬實驗的資料來源。雲端使用道路與需求資料做真正的路線計算，GPS只是在實車階段取得位置的其中一種方式。這套研究可以在模擬輸入下比較真正的服務執行、資源成本、訊息延遲與交通效果。

未來實車的低延遲安全決策仍需路側與車端完成。雲端適合資訊範圍較大、更新週期較長及可分批的工作；將這種分工與量測結果對照，便能回答何種情況值得上雲。

本輪另外提供control_location雲端對照，把相同逐路口控制器放到城市雲/control/batch，以實際HTTP端點、逐步決策雜湊及回覆耗時比較。這是集中計算的研究組；建議部署維持逐車安全在路側，全域規劃在遠端。planner_location與control_location分開記錄，前者移動全域規劃，後者移動逐口控制，兩項設定有各自的量測用途。

研究假設是「跨區資訊、佇列分工與資源擴展能改善哪些情境」。以同等資源記錄服務吞吐、排隊時間、CPU、網路量、逾時與實際交通結果，才能判斷效益。雲端擁有較多資源時，會把增加的CPU與費用列出；單次路口請求在遠端更快並非預設結論。

## 路線A：雲端虛擬主機＋Docker Compose

這條路線可以使用提供Linux虛擬主機的平台，使用deploy/compose.cloud.yaml部署同一組程式。正式量測要記錄主機供應商、區域、CPU／記憶體、磁碟與收費條件。

### 1. 準備主機、網域與資源

主機安裝Docker與Compose，設定公開DNS指向主機。公開入口使用80與443，城市API的8000埠及資料庫留在容器私有網路。SSH依自己的管理網路設定。

控制服務CPU上限1vCPU，gateway上限0.5vCPU；每個worker上限1vCPU。比較四個worker時，主機需容納這些配額並留系統餘裕；如果主機CPU不足，將超額分配明確列入實驗條件。記憶體上限分別為控制服務512MiB、gateway256MiB、每個worker256MiB，另保留作業系統空間。

### 2. 上傳核對過的發布套件

以experiments/pack_cloud_release.py產生套件，包含services、shared、deploy與檔案雜湊，排除work、既有資料、原始圖片與憑證。經同意後，以自己的SSH／SCP管道將套件傳到指定主機，核對SHA-256再解壓。

尖離峰研究的新版套件存於results/peak/release，可用`python -B -m experiments.pack_cloud_release --output results/peak/release`產生，並用`python -B -m experiments.verify_cloud_release --output results/peak`檢查。發布套件只含遠端控制、worker與部署檔，正常研究網頁與SUMO保留本機；上一輪套件另存在results/research/release。

本次保持本機；這一步的外部上傳與付費資源由正式部署階段執行。

### 3. 在主機產生部署金鑰

以下命令中的網域改為自己的公開DNS：

```bash
python3 deploy/init_cloud_env.py --host traffic.example.edu --output .env.cloud
```

程式建立伺服器用.env.cloud，以及只含CLOUD_URL與CLOUD_API_KEY的.env.cloud.client。檔案以僅擁有者可讀寫的權限建立，既有檔案會保留。終端只顯示路徑。

### 4. 啟動控制服務、HTTPS入口與一個worker

```bash
docker compose --env-file .env.cloud -f deploy/compose.cloud.yaml -p flowlab-cloud up -d --build --scale worker=1
docker compose --env-file .env.cloud -f deploy/compose.cloud.yaml -p flowlab-cloud ps
```

gateway使用Caddy為公開網域提供HTTPS，Caddyfile將請求交給私有網路中的control:8000。城市狀態及工作放在cloud-state volume；憑證放在gateway volume。公開憑證與網域連通性在實際主機上驗證。[Caddy HTTPS說明](https://caddyserver.com/docs/automatic-https)

### 5. 本機連接遠端控制服務

透過自己的安全管道，將客戶端專用檔案放到本機work/remote-cloud.env。關閉本專案既有8080程序後啟動：

```powershell
./Start-RemoteCloud.ps1
```

正常網頁仍在127.0.0.1:8080，SUMO仍在本機。全域規劃位置選「預設城市雲」，延遲來源選「實測HTTP時間＋設定延遲」，啟動車流後確認遠端出現24口遙測、city-plan工作與worker完成結果。

### 6. 依工作需求增加worker

```bash
docker compose --env-file .env.cloud -f deploy/compose.cloud.yaml -p flowlab-cloud up -d --scale worker=2
docker compose --env-file .env.cloud -f deploy/compose.cloud.yaml -p flowlab-cloud up -d --scale worker=4
```

worker透過領取工作分配負載，保持控制服務與資料volume不變。先做手動1／2／4副本實驗，量測排隊與吞吐量，再決定是否增加依佇列長度自動調副本的控制器。

同一台VM內增加worker，會共用該VM的總資源。要驗證多機擴展時，可把相同worker映像放到其他主機，CONTROL_URL指向控制服務的HTTPS或私有網路位址，僅提供WORKER_API_KEY，並保存主機與副本身分。現階段的本機容器結果另行標示。

CPU配額及記憶體上限依Docker資源限制設定，實際使用量與配額分開保存。[Docker資源限制](https://docs.docker.com/engine/containers/resource_constraints/)

## 路線B：Railway承載同樣的服務

Railway負責容器執行、網路、volume與服務副本；專題的運算工作仍由上面的程式完成。具體配置如下：

1. 建立獨立專案與研究環境，保留既有專案。
2. 建立city-control服務，使用deploy/Dockerfile.control建置的映像；或明確指定同一路徑作為來源建置檔。
3. city-control設定PORT=8000、BIND_HOST=0.0.0.0、DATABASE_PATH=/data/cloud.db、PLANNING_BACKEND=worker，以及三項金鑰。配置一個/data volume，副本維持1。
4. 為city-control產生HTTPS網域，healthcheck設為/health，確認平台轉發到8000埠。
5. 建立compute-worker服務，使用deploy/Dockerfile.worker映像。設定CONTROL_URL=http://city-control.railway.internal:8000與相同WORKER_API_KEY，worker採無volume設計。
6. 為控制服務與worker設定CPU及記憶體上限，先使用一個worker，逐次改為二與四個，保留每次實際副本及資源設定。
7. 本機Start-RemoteCloud.ps1改用該HTTPS網域與客戶端金鑰，從正常網頁啟動同一組SUMO場次並量測。

私有DNS用於同專案服務間通訊；公開HTTPS網域供本機路側連線。[Railway私有網路](https://docs.railway.com/networking/private-networking)

volume提供持久保存；帶volume的控制服務與無volume的worker採不同擴展方式。[Railway volume](https://docs.railway.com/volumes)、[服務擴展與volume限制](https://railway.com/guides/deploy-scale-docker-containers-railway)

部署健康檢查用來確認新服務就緒，持續存活監控與實驗期間的中斷觀測另行量測。[Railway healthcheck](https://docs.railway.com/deployments/healthchecks)

目前Railway官方文件已將railway.json／railway.toml標為棄用，改用Infrastructure as Code。因此本套件提供平台無關的容器與具體設定；正式選定Railway後，再用當時的IaC或服務設定建立獨立專案，先查看變更計畫。[Railway IaC](https://docs.railway.com/infrastructure-as-code)

## 正式雲端驗收要留下哪些證據

- 原始碼與映像雜湊、平台服務ID、部署區域與資源上限。
- 本機SUMO場次編號、需求雜湊與遠端city-plan工作編號。
- 實際worker ID、CPU秒、排隊與完成時間，及與本機相同的規劃輸出雜湊。
- 跨網路HTTP P50／P95／P99、資料量與訊息過期數，並記錄0.5秒模擬步長的量化方式。
- 原生交通等待、抵達差、未完成車輛，以及碰撞與全道路車身檢查。
- 控制服務重新部署後保存資料的重新讀取，及worker副本增減後的工作守恆。
- 平台實際CPU、記憶體、儲存、網路及帳單期間，成本與效能一起呈現。

本機容器與延遲模型先回答架構及工作分配問題；實際遠端主機資料完成後，再回答特定平台、區域與費用條件下的雲端效益。
