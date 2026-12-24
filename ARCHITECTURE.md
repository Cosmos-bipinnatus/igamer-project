# i-Gamer 遊戲天堂 — 專案架構、Workflows 與 Dataflow 分析

本文件整理 `igamer-project`（遊戲天堂 i-Gamer）的整體系統架構、核心業務與運作流程（Workflows）、資料流與安全邊界（Dataflow），以及現階段設計亮點與技術債觀察。

---

## 一、專案整體架構 (System Architecture)

本專案是一個**以 Django 5.2 為核心的單體式全端應用（Monolithic Full-Stack Web App）**。前台採用 **「伺服器路由 + 單一模板殼層（Single-Template Shell）+ 原生 JS 客戶端水合（Client-Side Hydration）」** 的混合模式，搭配同源 `<iframe>` 載入獨立 HTML5 遊戲；後台則結合 Django Admin 與客製化使用者行為分析儀表板。

### 1. 技術堆疊與部署拓撲

| 層級 | 技術 / 元件 | 說明 |
| :--- | :--- | :--- |
| **Web 框架** | Django 5.2 (`config/`, `games/`) | 負責 URL 路由、ORM、Session 認證、CSRF 防護、年齡分級檢核、REST-like JSON API 與 Admin 後台 |
| **資料庫** | SQLite（本機預設）/ Neon PostgreSQL（正式環境） | 透過 [config/settings.py](config/settings.py) 的 `dj_database_url` 依 `DATABASE_URL` 自動切換 |
| **靜態檔案** | WhiteNoise (`CompressedManifestStaticFilesStorage`) | 正式環境（`DEBUG=false`）由 WSGI 層直接提供壓縮與雜湊化靜態檔 |
| **應用伺服器** | Gunicorn (`config.wsgi:application`) | 部署於 Render，Runtime 為 `python-3.12.9`（[runtime.txt](runtime.txt)），建置腳本見 [build.sh](build.sh) |
| **前台介面** | 原生 HTML5 (`<dialog>`) + CSS3 + Vanilla JS | 無前端建置工具或框架，由 [templates/index.html](templates/index.html) 承載首頁、詳情與遊玩三大視圖 |
| **內嵌遊戲** | 獨立 HTML5 Canvas / DOM 遊戲檔 (`games_assets/` + `catalog.json`) | 經 `games/catalog.py` 五重安全驗證建立白名單，透過受伺服器保護的 `<iframe id="gameIframe" sandbox="allow-scripts">` 與 `_GAME_FRAME_CSP` 載入，與主站狀態完全解耦 |
| **後台視覺化與 Agent** | Chart.js 4.4.8 (CDN) + 原生 HTML Table 降級 + 零依賴 Gemini SSE / 離線規則 Agent | 見 [templates/admin/base_site.html](templates/admin/base_site.html)、[templates/admin/dashboard.html](templates/admin/dashboard.html)、[static/admin_shell.js](static/admin_shell.js) 與 [static/dashboard.js](static/dashboard.js) |

### 2. 系統架構圖

```mermaid
flowchart TB
    subgraph Client["瀏覽器端 (Client)"]
        UI["前台單頁殼層<br/>templates/index.html + main.js"]
        Iframe["遊戲沙盒 iframe (sandbox=allow-scripts)<br/>2048 / ice_and_fire / rolling_ball 等"]
        Tracker["行為追蹤模組<br/>static/tracker.js (UITracker)"]
        FeedbackJS["回饋模組<br/>static/feedback.js"]
        SS[("sessionStorage<br/>igamer-tracker-v3")]
        LS[("safeStorage<br/>try/catch 記憶體降級")]
        AdminUI["2合1 後台工作台<br/>base_site + dashboard.html + admin_shell.js + dashboard.js"]
    end

    subgraph Server["Django 應用層 (config/ + games/)"]
        MW["Middleware 鏈<br/>Security → WhiteNoise → Session → CSRF → Auth → XFrameOptions"]
        URLs["URL 路由器<br/>config/urls.py"]
        Views["核心業務視圖<br/>games/views.py"]
        Analytics["行為分析與回饋視圖<br/>games/analytics.py"]
        AgentGW["AI Gateway & 唯讀工具<br/>ai_gateway.py + agent_tools.py"]
        Admin["Django Admin<br/>games/admin.py"]
        Assets["HTML5 遊戲靜態資源<br/>games_assets/*.html"]
    end

    subgraph External["選填外部服務"]
        Gemini["Google Gemini REST API<br/>(streamGenerateContent?alt=sse)"]
    end

    subgraph Storage["資料持久層"]
        DB[("SQLite / Neon PostgreSQL<br/>User, Profile, Game, UIEvent, Feedback, AdminActionProposal")]
    end

    UI -->|GET /, /games/id/, /play/| MW
    UI -->|GET /api/games/id/access/<br/>POST /api/auth/*| MW
    Iframe -->|GET /games/id/frame/| MW
    Tracker <--> SS
    Tracker -->|"POST /api/events/ (keepalive)"| MW
    FeedbackJS -->|POST /api/feedback/| MW
    AdminUI -->|GET /admin/dashboard/<br/>POST /admin/api/agent/*| MW
    Iframe -.-> LS

    MW --> URLs
    URLs --> Views
    URLs --> Analytics
    URLs --> AgentGW
    URLs --> Admin

    Views --> DB
    Views -->|白名單讀檔| Assets
    Analytics --> DB
    AgentGW -->|唯讀 ORM 查完即關| DB
    AgentGW -.->|"選填 Key (x-goog-api-key)"| Gemini
    Admin --> DB
```

### 3. 目錄與模組職責

* **專案設定與路由 (`config/`)**
  * [config/settings.py](config/settings.py)：讀取 `.env`、切換 `DEBUG`（Render 環境預設 `false`）、強制正式環境檢查 `SECRET_KEY`、設定 WhiteNoise、`dj_database_url`、Django 密碼驗證器、`Asia/Taipei` 時區，以及正式環境的 `SESSION_COOKIE_SECURE` / `CSRF_COOKIE_SECURE`。
  * [config/urls.py](config/urls.py)：定義 18 條路由，涵蓋頁面視圖、遊戲查詢與權限 API、會員認證 API、行為事件與回饋 API、`/admin/` 依權限轉址、Django Admin、統計 Dashboard、統一後台 Agent Router (`POST /admin/api/agent/chat/`) 與受控提案確認端點 (`commit`/`reject`)。
* **後端核心應用 (`games/`)**
  * [games/models.py](games/models.py)：定義 `Game`（含 `view_analytics` 權限與 `clean()` 驗證）、`Profile`、`UIEvent`、`Feedback` 與 `AdminActionProposal`（AI 受控變更提案與唯讀稽核）五個資料模型。
  * [games/views.py](games/views.py)：實作 Shell 頁面水合 `shell()`、三層分級檢查 `allowed()`、同源遊戲框架 `game_frame()`、遊戲篩選 API `api_games()`、認證 API 與共用 `parse_json_or_error()`。
  * [games/analytics.py](games/analytics.py)：實作行為事件接收與欄位白名單驗證 `receive_event()`、回饋接收 `receive_feedback()`、依權限導向的 `admin_index_redirect()` 與 `dashboard()`。
  * [games/analytics_queries.py](games/analytics_queries.py)：實作零 SQL 共用 ORM 聚合、指紋快取 `build_view_fact()`（`CanonicalViewFact`）、PII 遮罩（`mask_pii()`）與單次隨機 Nonce Spotlighting。
  * [games/agent_policy.py](games/agent_policy.py)：集中式三角色 RBAC 授權矩陣、`can_view_event_analytics()`、`can_access_analytics()`、`ScopePolicy` 頁面範圍／Taint Isolation 守衛與安全導覽白名單。
  * [games/game_proposals.py](games/game_proposals.py)：受控 `Game` 欄位白名單乾跑提案、樂觀鎖 `base_hash` 檢查、5 分鐘 TTL、`commit`/`reject` 狀態機與 Django `LogEntry` 雙軌寫入。
  * [games/agent_tools.py](games/agent_tools.py)：依 `ScopePolicy` 動態掛載之 Agent 工具集（導覽、動態遊戲捷徑、圖表／快照、零個資沙盒健康度診斷、`propose_game_update`）。
  * [games/ai_gateway.py](games/ai_gateway.py)：雙速混合 Router（Fast-Path Nav + 純聚合圖表單輪 Context Prefetch）、零依賴 Google Gemini SSE Function Calling 迴圈（保留 `thoughtSignature`、20 秒牆鐘預算、`StreamConcurrencyLimiter(4, 1)`）與共用 `CanonicalViewFact` 的 `LocalRuleAgentProvider`。
  * [games/admin_agent_views.py](games/admin_agent_views.py)：提供 `@staff_api_required` 防護的統一 `POST /admin/api/agent/chat/`（SSE / JSON 雙模式）與人工確認端點 `proposals/<id>/commit/`、`reject/`。
  * [games/catalog.py](games/catalog.py)：讀取版控 [games_assets/catalog.json](games_assets/catalog.json) 執行五重安全驗證（檔名正則、symlink、canonical 目錄邊界、512 KB/UTF-8、host 隔離）以建立不可變 `ALLOWED_GAME_FILES`，並提供 HTML5 遊戲合約靜態檢查與第三方開源授權清冊同步。
  * [games/admin.py](games/admin.py)：`Game`（`GameAdminForm` 動態白名單 `game_file` 下拉選單）與 `Profile` 開放完整後台管理；`UIEvent`、`Feedback` 與 `AdminActionProposal` 繼承 `ReadOnlyAdmin`，全面停用新增、修改、刪除權限以確保稽核數據不被篡改。
  * [games/management/commands/seed_games.py](games/management/commands/seed_games.py)：讀取 `games_assets/catalog.json` 執行兩階段無衝突冪等同步（相容既有 `legacy_pk=1..5` 與 Neon 線上後台編輯，不會覆蓋或撞號）。
  * [games/management/commands/scaffold_game.py](games/management/commands/scaffold_game.py) 與 [games/management/commands/validate_games.py](games/management/commands/validate_games.py)：提供 AI 批次產出暗色合規 HTML5 遊戲骨架、開源單檔（MIT / Apache-2.0 / CC0）改寫匯入與 `--strict` 合約驗證工具鏈。
  * [games/tests.py](games/tests.py)：包含期中核心功能測試（`SiteTests`）、遙測／回饋／Dashboard 測試（`AnalyticsTests`）、統一後台與 Agent 測試（`AdminAgentAndShellTests`）、安全強化測試（`BatchBHardeningTests`）、目錄與遊戲合約測試（`GameCatalogAndContractTests`）、三角色 RBAC／統一 Router／受控提案稽核與多輪回歸測試（`AdminAIRbacRouterAndProposalTests`），以及前台改版與 `live`／員工 `self_test` 追蹤測試（`FrontendRedesignAndLiveTrackerTests`），共 43 個測試案例。
* **前台模板與腳本 (`templates/`, `static/`)**
  * [templates/index.html](templates/index.html)：單一頁面殼層，承載 `#homeView`、`#detailView`、`#playView`、頁尾意見回饋區 `#feedbackPanel` 與匿名統計隱私聲明，以及 `#authDialog`、`#ratingDialog` 兩個 HTML5 `<dialog>` 彈窗；透過 `json_script` 注入 `games-data`、`viewer-data`（含 `is_staff`）與 `IGAMER_TRACK_PHASE`。
  * [static/main.js](static/main.js)：主業務邏輯（客戶端搜尋/分類/排序/聯想下拉與鍵盤無障礙、詳情頁鍵盤指南、分級彈窗分流、iframe 劇院控制、會員認證連動 `UITracker.switchPhase()` 與 CSRF 封裝 `postJson`）。
  * [static/tracker.js](static/tracker.js)：自包含 IIFE 模組，暴露全域 `window.UITracker`，預設背景自動啟用（`igamer-tracker-v3` 輕量 `pending` 佇列上限 200 筆），依 `IGAMER_TRACK_PHASE` 區分一般流量 `live` 與員工自測 `self_test`，支援可見停留時間分段計算、防阻塞離線重試佇列與 Console 除錯 API。
  * [static/feedback.js](static/feedback.js)：處理 `#siteFeedbackForm` 驗證、即時字數計算、評價膠囊高亮、提交 `/api/feedback/`（自動帶入當前 `test_phase`）與相關追蹤埋點（依賴 `main.js` 的 `postJson` 與 `tracker.js` 的 `UITracker`）。
  * [templates/admin/base_site.html](templates/admin/base_site.html)、[templates/admin/includes/ig_ai_widget.html](templates/admin/includes/ig_ai_widget.html)、[templates/admin/login.html](templates/admin/login.html)、[templates/admin/change_list.html](templates/admin/change_list.html)、[templates/admin/change_form.html](templates/admin/change_form.html)、[templates/admin/dashboard.html](templates/admin/dashboard.html)、[games/templatetags/ig_admin_tags.py](games/templatetags/ig_admin_tags.py)、[static/admin_shell.css](static/admin_shell.css)、[static/admin_shell.js](static/admin_shell.js)、[static/dashboard.css](static/dashboard.css)、[static/dashboard.js](static/dashboard.js)：構成統一無側欄後台殼層（5 分頁 Top Bar、亮暗主題變數、單列下拉篩選、標頭新增鈕）、100% 全寬分析工作台（6 張 Chart.js 圖表與全數值表降級），以及右下角浮動／右靠分割 AI 助手（獨立懸浮歷史／設定彈窗、近期 5 筆對話與純 DOM 安全 Markdown）。
* **內嵌 HTML5 遊戲資源與規格 (`games_assets/`)**
  * [games_assets/catalog.json](games_assets/catalog.json)、[games_assets/GAME_CONTRACT.md](games_assets/GAME_CONTRACT.md)、[games_assets/THIRD_PARTY_NOTICES.md](games_assets/THIRD_PARTY_NOTICES.md)：遊戲目錄單一真相來源、標準化開發與 AI／開源匯入合約、第三方開源授權清冊。
  * 目錄共收錄 **14 款遊戲（12 款可玩 HTML5 + 2 款僅預覽）**：
    * 原生可玩（3 款）：[games_assets/2048.html](games_assets/2048.html)、[games_assets/ice_and_fire.html](games_assets/ice_and_fire.html)、[games_assets/rolling_ball.html](games_assets/rolling_ball.html)
    * MIT 開源改寫（4 款）：[games_assets/oss_snake.html](games_assets/oss_snake.html)、[games_assets/oss_tetris.html](games_assets/oss_tetris.html)、[games_assets/oss_minesweeper.html](games_assets/oss_minesweeper.html)、[games_assets/oss_asteroids.html](games_assets/oss_asteroids.html)
    * AI 原創生成（5 款）：[games_assets/ai_neon_shooter.html](games_assets/ai_neon_shooter.html)、[games_assets/ai_tactical_range.html](games_assets/ai_tactical_range.html)、[games_assets/ai_memory_matrix.html](games_assets/ai_memory_matrix.html)、[games_assets/ai_dual_pong.html](games_assets/ai_dual_pong.html)、[games_assets/ai_brick_breaker.html](games_assets/ai_brick_breaker.html)
    * 僅預覽展示（2 款）：`special_ops_crossfire`、`cyber_sphere_3d`

### 4. 資料模型關聯 (ER Diagram)

```mermaid
erDiagram
    AUTH_USER ||--o| PROFILE : "1:1 (related_name='profile')"
    AUTH_USER ||--o{ ADMIN_ACTION_PROPOSAL : "proposes"
    GAME ||--o{ ADMIN_ACTION_PROPOSAL : "targets"
    AUTH_USER {
        int id PK
        string username UK
        string email
        string password_hash
        bool is_staff
    }
    PROFILE {
        int id PK
        int user_id FK
        date birthdate
    }
    GAME {
        int id PK
        string title
        string en_title
        string category
        smallint rating_level
        string rating_label
        text rating_desc
        decimal score
        string players
        string tags
        text description
        string controls_type
        string cover_gradient
        string game_file
    }
    ADMIN_ACTION_PROPOSAL {
        int id PK
        int game_id FK
        int proposed_by_id FK
        string status "pending | committed | rejected | expired | conflict"
        string risk_level "standard | elevated"
        string ai_mode "gemini | local_rule"
        string base_hash "OCC sha256"
        json before_snapshot
        json proposed_changes
        text reason
        datetime created_at
        datetime expires_at
        datetime resolved_at
    }
    UI_EVENT {
        int id PK
        string event_id UK
        string session_id "indexed"
        uint seq
        string event_type "indexed"
        string page_id "indexed"
        string target_id
        datetime occurred_at "indexed"
        string ui_version
        string test_phase
        json data
        datetime created_at
    }
    FEEDBACK {
        int id PK
        string page_id "indexed"
        string rating "like | dislike"
        text comment
        string test_phase "indexed"
        uint game_id "nullable, indexed"
        datetime created_at
    }
```

---

## 二、核心 Workflows（業務與運作流程）

### Workflow 1：頁面載入與遊戲探索（搜尋 / 分類 / 排序）

1. 使用者造訪 `/`、`/games/<pk>/` 或 `/games/<pk>/play/`。
2. 後端 [games/views.py](games/views.py) 的 `shell()` 透過 `@ensure_csrf_cookie` 確保發放 CSRF Cookie，將所有 `Game` 依 `('-score', 'id')` 序列化為 `games_data`，並將登入者資訊序列化為 `viewer_data`（未登入為 `null`），透過 `json_script` 安全嵌入 HTML，同時設定 `window.IGAMER_PAGE` 與 `window.IGAMER_GAME_ID`。
3. 瀏覽器嚴格依序載入：`tracker.js` → `main.js` → `feedback.js`。
4. `DOMContentLoaded` 後，[static/main.js](static/main.js) 依 `window.IGAMER_PAGE` 切換視圖：
   * `home`：解析 `?category=` 與 `?q=` Query String，於前端記憶體篩選 `GAMES_DATA`（排序平手鍵與後端一致）並渲染 `#gameGrid`；輸入搜尋框時同步更新 `#searchDropdown` 即時聯想清單（最多顯示前 8 筆並支援 `max-height: 360px` 捲動）；若無符合遊戲則顯示跨欄空狀態與一鍵重設按鈕（`resetAllFilters()`）。
   * `detail`：呼叫 `renderGameDetail()` 渲染詳情頁，依 `controls_type`（`DUAL_KEYBOARD` / `PUZZLE_SLIDE` / `SINGLE_WASD`）繪製視覺化操作鍵盤指南，並區分可玩遊戲與「展示頁・尚未開放遊玩」卡片／標籤。
   * `play`：呼叫 `launchActiveGameplay()` 渲染劇院視圖；有 `game_url` 時嵌入 `<iframe id="gameIframe" src="/games/<id>/frame/" sandbox="allow-scripts">` 並於 `onload` 安全聚焦鍵盤，無 `game_url` 時顯示展示預覽畫面並隱藏無效的「重新開始／全螢幕」按鈕。
5. 從非首頁點擊分類或熱門標籤時，會以 `window.location.href` 帶 Query 參數跳轉回 `/`，確保網址、頁面狀態與行為追蹤器切分一致。

### Workflow 2：會員註冊、登入與登出

1. 點擊頂部登入／註冊按鈕（或由分級彈窗轉導）開啟 `<dialog id="authDialog">`，切換 `login` / `register` Tab 動態控制 Email、出生年月日欄位、密碼規則提示（`#passwordHint`）與 `autocomplete` 屬性。
2. `handleAuthSubmit()` 先進行前端必填檢核（失敗送出 `form_invalid`、通過送出 `form_validated`），再透過 `postJson()` 夾帶 `X-CSRFToken` 呼叫後端：
   * `POST /api/auth/register/`：驗證日期格式與合理範圍（`1900 <= year` 且不晚於今日）、Email 基本格式、Django `validate_password()` 密碼強度與帳號唯一性；在 `transaction.atomic()` 中建立 `User` 與 `Profile`，隨即 `login()` 建立 Session 並回傳 `viewer`。
   * `POST /api/auth/login/`：以 `authenticate()` 驗證帳密後建立 Session。
   * `POST /api/auth/logout/`：執行 `logout()` 清除 Session，前端重設 `currentUser = null` 並導回 `/`。

### Workflow 3：遊戲分級防禦與啟動（三層防禦深度檢查）

針對 `rating_level >= 12` 的遊戲，系統實施 **「前端引導分流 → API 預檢 → 頁面與 iframe 伺服器硬攔截」** 的三層保護：

```mermaid
sequenceDiagram
    actor User as 使用者
    participant UI as 前端 main.js (#ratingDialog)
    participant API as GET /api/games/{id}/access/
    participant Play as GET /games/{id}/play/
    participant Frame as GET /games/{id}/frame/

    User->>UI: 點擊「立即玩 / 開始遊戲 / 查看展示」
    UI->>UI: initiateGameLaunch() 依 rating_level >= 12 與 currentUser 分流
    alt 需分級且為訪客
        UI-->>User: 顯示「前往登入 / 註冊」按鈕 (不觸發 403)
        User->>UI: 點擊轉開 authDialog
    else 需分級且年齡不足
        UI-->>User: 停用按鈕「年齡未達標準」
    else 免費分級 或 會員年齡合格
        UI-->>User: 顯示「我已了解分級規範，開始遊戲 / 檢視展示」
        User->>UI: 點擊確認
        UI->>API: 第 1 層伺服器檢核 (預檢)
        API-->>UI: 200 {allowed: true} / 403 {error}
        UI->>Play: 跳轉 /games/{id}/play/ (第 2 層伺服器檢核)
        Play-->>UI: 200 渲染 index.html (page='play') 或 403 Forbidden
        UI->>Frame: <iframe src="/games/{id}/frame/" sandbox="allow-scripts"> (第 3 層伺服器檢核 + catalog.json 五重白名單)
        Frame-->>UI: 回傳 games_assets/*.html (X-Frame-Options: SAMEORIGIN + _GAME_FRAME_CSP)
        UI->>UI: iframe.onload 自動 focus() 鍵盤焦點
    end
```

### Workflow 4：預設背景使用者行為追蹤與可靠上報

1. **預設啟用與身分自動分流**：一般訪客／會員進站即自動啟用追蹤並標記 `test_phase = 'live'`（一般使用）；員工（`is_staff`）登入前台時後端注入 `IGAMER_TRACK_PHASE = 'self_test'`（功能驗證），登入切換身分時透過 `UITracker.switchPhase()` 結算舊階段停留時間並輪換 `session_id`，避免自測數據污染一般流量。狀態與待傳送佇列保存於該分頁的 `sessionStorage`（鍵值 `igamer-tracker-v3`，`pending` 上限 200 筆、不保存全量歷史陣列）。
2. **事件擷取類型**：
   * 頁面進入：`page_view`
   * 互動事件：`nav_click`、`button_click`、`filter_change`、`form_invalid`、`form_validated`
   * 搜尋防抖：`search`（輸入停頓 **500ms** 後觸發，**僅記錄 `keyword_length` 與 `result_count`**，不記錄搜尋字詞）
   * 可見停留分段：`page_duration`（以 `performance.now()` 計算精確可見毫秒 `visible_ms`，於 `visibilitychange` 隱藏、`pagehide`、`stop`、`phase_change`/`auth_change` 時結算，切至背景分頁不累計）
3. **非同步佇列與防阻塞重試機制**：
   * `track()` 寫入 `state.pending` 後呼叫 `flush()`，逐筆以 `fetch('/api/events/', { keepalive: true })` 傳送；`400` / `409` / `413` 立即丟棄，`403` 最多重試 2 次，避免單一異常事件永久阻塞佇列。
   * 僅在後端回傳 `200` 且 `result.success === true && result.event_id === event.event_id` 時自 `pending` 移除。
   * 暫時性失敗保留於 `pending`，並在 `online`、分頁恢復可見、重新載入與每 **10 秒** `setInterval(flush, 10000)` 自動重試；`pagehide` / `hidden` 結算時若已有併發請求進行中，額外送出一次 `keepalive` 請求（依賴後端 `event_id` 冪等去重）。
4. **後端驗證與冪等去重**（[games/analytics.py](games/analytics.py)）：
   * 檢查必填鍵、`short_id` 正規式、`seq` 為非布林正整數、時區感知 ISO8601 時間、`event_type`/`page_id`/`test_phase` 枚舉白名單（支援 `live`、`peer_test`、`self_test`），並將 `data` 過濾至允許的 10 個欄位。
   * 使用 `UIEvent.objects.get_or_create(event_id=...)`：完全相同的重試請求回傳 `200 {duplicate: true}`；若 `event_id` 相同但內容不一致則回傳 `409 Conflict`。

### Workflow 5：網站使用回饋蒐集

1. 使用者在任何頁面（`home` / `detail` / `play`）頁尾的 `#feedbackPanel` 選擇 `like`（體驗不錯）或 `dislike`（需要改善），填寫 1–2000 字意見（附即時字數統計與膠囊高亮）。
2. [static/feedback.js](static/feedback.js) 驗證欄位後呼叫 `postJson('/api/feedback/', {page_id, rating, comment, test_phase, game_id})`，其中 `test_phase` 自動帶入目前追蹤階段（一般訪客／會員為 `live`，員工為 `self_test`）。
3. 後端寫入 `Feedback` 模型並回傳紀錄編號 `id`；前端同步透過 `UITracker.track()` 記錄 `form_validated` 與 `button_click (submit_feedback)`。

### Workflow 6：統一後台殼層、全寬統計工作台與浮動／分割 AI 助手

1. **統一 Top Bar 殼層、RBAC 導向與嚴格隔離**：`/admin/` 透過 `resolve_staff_landing_url` 依最小權限 `302` 導向已授權首頁（具營運分析／事件／回饋權限導向 `/admin/dashboard/`；純遊戲管理員導向 `/admin/games/game/` 且存取 `/admin/dashboard/` 回傳 `403`；零權限 staff 回傳 `403`）。所有已登入非 popup staff 頁面共用 `admin/base_site.html`（無側欄、5 個依權限動態顯示的一級分頁、語意化 `--ig-topbar-*` 亮暗／自動主題變數、新分頁前台連結）；登入頁 `/admin/login/` 與彈窗 `?_popup=1` 嚴格排除殼層、AI widget 與 `admin_shell.js`。
2. **一致化 ModelAdmin 與單列下拉篩選**：`Game`/`AdminActionProposal`/`UIEvent`/`Feedback` 四個清單頁透過 `ig_admin_tags.py` 將篩選器收斂至搜尋欄右側中文下拉選單，並將 `新增` 按鈕納入 `.ig-module-header-actions`（消除 Django 負邊距覆蓋問題）。
3. **零 SQL 全寬工作台聚合與分層遮蔽**：`analytics_queries.build_dashboard_payload(phase, time_range, include_feedback, include_events_snapshot, include_event_analytics)` 依 `can_view_event_analytics`（`view_analytics` / `view_uievent`）與 `view_feedback` 嚴格隔離未授權 KPI、圖表與快照；具完整權限時依 `?phase=` 與 `?range=` 彙整 6 張 KPI、6 組圖表數據（含「核心任務轉換漏斗」）與 3 組脫敏脈絡快照（遊戲健康度、去識別化事件樣本、文字回饋審閱），並預建 `table.chart-table` 確保 Chart.js CDN 失效時仍自動展開完整數值表。
4. **右下角浮動／右靠分割 AI 助手、統一雙速 Router 與受控遊戲變更工作流**：
   * 統一走單一入口 `POST /admin/api/agent/chat/`（SSE 串流＋骨架屏＋純 DOM 安全 Markdown／差異確認卡、禁寫 LaTeX）：顯式 `/go` 或純導覽語句走 Fast-Path（<20ms）；Dashboard 純聚合圖表與單一遊戲編輯頁啟用單輪 Context Prefetch 直接注入 `CanonicalViewFact`，砍半 LLM 往返延遲。
   * 嚴格 RBAC 與 Taint Isolation：純遊戲管理員（僅 `view_game`/`change_game`）登入 `/admin/` 直接導向 `/admin/games/game/`，存取 `/admin/dashboard/` 回傳 `403`，在遊戲管理頁可診斷 HTML5 沙盒合約健康度並建立待確認變更提案（絕不讀取 `UIEvent`／`Feedback`）；含不可信玩家留言的 `snap_feedback` 與 `propose_game_update` 強制互斥，且文字回饋以單次隨機 Nonce Spotlighting 封裝。
   * 受控寫入安全閉環：`propose_game_update` 僅做白名單欄位乾跑校驗並寫入 `AdminActionProposal(status='pending', TTL=5min)`；唯有原提案管理員親手點擊 Confirm Card 呼叫獨立 `POST /admin/api/agent/proposals/<id>/commit/` 端點，經二次驗權、樂觀鎖 `base_hash` 比對與 `full_clean()` 後才會寫入 `Game` 並雙寫 Django `LogEntry` 與唯讀 `AdminActionProposal` 稽核表。

### Workflow 7：建置與部署流水線

```text
Git Push → Render 執行 build.sh
  ├── 1. pip install -r requirements.txt
  ├── 2. python manage.py collectstatic --no-input (WhiteNoise 壓縮與 Manifest 雜湊)
  ├── 3. python manage.py migrate (0001..0005；新增遊戲無須額外 DB Migration)
  └── 4. python manage.py seed_games (自 games_assets/catalog.json 兩階段無衝突冪等同步)
→ Start Command: gunicorn config.wsgi:application
```

### Workflow 8：標準化 HTML5 小遊戲批次產出與開源匯入流水線

1. **建立或匯入**：透過 `manage.py scaffold_game` 生成符合 [games_assets/GAME_CONTRACT.md](games_assets/GAME_CONTRACT.md) 的暗色 HTML5 骨架（`--origin ai_generated`），或匯入具允許 SPDX 授權（`MIT` / `Apache-2.0` / `CC0-1.0` 等）之開源單檔（`--origin open_source_adapted --import-html ...`），同時登錄 `games_assets/catalog.json` 並更新 `games_assets/THIRD_PARTY_NOTICES.md`。
2. **靜態合約與安全驗收**：執行 `manage.py validate_games --strict` 檢查檔名白名單、零外部 CDN、無 `window.parent` / `document.cookie`、HEX 漸層、分級一致性、`try/catch` 安全儲存與防捲頁。
3. **無衝突入庫與上線**：提交 Git 後由 Render `build.sh` 執行 `seed_games` 自動寫入 Neon PostgreSQL，並透過後台 `/admin/dashboard/?view=snap_games`（支援狀態／分類篩選與排序）追蹤各款遊戲健康度與轉換率。

---

## 三、Dataflow（資料流與邊界分析）

### 1. 端對端資料流總覽

```mermaid
flowchart LR
    subgraph Sources["資料來源"]
        AdminEdit["Admin 編輯遊戲"]
        UserInput["使用者互動 / 表單"]
        BrowserEnv["瀏覽器計時 / 可見狀態"]
    end

    subgraph FrontendState["前端狀態與淨化層"]
        Hydrated["DOM json_script<br/>games-data / viewer-data"]
        MemState["JS 記憶體狀態<br/>GAMES_DATA / currentUser / filteredGames"]
        TrackSanitize["UITracker 白名單過濾<br/>+ sessionStorage 佇列"]
        CSRF["Cookie: csrftoken<br/>→ Header: X-CSRFToken"]
    end

    subgraph BackendPipe["後端驗證與處理層"]
        AuthPipe["views.py<br/>密碼強度/日期驗證<br/>年齡計算 age(dob)"]
        EventPipe["analytics.py<br/>型別/時區/白名單雙重淨化<br/>event_id 冪等去重"]
        AggPipe["analytics.py (dashboard)<br/>ORM 聚合 + 規則式推論"]
    end

    subgraph DBTables["資料庫 (SQLite / Neon PG)"]
        T_Game[("games_game")]
        T_User[("auth_user + games_profile")]
        T_Event[("games_uievent")]
        T_FB[("games_feedback")]
    end

    subgraph Outputs["資料輸出"]
        PageHTML["SSR Shell HTML + iframe HTML"]
        CSVExport["去識別化回饋 CSV 匯出"]
        DashView["Chart.js 視覺化 + 數值表格 + 洞察"]
    end

    AdminEdit --> T_Game
    T_Game --> Hydrated --> MemState --> PageHTML
    T_User --> Hydrated

    UserInput -->|帳密/生日| AuthPipe --> T_User
    CSRF -.-> AuthPipe
    CSRF -.-> EventPipe

    UserInput -->|操作/搜尋長度| TrackSanitize
    BrowserEnv -->|visible_ms| TrackSanitize
    TrackSanitize -->|POST /api/events/| EventPipe --> T_Event

    UserInput -->|評價/意見| EventPipe --> T_FB

    T_Event --> AggPipe --> DashView
    T_FB --> AggPipe
    T_FB --> CSVExport
```

### 2. 資料儲存介質與生命週期對照

| 儲存介質 | 儲存內容 | 生命週期 | 設計用途與限制 |
| :--- | :--- | :--- | :--- |
| **資料庫 (`SQLite` / `Neon PG`)** | `User`, `Profile`, `Game`, `UIEvent`, `Feedback`, `AdminActionProposal`, `django_session` | 永久保存 | 單一真實來源（SSOT）；正式環境採 Neon SSL 連線 |
| **HTTP Cookie** | `sessionid`、`csrftoken` | 依 Django Session 預設（正式環境強制 `Secure`） | 真正會話認證與 CSRF 防護，不以 `localStorage` 模擬登入 |
| **`sessionStorage`** | `igamer-tracker-v3`（`enabled`, `manual_stopped`, `session_id`, `seq`, `phase`, `pending[]`） | 單一分頁生命週期 | 跨同分頁跳轉保留工作階段與待重試事件；`pending[]` 上限 200 筆、不保存全量歷史陣列 |
| **前端記憶體變數** | `GAMES_DATA`, `filteredGames`, `currentUser`, `visibleStart` | 單次頁面載入 | 支援零延遲即時搜尋／篩選與高精度可見時間計時 |
| **遊戲內 `safeStorage`（`localStorage` 封裝）** | 各遊戲最高分紀錄（如 `maxTile2048_custom`、`igamer_game_<slug>_best`） | 單次遊玩記憶體保存（`sandbox="allow-scripts"` opaque origin） | 一律以 `try/catch` 包裝並自動退回記憶體保存，避免沙盒隔離下拋出 `SecurityError`，與主站資料流完全解耦 |

### 3. 安全與隱私資料邊界

1. **遙測 PII 零落盤**：前端 [static/tracker.js](static/tracker.js) 與後端 [games/analytics.py](games/analytics.py) 實施雙重白名單，僅允許 `game_id`、`keyword_length`、`result_count`、`visible_ms`、`reason`、`field`、`mode`、`rating`、`sort`、`category` 十個鍵值；任意夾帶的帳密、Email 或搜尋原文會被丟棄（已由 `AnalyticsTests.test_event_and_retry` 驗證）。
2. **路徑遍歷、沙盒隔離與點擊劫持防護**：`ALLOWED_GAME_FILES` 由唯讀版控 `games_assets/catalog.json` 經 `games/catalog.py` 五重安全驗證建立，防止任意讀檔與目錄逃逸；`views.game_frame()` 搭配 `@xframe_options_sameorigin` 與嚴格 `_GAME_FRAME_CSP`，前台則以 `<iframe id="gameIframe" sandbox="allow-scripts">` 徹底隔離遊戲執行緒與主站 Cookie／DOM。
3. **審計紀錄不可變**：`UIEventAdmin`、`FeedbackAdmin` 與 `AdminActionProposalAdmin` 全面停用增刪改權限，避免測試與 AI 變更稽核紀錄遭事後修改。

---

## 四、架構亮點與潛在技術債觀察

### 設計亮點
* **低耦合擴充性**：期中核心功能（`views.py`、`main.js`）與作業二遙測／儀表板（`analytics.py`、`tracker.js`、`feedback.js`、`dashboard.js`）邊界清晰，僅透過 `UITracker.track()` 與 `postJson()` 介面耦合。
* **高容錯設計**：`tracker.js` 具備 `sessionStorage` 離線重試佇列與 `keepalive`，搭配後端 `event_id` 冪等去重；`dashboard.js` 在外部 CDN 失效時自動退回完整數值表格。

### 潛在技術債與注意事項
1. **前後端列表 API 切換評估**：[games/views.py](games/views.py) 的 `api_games()` 已同時支援 `sort=rating` 與 `sort=age`，且前端 `main.js` 排序平手鍵已與後端對齊；在 10～40 款遊戲規模下，前端記憶體篩選搭配 `#searchDropdown` 前 8 筆捲動上限仍維持零延遲，未來若擴充至上百款遊戲再評估改接後端分頁。
2. **前台 XSS 防護覆蓋**：`main.js` 已針對 `title`、`en_title`、`description`、`summary`、`cover_gradient`、`rating_label`、`players`、`category`、`username` 等資料庫欄位全面套用 `escapeHtml()`，後續新增任何動態卡片或詳情欄位時仍須維持相同跳脫慣例。
3. **Dashboard 階段篩選口徑**：`Feedback` 與 `UIEvent` 均支援 `live`（一般使用）、`peer_test`（同儕測試）與 `self_test`（功能驗證／員工自測）；Dashboard 切換階段時會同步過濾行為事件與已標記階段之回饋（早期未標記之舊回饋僅於「全部階段」顯示）。
4. **既有 `2048.html` 深色化與計分待辦**：手機版 RWD 側邊欄橫向收合（Step 1）已於前台改版完成；[DEBUG_LOG.md](DEBUG_LOG.md) 之 Step 7（`2048.html` 深色主題與計分）與 Step 9（會員資訊頁）維持獨立待辦邊界。
5. **`pagehide` 雙重送出與冪等依賴**：`tracker.js` 在 `pagehide` 時呼叫 `settle('pagehide')`（內部已觸發 `track()` → `flush()`）以提升離頁送達率；後端 `event_id` 冪等機制會安全回傳 `duplicate: true` 而不重複寫入。
