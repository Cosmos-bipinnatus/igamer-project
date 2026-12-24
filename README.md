# 遊戲天堂 i-Gamer（Django 全端遊戲平台與行為分析系統）

本專案為「遊戲天堂 i-Gamer」的 Django 5.2 全端重構與使用者行為分析系統（暗色遊戲平台響應式介面、真實會員與分級權限防護、HTML5 遊戲沙盒、預設背景行為事件追蹤與管理後台統計 Dashboard）。

---

## 核心功能

### 1. 遊戲探索與互動體驗
* **即時搜尋與智慧聯想**：支援遊戲中英文名稱與標籤搜尋，同步顯示聯想下拉選單（`#searchDropdown`，最多顯示前 8 筆並支援捲動上限），並提供單一自訂清除鈕與跨欄空狀態重置。
* **分類與排序篩選**：支援側邊欄分類（全部、休閒趣味、雙人同樂、動腦益智、射擊遊戲）、熱門標籤快速檢索，以及依評分或分級年齡排序（平手鍵前後端一致）。
* **視覺化操作指南與展示區分**：詳情頁依 `controls_type`（`DUAL_KEYBOARD`、`PUZZLE_SLIDE`、`SINGLE_WASD`）繪製鍵盤操作提示；目前目錄共收錄 **14 款遊戲（12 款可玩 HTML5：3 原生 + 4 MIT 開源改寫 + 5 AI 原創；2 款展示頁）**，已實作的 HTML5 遊戲透過 `sandbox="allow-scripts"` 隔離內嵌遊玩、支援重新開始與全螢幕，未開放遊玩的遊戲則明確標示「展示頁・尚未開放遊玩」。

### 2. 會員認證與三層分級安全防護
* **Django Session + CSRF 認證**：取代前端模擬登入，使用真實密碼強度驗證（至少 8 碼、不可過於常見或純數字）、出生日期檢核與 `HttpOnly` / `Secure` Cookie 防護。
* **三層年齡分級防線（`12+` / `18+`）**：
  1. **前端分流引導**（`#ratingDialog`）：訪客直接引導至登入／註冊彈窗；未達齡會員停用啟動按鈕；合格會員顯示綠色年齡驗證通過狀態。
  2. **API 預檢**：跳轉前先驗證 `GET /api/games/<pk>/access/`。
  3. **伺服器硬攔截、五重白名單與沙盒隔離**：`/games/<pk>/play/` 與 `/games/<pk>/frame/` 再次檢核權限，`ALLOWED_GAME_FILES` 由版控 [games_assets/catalog.json](games_assets/catalog.json) 經 [games/catalog.py](games/catalog.py) 五重安全驗證建立，並搭配 `@xframe_options_sameorigin`、`_GAME_FRAME_CSP` 與 `<iframe sandbox="allow-scripts">` 徹底隔離遊戲執行環境。

### 3. 背景行為追蹤與意見回饋
* **預設背景追蹤器（`UITracker`）**：進站即自動啟用並寫入資料庫 `UIEvent`，一般訪客與會員自動歸類為 `live`（一般使用），登入員工（`is_staff`）自動標記為 `self_test`（功能驗證），避免自測數據污染一般流量；前台已移除作業用測試面板，僅於頁尾顯示低調的匿名統計隱私聲明（並保留 Console 除錯 API）。狀態以輕量 `pending` 佇列保存於分頁 `sessionStorage`（`igamer-tracker-v3`，上限 200 筆）並支援離線重試與防阻塞丟棄。
* **隱私零落盤設計**：不記錄帳號、密碼、Email 或完整搜尋關鍵字（搜尋僅記錄 `keyword_length` 與 `result_count`，並設 500ms 防抖）；可見停留時間 `page_duration` 會排除切換分頁或最小化的背景時段。
* **網站使用回饋**：任何頁面頁尾皆可透過精緻回饋卡提交「體驗不錯／需要改善」與 1–2000 字具體意見（附即時字數統計）至 `POST /api/feedback/`，並自動帶入當前追蹤階段。

### 4. 統一管理後台、全寬統計工作台與浮動 AI 助手
* **統一 Top Bar 殼層與最小權限 RBAC（無 Left Bar）**：覆寫 [templates/admin/base_site.html](templates/admin/base_site.html)，`/admin/` 依嚴格最小權限 `resolve_staff_landing_url` `302` 導向已授權首頁（具 `games.view_analytics` / `view_uievent` / `view_feedback` 者導向 `/admin/dashboard/`；純遊戲管理員導向 `/admin/games/game/` 且存取 `/admin/dashboard/` 回傳 `403`；零權限 staff 回傳 `403`；未登入導向 `/admin/login/`）。頂部導覽列提供 **5 個依員工權限動態顯示的一級分頁**（`📊 營運分析`、`🕹️ 遊戲管理`、`👥 會員與帳號`、`🧾 行為事件`、`📝 文字回饋`），支援深色／淺色／自動主題（`--ig-topbar-*`）與另開新分頁的「前台 ↗」連結。
* **一致化 ModelAdmin 與單列下拉篩選**：`Game`（表單內建動態白名單 `game_file` 下拉選單）、`AdminActionProposal`、`Profile`、`User`、`UIEvent`、`Feedback` 共用統一 `.ig-module-header`、`遊戲管理`（`遊戲目錄清單` ↔ `AI 變更稽核紀錄`）與 `Profile`/`User` 二級 Sub-tabs，以及 `新增` 標頭膠囊鈕（修正 Django 負邊距跑版）；`Game`、`AdminActionProposal`、`UIEvent`、`Feedback` 將右側 `#changelist-filter` 攤平至搜尋欄右側中文下拉選單，並維持與工作台快照的雙向快捷連結。
* **100% 全寬數據工作台（`/admin/dashboard/`）**：依細粒度權限（`can_view_event_analytics` 與 `view_feedback`／`view_uievent` 分離）動態渲染與遮蔽未授權指標，提供免 SQL 時間（全部／今天／近 7 天／近 30 天）與階段篩選（全部／一般使用／同儕測試／功能驗證）、6 張 KPI 指標卡、6 張預設圖表（每日事件與工作階段趨勢、**核心任務轉換漏斗**、事件類型排行、頁面熱度、停留時間含中位數、回饋統計）＋ 3 組脫敏脈絡快照（遊戲健康度含狀態／分類篩選與固定表頭排序、去識別化事件樣本、文字回饋審閱），以及一鍵複製摘要 JSON／下載 UTF-8 BOM CSV；若 Chart.js CDN 失效則自動展開全部 `table.chart-table`。
* **右下角浮動／分割 AI 助手（`#igAiFab` + `#igAiWidget`）**：
  * **兩種版面模式**：平時收合為右下角浮動視窗（`410×600px`），桌機 `>= 1121px` 點擊 `⤢` 切換為「左主畫面｜右 `440px` AI 對話」分割檢視；支援 **`Ctrl+K`** 開啟聚焦與 **`Esc`** 兩段式關閉。
  * **單一統一入口雙速混合 Router（`POST /admin/api/agent/chat/`）**：整合 Fast-Path 站內導覽（`/go` 與純導覽詞）、Dashboard 純聚合圖表與單一遊戲編輯頁單輪 Context Prefetch、SSE 串流＋骨架屏＋證據卡，以及 Per-User 1／Global 4 併發保護（`StreamConcurrencyLimiter(4, 1)`）；在遊戲清單／編輯頁開放零個資沙盒合約診斷（`inspect_game_health`），並以 Taint Isolation 與單次隨機 Nonce Spotlighting 隔離不可信文字回饋。
  * **受控遊戲變更提案與雙軌稽核**：具 `change_game` 權限之管理員可在遊戲頁請 AI 透過乾跑工具建立待確認提案（`AdminActionProposal`，TTL 5 分鐘），由前端以純 DOM 差異確認卡呈現；實際寫入須由原提案管理員手動點擊呼叫獨立端點 `POST /admin/api/agent/proposals/<id>/commit/`（或 `reject/`），經即時二次驗權、樂觀鎖 `base_hash` 與 `full_clean()` 後更新 `Game`，並雙軌寫入唯讀 `AdminActionProposal` 與 Django `LogEntry`。
  * **獨立懸浮彈窗與近期 5 筆對話**：歷史紀錄（`🕒`，依帳號與 `context_key` 隔離存於 `sessionStorage`，最多 5 筆、支援回放／單刪／清空）與選填 Gemini API Key 設定（`⚙`，後端鎖定單一驗證模型）皆為獨立置中懸浮彈窗（`.ig-ai-float-modal`），**登出自動清除金鑰與所有對話紀錄**。
  * **安全排版**：AI 提示詞禁止輸出 LaTeX（改用 Unicode 符號），前端以零 `innerHTML` 的純 DOM `renderSafeMarkdown()` 與差異確認卡渲染輸出。
* **唯讀稽核保護**：`UIEvent`、`Feedback` 與 `AdminActionProposal` 在 Django Admin 中全面繼承 `ReadOnlyAdmin`，禁止新增、修改與刪除，確保測試與變更稽核紀錄完整性。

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
│   ├── models.py               # Game, Profile, UIEvent, Feedback, AdminActionProposal
│   ├── constants.py            # RATING_PRESETS SSOT、動態白名單載入、分類、操作方式與漸層驗證
│   ├── catalog.py              # catalog.json 五重安全檢核、HTML5 合約靜態檢查與開源授權同步
│   ├── views.py                # Shell 視圖、分級權限檢查、iframe 安全載入、認證 API
│   ├── analytics.py            # /api/events/、/api/feedback/、RBAC /admin/ 轉址與 /admin/dashboard/
│   ├── analytics_queries.py    # 零 SQL 共用 ORM 聚合、CanonicalViewFact 快取、PII 遮罩與 Spotlighting
│   ├── agent_policy.py         # 集中式三角色 RBAC 權限矩陣、ScopePolicy、Taint Isolation 與安全導覽白名單
│   ├── game_proposals.py       # 受控 Game 乾跑提案、樂觀鎖 commit/reject 狀態機與雙軌稽核
│   ├── agent_tools.py          # 依 ScopePolicy 動態掛載之 Agent 工具集（導覽、圖表、沙盒健康度、變更提案）
│   ├── ai_gateway.py           # 雙速混合 Router、零依賴 Gemini SSE Gateway 與離線規則降級引擎
│   ├── admin_agent_views.py    # 統一後台 Agent API（chat SSE/JSON 與 proposals commit/reject）
│   ├── admin.py                # 視覺強化版 Game(動態下拉)/Profile 管理與唯讀 UIEvent/Feedback/AdminActionProposal
│   ├── templatetags/
│   │   └── ig_admin_tags.py    # 中文下拉篩選 inline_filter_dropdowns 與安全 AI 設定旗標
│   └── management/commands/
│       ├── seed_games.py       # 自 catalog.json 兩階段無衝突冪等同步遊戲資料
│       ├── scaffold_game.py    # 一鍵產出合規 HTML5 遊戲骨架或匯入開源單檔
│       └── validate_games.py   # 批次驗證 catalog.json、白名單安全、授權與遊戲合約
├── tests/                      # 分層自動化測試（static_guards / backend 251 / js 12 / e2e 20，詳見 TESTING.md）
├── scripts/
│   └── check.ps1               # 統一品質檢查入口（-Level quick | full | e2e，含安全模組覆蓋率 >= 90%）
├── games_assets/               # 12 款可玩 HTML5 遊戲（3 原生 + 4 MIT 開源 + 5 AI 原創）+ catalog.json + GAME_CONTRACT.md + THIRD_PARTY_NOTICES.md
├── static/                     # main.js, tracker.js, feedback.js, admin_shell.*, dashboard.*, style.css
├── templates/                  # index.html 與 admin/ (base_site, login, change_list, change_form, dashboard, includes/ig_ai_widget)
├── build.sh                    # Render 建置腳本（install, collectstatic, migrate, seed_games）
├── ARCHITECTURE.md             # 完整系統架構、Workflows、Dataflow 與技術債分析
├── AGENTS.md                   # AI 開發代理工作指南與系統不變量
├── TESTING.md                  # 測試體系分層架構、執行指令、資料庫防護與開發守則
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
| **管理後台** | `GET /admin/` | 依最小權限 RBAC `302` 導向已授權首頁（`/admin/dashboard/` 或 `/admin/games/game/` 等；零權限 `403`；未登入導向 `/admin/login/`） |
| | `GET /admin/dashboard/` | 100% 全寬行為統計工作台（限具 `view_analytics`/`view_uievent`/`view_feedback` 之 staff，依權限分層遮蔽） |
| | `GET /admin/dashboard/export/feedback/` | 匯出全量去識別化回饋 CSV（限具 `view_feedback` 權限） |
| | `POST /admin/api/agent/chat/` | 統一後台 AI 助手雙速混合 Router（SSE / JSON，含 Fast-Path 導覽、Prefetch、RBAC 與 Taint Isolation） |
| | `POST /admin/api/agent/proposals/<id>/commit/` | 人工確認套用 AI 遊戲變更提案（限原提案者 + 即時 `change_game` + TTL + OCC `base_hash` + 雙軌稽核） |
| | `POST /admin/api/agent/proposals/<id>/reject/` | 人工取消待確認之 AI 遊戲變更提案（限原提案者 + 檢查 TTL） |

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

### 執行自動化測試與品質檢查

> ⚠️ **注意**：`pytest.ini` 與 `scripts/check.ps1` 皆強制鎖定記憶體 SQLite（`config.settings_test`）並封鎖對外網路，不會影響 `.env` 中的正式 Neon PostgreSQL。完整說明請參閱 [TESTING.md](TESTING.md)。

```powershell
# 安裝開發測試相依（僅需一次）
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m playwright install chromium
npm install

# 執行分層檢查
.\scripts\check.ps1 -Level quick   # 快速回歸（ruff + node --check + 快速後端／靜態測試 + JS 單元）
.\scripts\check.ps1 -Level full    # 完整檢查（含 validate_games --strict、覆蓋率報告與四大安全模組 >= 90%）
.\scripts\check.ps1 -Level e2e     # Playwright 瀏覽器 E2E 與 12 款 HTML5 遊戲執行期檢查
```

### 標準化新增與匯入 HTML5 小遊戲（AI 產出 & 開源改寫）

本專案採用「唯讀 Git 版控 [games_assets/catalog.json](games_assets/catalog.json) ＋ 啟動期五重安全驗證」，新增遊戲無須修改 Python 程式碼或新增資料庫 Migration，完整規範請參閱 [games_assets/GAME_CONTRACT.md](games_assets/GAME_CONTRACT.md) 與 [games_assets/THIRD_PARTY_NOTICES.md](games_assets/THIRD_PARTY_NOTICES.md)：

```powershell
# 1. 建立 AI 產出骨架（或加上 --origin open_source_adapted --license MIT --source-url https://... --author "..." --import-html <檔案> 匯入開源遊戲）
$env:DATABASE_URL='sqlite:///:memory:'
.\.venv\Scripts\python.exe manage.py scaffold_game --slug my_game --title "我的小遊戲" --category "休閒趣味" --controls SINGLE_WASD

# 2. 靜態合約、授權與安全閘門驗證
$env:DATABASE_URL='sqlite:///:memory:'
.\.venv\Scripts\python.exe manage.py validate_games --strict

# 3. 冪等同步至本機 SQLite（部署至 Render 時 build.sh 會自動執行）
.\.venv\Scripts\python.exe manage.py seed_games
```

---

## 正式資料庫與雲端部署（Neon + Render）

### 1. 環境變數設定（`.env`）
複製 `.env.example` 為 `.env`（**嚴禁將 `.env` 提交至 Git 或外洩連線字串與金鑰**）：
* `DEBUG=false`（正式環境務必關閉；未設定時若偵測到 `RENDER` 環境變數會自動設為 `false`）
* `SECRET_KEY=<隨機產生的安全長字串>`（非 `DEBUG` 模式下不可沿用預設值）
* `DATABASE_URL=postgresql://USER:PASSWORD@HOST/DB?sslmode=require`（由 Neon Console 取得）
* `ALLOWED_HOSTS=<正式網域>`（Render 環境會自動納入 `RENDER_EXTERNAL_HOSTNAME`）
* *(選填)* `GEMINI_API_KEY=<Google AI Studio 金鑰>`（後端鎖定單一驗證穩定模型 `gemini-3.5-flash-lite`；未設定仍可正常使用所有後台功能與離線規則模式，亦支援後台設定彈窗即時選填個人金鑰）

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

* **階段區分（`live` / `peer_test` / `self_test`）**：一般訪客與會員操作預設自動標記為 `live`（一般使用）；員工帳號登入前台操作自動標記為 `self_test`（功能驗證）；既有歷史同儕測試資料保留於 `peer_test`（同儕測試），可於後台分析工作台與唯讀清單中各自獨立篩選檢視。
* **事件計數與工作階段**：儀表板的「總事件數」與「工作階段數（`session_id`）」不等同於不重複真人使用者數；重新開啟分頁或重新啟動測試會產生新的 `session_id`。
* **可見時間口徑**：`page_duration` 記錄的是每個可見區段（`visible_ms`）的平均秒數，不等於完整造訪時長或滿意度，應搭配按讚／倒讚回饋與文字意見判讀。
* **回饋篩選限制**：`Feedback` 資料表已支援 `test_phase` 與 `game_id` 欄位；Dashboard 切換測試階段時會同步套用至行為事件與已標記階段之回饋（早期未標記階段之舊回饋僅於「全部階段」顯示）。
