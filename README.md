# 遊戲天堂 i-Gamer（Django 全端遊戲平台與行為分析系統）

本專案為「遊戲天堂 i-Gamer」的 Django 5.2 全端重構與使用者行為分析系統（結合 Material Design 3 風格介面設計、真實會員與分級權限防護、HTML5 遊戲沙盒、Opt-in 行為事件追蹤與管理後台統計 Dashboard）。

---

## 核心功能

### 1. 遊戲探索與互動體驗
* **即時搜尋與智慧聯想**：支援遊戲中英文名稱與標籤搜尋，同步顯示聯想下拉選單（`#searchDropdown`），並提供單一自訂清除鈕與跨欄空狀態重置。
* **分類與排序篩選**：支援側邊欄分類（全部、休閒趣味、雙人同樂、動腦益智、射擊遊戲）、熱門標籤快速檢索，以及依評分或分級年齡排序。
* **視覺化操作指南與展示區分**：詳情頁依 `controls_type`（`DUAL_KEYBOARD`、`PUZZLE_SLIDE`、`SINGLE_WASD`）繪製鍵盤操作提示；已實作的 3 款 HTML5 遊戲（`2048`、`冰火姊妹：神殿探險`、`翻滾小球`）支援內嵌遊玩、重新開始與全螢幕，未開放遊玩的遊戲則明確標示「展示頁・尚未開放遊玩」。

### 2. 會員認證與三層分級安全防護
* **Django Session + CSRF 認證**：取代前端模擬登入，使用真實密碼強度驗證（至少 8 碼、不可過於常見或純數字）、出生日期檢核與 `HttpOnly` / `Secure` Cookie 防護。
* **三層年齡分級防線（`12+` / `18+`）**：
  1. **前端分流引導**（`#ratingDialog`）：訪客直接引導至登入／註冊彈窗；未達齡會員停用啟動按鈕；合格會員顯示綠色年齡驗證通過狀態。
  2. **API 預檢**：跳轉前先驗證 `GET /api/games/<pk>/access/`。
  3. **伺服器硬攔截與檔名白名單**：`/games/<pk>/play/` 與 `/games/<pk>/frame/` 再次檢核權限，且 `game_frame()` 僅允許讀取白名單內的 HTML5 遊戲檔並加上 `@xframe_options_sameorigin`。

### 3. Opt-in 行為追蹤與意見回饋（Week 10–11）
* **使用者測試追蹤器（`UITracker`）**：預設關閉，使用者於頁首「使用者測試與操作紀錄」選擇測試階段（`peer_test` 同儕測試／`self_test` 功能驗證）並按「開始測試」後才啟用；狀態保存於該分頁 `sessionStorage`，支援離線重試、本機檢視與 `igamer-events.json` 匯出。
* **隱私零落盤設計**：不記錄帳號、密碼、Email 或完整搜尋關鍵字（搜尋僅記錄 `keyword_length` 與 `result_count`，並設 500ms 防抖）；可見停留時間 `page_duration` 會排除切換分頁或最小化的背景時段。
* **網站使用回饋**：任何頁面底部皆可提交「按讚／倒讚」與 1–2000 字具體意見至 `POST /api/feedback/`。

### 4. 2合1 統一管理後台、零 SQL 統計工作台與雙層級 Gemini Agent
* **2合1 統一殼層與 S1 側邊欄**：覆寫 [templates/admin/base_site.html](templates/admin/base_site.html) 整合深色主題（首次開啟預設深色、保留右上角亮／暗／自動切換）、S1 可收合側邊欄（收合至 `64px` 時提供不裁切的 Portal 懸浮 Hint）與強化版 `ModelAdmin` 列表（封面漸層色塊、分級色徽章、可遊玩狀態與縮排 JSON 檢視）。
* **Top Bar 全域快速導覽 Agent（`Ctrl+K`）**：常駐頂部列，依員工權限與關鍵字即時定位站內統計圖表、遊戲編輯頁與唯讀稽核紀錄。
* **L2 左右互換工作台（`/admin/dashboard/`）**：
  * **左側 58% 動態數據工作台**：提供免 SQL 時間（全部／今天／近 7 天／近 30 天）與測試階段篩選、6 張 KPI 指標卡、6 張預設圖表（每日事件與工作階段趨勢、**核心任務轉換漏斗**、事件類型排行、頁面熱度、停留時間含中位數、回饋統計）＋ 3 組脫敏脈絡快照（遊戲健康度、去識別化事件樣本、文字回饋審閱），以及一鍵複製摘要 JSON／下載 UTF-8 BOM CSV；若 Chart.js CDN 失效則自動展開全部 6 張 `table.chart-table`。
  * **右側 42% 介面資訊分析副駕駛（Agent 2）**：嚴格鎖定左側當前顯示的視圖資料，在思考與 Tool Using 階段即時生成對應形狀的空白 Shimmer 骨架方塊；支援選填個人 **Google Gemini API Key**（或伺服器 `GEMINI_API_KEY`，後端固定使用驗證穩定之單一模型）；未填金鑰或開啟手動強制離線模式時自動降級為「離線規則模式」並支援跨視圖一鍵切換提案卡。
* **唯讀稽核保護**：`UIEvent` 與 `Feedback` 在 Django Admin 中全面禁止新增、修改與刪除，確保測試紀錄完整性。

---

## 系統架構與文件導覽

本專案採 **單體式 Django 全端架構**，公開頁面（`/`、`/games/<pk>/`、`/games/<pk>/play/`）皆由 `views.shell()` 渲染共用殼層 [templates/index.html](templates/index.html)，透過 `json_script` 將遊戲資料與登入狀態安全注入前端，並依嚴格順序載入 `tracker.js` → `main.js` → `feedback.js` 進行客戶端互動控制。

| 層級 | 主要技術 |
| :--- | :--- |
| **後端框架** | Python `3.12.9` + Django 5.2 + Gunicorn |
| **資料庫** | SQLite（本機開發）/ Neon PostgreSQL（正式環境，透過 `DATABASE_URL` 切換） |
| **靜態資源** | WhiteNoise (`CompressedManifestStaticFilesStorage`) |
| **前端與圖表** | 原生 HTML5 (`<dialog>` / `<iframe>`) + CSS3 + Vanilla JS；後台使用 Chart.js 4.4.8 |

### 專案目錄結構

```text
igamer-project/
├── config/                     # Django 專案設定與根路由
│   ├── settings.py             # 環境變數、Neon/SQLite、WhiteNoise、安全 Cookie 設定
│   └── urls.py                 # 前台、API、行為分析與 Admin 路由表
├── games/                      # 核心應用
│   ├── models.py               # Game, Profile, UIEvent, Feedback
│   ├── views.py                # Shell 視圖、分級權限檢查、iframe 安全載入、認證 API
│   ├── analytics.py            # /api/events/、/api/feedback/ 與 /admin/dashboard/
│   ├── analytics_queries.py    # 零 SQL 共用 ORM 聚合、KPI、漏斗與脫敏脈絡快照
│   ├── agent_tools.py          # 雙層級 Agent 唯讀工具介面與視圖範圍鎖定
│   ├── ai_gateway.py           # 零依賴 Gemini SSE Gateway 與離線規則降級引擎
│   ├── admin_agent_views.py    # 後台 Agent API（nav JSON 與 analyze SSE）
│   ├── admin.py                # 視覺強化版 Game/Profile 管理與唯讀 UIEvent/Feedback
│   ├── tests.py                # 28 個自動化單元測試（核心功能、行為分析、安全強化與 Agent）
│   └── management/commands/
│       └── seed_games.py       # 冪等寫入 5 款範例遊戲資料
├── games_assets/               # 獨立 HTML5 遊戲檔（2048, ice_and_fire, rolling_ball）
├── static/                     # main.js, tracker.js, feedback.js, admin_shell.*, dashboard.*, style.css
├── templates/                  # index.html 與 admin/ (base_site.html, index.html, login.html, change_list.html, dashboard.html)
├── build.sh                    # Render 建置腳本（install, collectstatic, migrate, seed_games）
├── ARCHITECTURE.md             # 完整系統架構、Workflows、Dataflow 與技術債分析
├── AGENTS.md                   # AI 開發代理工作指南與系統不變量
└── DEBUG_LOG.md                # 實測除錯紀錄與 UX 修正日誌
```

> 欲深入了解架構圖（Mermaid）、端到端資料流與設計細節，請參閱 [ARCHITECTURE.md](ARCHITECTURE.md)；開發規範請參閱 [AGENTS.md](AGENTS.md)；實測與 UX 修正紀錄請見 [DEBUG_LOG.md](DEBUG_LOG.md)。

---

## 路由與 API 一覽

| 類別 | 路徑 | 說明 |
| :--- | :--- | :--- |
| **前台頁面** | `GET /` | 首頁與遊戲列表 |
| | `GET /games/<pk>/` | 遊戲詳情與視覺化操作說明頁 |
| | `GET /games/<pk>/play/` | 沉浸式遊玩／展示頁（含 `12+`/`18+` 權限檢查） |
| | `GET /games/<pk>/frame/` | 同源遊戲 HTML5 載入端點（含權限與白名單檢查） |
| **業務 API** | `GET /api/games/` | 支援 `?q=`、`?category=`、`?sort=age` 後端查詢（目前前台由記憶體篩選） |
| | `GET /api/games/<pk>/access/` | 查詢當前使用者是否符合該遊戲分級權限 |
| | `POST /api/auth/register/` | 會員註冊（含出生日期、Email 與密碼強度驗證） |
| | `POST /api/auth/login/` | 會員登入（建立 Django Session） |
| | `POST /api/auth/logout/` | 會員登出 |
| **遙測與回饋** | `POST /api/events/` | 接收 `UIEvent`（欄位白名單過濾與 `event_id` 冪等去重） |
| | `POST /api/feedback/` | 接收網站使用回饋（`like` / `dislike` 與 1–2000 字意見） |
| **管理後台** | `GET /admin/` | 2合1 統一殼層 Django Admin 管理後台 |
| | `GET /admin/dashboard/` | L2 左右互換行為統計工作台與 AI 介面分析副駕駛（限 staff） |
| | `GET /admin/dashboard/export/feedback/` | 匯出全量去識別化回饋 CSV（限具 `view_feedback` 權限） |
| | `POST /admin/api/agent/nav/` | Top Bar Agent 1 全域快速導覽 API（限 staff） |
| | `POST /admin/api/agent/analyze/` | 右側 Agent 2 範圍鎖定介面分析 SSE／JSON API（限 staff） |

---

## 本機開發與啟動（Windows PowerShell）

本機開發預設使用 SQLite（`db.sqlite3`），可安全驗證功能與執行測試而不影響遠端正式資料。

```powershell
# 1. 建立並啟用虛擬環境、安裝相依套件
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. 檢查設定、建立資料庫遷移與預設遊戲資料
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_games

# 3. 建立管理員帳號並啟動開發伺服器
.\.venv\Scripts\python.exe manage.py createsuperuser
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

啟動後可造訪：
* 前台首頁：`http://127.0.0.1:8000/`
* Django Admin：`http://127.0.0.1:8000/admin/`
* 行為統計 Dashboard：`http://127.0.0.1:8000/admin/dashboard/`

### 執行自動化測試

> ⚠️ **注意**：請確認 `.env` 未指向正式 Neon PostgreSQL（或先使用本機 SQLite），再執行測試以免操作到雲端資料庫。

```powershell
.\.venv\Scripts\python.exe manage.py test
```

---

## 正式資料庫與雲端部署（Neon + Render）

### 1. 環境變數設定（`.env`）
複製 `.env.example` 為 `.env`（**嚴禁將 `.env` 提交至 Git 或外洩連線字串與金鑰**）：
* `DEBUG=false`（正式環境務必關閉；未設定時若偵測到 `RENDER` 環境變數會自動設為 `false`）
* `SECRET_KEY=<隨機產生的安全長字串>`（非 `DEBUG` 模式下不可沿用預設值）
* `DATABASE_URL=postgresql://USER:PASSWORD@HOST/DB?sslmode=require`（由 Neon Console 取得）
* `ALLOWED_HOSTS=<正式網域>`（Render 環境會自動納入 `RENDER_EXTERNAL_HOSTNAME`）
* *(選填)* `GEMINI_API_KEY=<Google AI Studio 金鑰>` 與 `GEMINI_DEFAULT_MODEL=gemini-4-hydrogen`（未設定仍可正常使用所有後台功能與離線規則模式，亦支援後台介面即時選填個人金鑰）

若將資料庫切換至 Neon，需重新於該環境執行遷移、種子資料與建立管理員（原 SQLite 帳號不會自動遷移）：
```powershell
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_games
.\.venv\Scripts\python.exe manage.py createsuperuser
```

### 2. Render 部署設定
* **Runtime**：Python（`python-3.12.9`）
* **Build Command**：`bash build.sh`（依序執行 `pip install`、`collectstatic`、`migrate` 與冪等 `seed_games`）
* **Start Command**：`gunicorn config.wsgi:application`（若正式環境頻繁使用 Gemini SSE 長串流分析，建議調整為 `gunicorn config.wsgi:application --worker-class gthread --workers 2 --threads 4 --timeout 45` 以避免同步 Worker 阻塞）

---

## 行為追蹤與統計口徑說明

* **測試階段區分**：日常開發與功能驗證請選擇 `self_test`（建議於本機 SQLite 執行）；正式線上同儕互訪請選擇 `peer_test`，避免自測數據混入正式同儕分析。
* **事件計數與工作階段**：儀表板的「總事件數」與「工作階段數（`session_id`）」不等同於不重複真人使用者數；重新開啟分頁或重新啟動測試會產生新的 `session_id`。
* **可見時間口徑**：`page_duration` 記錄的是每個可見區段（`visible_ms`）的平均秒數，不等於完整造訪時長或滿意度，應搭配按讚／倒讚回饋與文字意見判讀。
* **回饋篩選限制**：`Feedback` 資料表未包含 `test_phase` 欄位，因此在 Dashboard 切換測試階段時，僅行為事件與前四張圖表會依階段過濾，回饋區塊一律顯示全部紀錄。
