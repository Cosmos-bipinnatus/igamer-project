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
| **內嵌遊戲** | 獨立 HTML5 Canvas / DOM 遊戲檔 (`games_assets/`) | 透過受伺服器保護的同源 `<iframe>` 載入，與主站狀態解耦 |
| **後台視覺化與 Agent** | Chart.js 4.4.8 (CDN) + 原生 HTML Table 降級 + 零依賴 Gemini SSE / 離線規則 Agent | 見 [templates/admin/base_site.html](templates/admin/base_site.html)、[templates/admin/dashboard.html](templates/admin/dashboard.html)、[static/admin_shell.js](static/admin_shell.js) 與 [static/dashboard.js](static/dashboard.js) |

### 2. 系統架構圖

```mermaid
flowchart TB
    subgraph Client["瀏覽器端 (Client)"]
        UI["前台單頁殼層<br/>templates/index.html + main.js"]
        Iframe["遊戲沙盒 iframe<br/>2048 / ice_and_fire / rolling_ball"]
        Tracker["行為追蹤模組<br/>static/tracker.js (UITracker)"]
        FeedbackJS["回饋模組<br/>static/feedback.js"]
        SS[("sessionStorage<br/>igamer-tracker-v2")]
        LS[("localStorage<br/>2048 最高方塊")]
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
        DB[("SQLite / Neon PostgreSQL<br/>User, Profile, Game, UIEvent, Feedback")]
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
  * [config/urls.py](config/urls.py)：定義 17 條路由，涵蓋頁面視圖、遊戲查詢與權限 API、會員認證 API、行為事件與回饋 API、`/admin/` 轉址、Django Admin、統計 Dashboard 與雙層級後台 Agent API。
* **後端核心應用 (`games/`)**
  * [games/models.py](games/models.py)：定義 `Game`、`Profile`、`UIEvent`、`Feedback` 四個資料模型。
  * [games/views.py](games/views.py)：實作 Shell 頁面水合 `shell()`、年齡計算與三層分級檢查 `allowed()`、同源遊戲框架 `game_frame()`、遊戲篩選 API `api_games()`，以及註冊/登入/登出 API。
  * [games/analytics.py](games/analytics.py)：實作行為事件接收與欄位白名單驗證 `receive_event()`、回饋接收 `receive_feedback()`，以及調用共用查詢層的 `dashboard()`。
  * [games/analytics_queries.py](games/analytics_queries.py)：實作零 SQL 共用 ORM 聚合、KPI、6 組圖表數據、PII 遮罩（`mask_pii()`）與脫敏脈絡快照。
  * [games/agent_tools.py](games/agent_tools.py)：實作雙層級 Agent 唯讀工具介面、`ScopeEnforcer` 視圖範圍鎖定與站內安全導覽白名單。
  * [games/ai_gateway.py](games/ai_gateway.py)：以 Python 標準庫 `urllib.request` 實作零依賴 Google Gemini SSE Function Calling 迴圈（保留 `thoughtSignature`、20 秒牆鐘預算、`BoundedSemaphore(1)` 非阻塞保護）與 `LocalRuleAgentProvider` 離線規則降級引擎。
  * [games/admin_agent_views.py](games/admin_agent_views.py)：提供 `@staff_api_required` 防護的 `POST /admin/api/agent/nav/` 與 `POST /admin/api/agent/analyze/`（SSE / JSON 雙模式）。
  * [games/admin.py](games/admin.py)：`Game` 與 `Profile` 開放完整後台管理（含封面預覽、分級／可遊玩徽章與實歲資格）；`UIEvent` 與 `Feedback` 繼承 `ReadOnlyAdmin`，全面停用新增、修改、刪除權限以確保稽核數據不被篡改。
  * [games/management/commands/seed_games.py](games/management/commands/seed_games.py)：以 `Game.objects.get_or_create(pk=pk)` 冪等寫入 5 款預設遊戲（其中 3 款可玩、2 款為展示頁），不會覆蓋 Admin 後台既有編輯。
  * [games/tests.py](games/tests.py)：包含期中核心功能測試（`SiteTests`）、遙測／回饋／Dashboard 測試（`AnalyticsTests`）、統一後台與 Agent 測試（`AdminAgentAndShellTests`）及安全強化測試（`BatchBHardeningTests`），共 30 個測試案例。
* **前台模板與腳本 (`templates/`, `static/`)**
  * [templates/index.html](templates/index.html)：單一頁面殼層，承載 `#homeView`、`#detailView`、`#playView`、追蹤控制面板 `#trackingPanel`、意見回饋表單 `#feedbackPanel`，以及 `#authDialog`、`#ratingDialog` 兩個 HTML5 `<dialog>` 彈窗，並透過 `json_script` 注入 `games-data` 與 `viewer-data`。
  * [static/main.js](static/main.js)：主業務邏輯（客戶端搜尋/分類/排序/聯想下拉、詳情頁視覺化操作鍵盤指南、分級彈窗分流、iframe 劇院控制、會員認證與 CSRF 封裝 `postJson`）。
  * [static/tracker.js](static/tracker.js)：自包含 IIFE 模組，暴露全域 `window.UITracker`，負責 opt-in 事件收集、可見停留時間分段計算、離線重試佇列與 JSON 匯出。
  * [static/feedback.js](static/feedback.js)：處理 `#siteFeedbackForm` 驗證、提交 `/api/feedback/` 與相關追蹤埋點（依賴 `main.js` 的 `postJson` 與 `tracker.js` 的 `UITracker`）。
  * [templates/admin/base_site.html](templates/admin/base_site.html)、[templates/admin/includes/ig_ai_widget.html](templates/admin/includes/ig_ai_widget.html)、[templates/admin/login.html](templates/admin/login.html)、[templates/admin/change_list.html](templates/admin/change_list.html)、[templates/admin/change_form.html](templates/admin/change_form.html)、[templates/admin/dashboard.html](templates/admin/dashboard.html)、[games/templatetags/ig_admin_tags.py](games/templatetags/ig_admin_tags.py)、[static/admin_shell.css](static/admin_shell.css)、[static/admin_shell.js](static/admin_shell.js)、[static/dashboard.css](static/dashboard.css)、[static/dashboard.js](static/dashboard.js)：構成統一無側欄後台殼層（5 分頁 Top Bar、亮暗主題變數、單列下拉篩選、標頭新增鈕）、100% 全寬分析工作台（6 張 Chart.js 圖表與全數值表降級），以及右下角浮動／右靠分割 AI 助手（獨立懸浮歷史／設定彈窗、近期 5 筆對話與純 DOM 安全 Markdown）。
* **內嵌 HTML5 遊戲資源 (`games_assets/`)**
  * [games_assets/2048.html](games_assets/2048.html)、[games_assets/ice_and_fire.html](games_assets/ice_and_fire.html)、[games_assets/rolling_ball.html](games_assets/rolling_ball.html)：各自獨立運行的單頁 HTML5 遊戲。

### 4. 資料模型關聯 (ER Diagram)

```mermaid
erDiagram
    AUTH_USER ||--o| PROFILE : "1:1 (related_name='profile')"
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
   * `home`：解析 `?category=` 與 `?q=` Query String，於前端記憶體篩選 `GAMES_DATA` 並渲染 `#gameGrid`；輸入搜尋框時同步更新 `#searchDropdown` 即時聯想清單；若無符合遊戲則顯示跨欄空狀態與一鍵重設按鈕（`resetAllFilters()`）。
   * `detail`：呼叫 `renderGameDetail()` 渲染詳情頁，依 `controls_type`（`DUAL_KEYBOARD` / `PUZZLE_SLIDE` / `SINGLE_WASD`）繪製視覺化操作鍵盤指南，並區分可玩遊戲與「展示頁・尚未開放遊玩」卡片／標籤。
   * `play`：呼叫 `launchActiveGameplay()` 渲染劇院視圖；有 `game_url` 時嵌入 `<iframe id="gameIframe" src="/games/<id>/frame/">` 並於 `onload` 自動聚焦鍵盤，無 `game_url` 時顯示展示預覽畫面並隱藏無效的「重新開始／全螢幕」按鈕。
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
        UI->>Frame: <iframe src="/games/{id}/frame/"> (第 3 層伺服器檢核 + 檔名白名單)
        Frame-->>UI: 回傳 games_assets/*.html (X-Frame-Options: SAMEORIGIN)
        UI->>UI: iframe.onload 自動 focus() 鍵盤焦點
    end
```

### Workflow 4：Opt-in 使用者行為追蹤與可靠上報（Week 10–11）

1. **預設關閉（Opt-in）**：使用者須主動展開 `#trackingPanel`、選擇測試階段（`peer_test` 同儕測試 / `self_test` 功能驗證）並點擊「開始測試」，系統才產生 `session_id` (UUID) 與重置 `seq = 0`，並將狀態寫入該分頁的 `sessionStorage`（鍵值 `igamer-tracker-v2`）。跨頁跳轉時維持同一個工作階段，關閉分頁自動結束。
2. **事件擷取類型**：
   * 頁面進入：`page_view`
   * 互動事件：`nav_click`、`button_click`、`filter_change`、`form_invalid`、`form_validated`
   * 搜尋防抖：`search`（輸入停頓 **500ms** 後觸發，**僅記錄 `keyword_length` 與 `result_count`**，不記錄搜尋字詞）
   * 可見停留分段：`page_duration`（以 `performance.now()` 計算精確可見毫秒 `visible_ms`，於 `visibilitychange` 隱藏、`pagehide`、`stop`、`export` 時結算，切至背景分頁不累計）
3. **非同步佇列與重試機制**：
   * `track()` 同步寫入 `state.events` 與 `state.pending` 後呼叫 `flush()`，逐筆以 `fetch('/api/events/', { keepalive: true })` 傳送。
   * 僅在後端回傳 `200` 且 `result.success === true && result.event_id === event.event_id` 時自 `pending` 移除。
   * 失敗時保留於 `pending`，並在 `online`、分頁恢復可見、重新載入與每 **10 秒** `setInterval(flush, 10000)` 自動重試。
4. **後端驗證與冪等去重**（[games/analytics.py](games/analytics.py)）：
   * 檢查必填鍵、`short_id` 正規式、`seq` 為非布林正整數、時區感知 ISO8601 時間、`event_type`/`page_id` 枚舉白名單，並將 `data` 過濾至允許的 10 個欄位。
   * 使用 `UIEvent.objects.get_or_create(event_id=...)`：完全相同的重試請求回傳 `200 {duplicate: true}`；若 `event_id` 相同但內容不一致則回傳 `409 Conflict`。

### Workflow 5：網站使用回饋蒐集

1. 使用者在任何頁面（`home` / `detail` / `play`）底部的 `#feedbackPanel` 選擇 `like`（按讚）或 `dislike`（倒讚），填寫 1–2000 字意見。
2. [static/feedback.js](static/feedback.js) 驗證欄位後呼叫 `postJson('/api/feedback/', {page_id, rating, comment})`。
3. 後端寫入 `Feedback` 模型並回傳紀錄編號 `id`；若追蹤器開啟中，前端同步記錄 `form_validated` 與 `button_click (submit_feedback)`。

### Workflow 6：統一後台殼層、全寬統計工作台與浮動／分割 AI 助手

1. **統一 Top Bar 殼層與嚴格隔離**：`/admin/` 對已登入 staff `302` 導向 `/admin/dashboard/`。所有已登入非 popup staff 頁面共用 `admin/base_site.html`（無側欄、5 個依權限動態顯示的一級分頁、語意化 `--ig-topbar-*` 亮暗變數、新分頁前台連結）；登入頁 `/admin/login/` 與彈窗 `?_popup=1` 嚴格排除殼層、AI widget 與 `admin_shell.js`。
2. **一致化 ModelAdmin 與單列下拉篩選**：`Game`/`UIEvent`/`Feedback` 清單頁透過 `ig_admin_tags.py` 將篩選器收斂至搜尋欄右側中文下拉選單，並將 `新增` 按鈕納入 `.ig-module-header-actions`（消除 Django 負邊距覆蓋問題）。
3. **零 SQL 全寬工作台聚合**：`analytics_queries.build_dashboard_payload(phase, time_range)` 依 `?phase=` 與 `?range=` 彙整 6 張 KPI、6 組圖表數據（含「核心任務轉換漏斗」）與 3 組脫敏脈絡快照（遊戲健康度、去識別化事件樣本、文字回饋審閱）。畫面已移除「規則式 UI/UX 自動診斷」區塊，預建全部 6 張 `table.chart-table` 確保 Chart.js CDN 失效時仍自動展開完整數值表。
4. **右下角浮動／右靠分割 AI 助手與單一輸入自動路由**：
   * 收合狀態為右下浮動視窗（`410×600px`），桌機 `>= 1121px` 點擊 `⤢` 切換為「左主畫面｜右 `440px` AI 對話」分割檢視（`ResizeObserver` 動態同步 `--ig-topbar-h`）；歷史紀錄（最近 5 筆，`sessionStorage`）與選填 Gemini API Key 設定為獨立置中懸浮彈窗（支援焦點循環與兩段式 `Esc` 關閉）。
   * 維持雙端點權限隔離：非 Dashboard 頁面固定呼叫 `POST /admin/api/agent/nav/`；Dashboard 頁面依單一輸入意圖自動分流至 `nav` 或 `POST /admin/api/agent/analyze/`（SSE 串流＋骨架屏＋純 DOM 安全 Markdown、禁寫 LaTeX）。
   * **安全與降級保證**：後端依 `active_context` 與 `context_key` 硬鎖定工具與對話歷史；選填 Gemini Key 僅走 `X-Gemini-Api-Key` / `x-goog-api-key` Header 且零落盤，登出時自動清空 API Key 與所有 `ig_admin_ai_recent_v1:*` 對話快取；未填金鑰或併發滿載時自動切換為 `LocalRuleAgentProvider`。

### Workflow 7：建置與部署流水線

```text
Git Push → Render 執行 build.sh
  ├── 1. pip install -r requirements.txt
  ├── 2. python manage.py collectstatic --no-input (WhiteNoise 壓縮與 Manifest 雜湊)
  ├── 3. python manage.py migrate (0001 Game/Profile → 0002 UIEvent/Feedback)
  └── 4. python manage.py seed_games (get_or_create 冪等補齊初始 5 款遊戲)
→ Start Command: gunicorn config.wsgi:application
```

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
        JSONFile["匯出檔 igamer-events.json"]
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
    TrackSanitize -->|exportJSON| JSONFile
    TrackSanitize -->|POST /api/events/| EventPipe --> T_Event

    UserInput -->|評價/意見| EventPipe --> T_FB

    T_Event --> AggPipe --> DashView
    T_FB --> AggPipe
```

### 2. 資料儲存介質與生命週期對照

| 儲存介質 | 儲存內容 | 生命週期 | 設計用途與限制 |
| :--- | :--- | :--- | :--- |
| **資料庫 (`SQLite` / `Neon PG`)** | `User`, `Profile`, `Game`, `UIEvent`, `Feedback`, `django_session` | 永久保存 | 單一真實來源（SSOT）；正式環境採 Neon SSL 連線 |
| **HTTP Cookie** | `sessionid`、`csrftoken` | 依 Django Session 預設（正式環境強制 `Secure`） | 真正會話認證與 CSRF 防護，不以 `localStorage` 模擬登入 |
| **`sessionStorage`** | `igamer-tracker-v2`（`enabled`, `session_id`, `seq`, `phase`, `events[]`, `pending[]`） | 單一分頁生命週期 | 跨同分頁跳轉保留工作階段與待重試事件；「清除本機」僅清空 `events[]` 而保留 `pending[]` |
| **前端記憶體變數** | `GAMES_DATA`, `filteredGames`, `currentUser`, `visibleStart` | 單次頁面載入 | 支援零延遲即時搜尋／篩選與高精度可見時間計時 |
| **`localStorage`** | `maxTile2048_custom`（僅 [games_assets/2048.html](games_assets/2048.html) 使用） | 永久留存於瀏覽器 | 僅供 2048 遊戲紀錄歷史最高方塊，與主站資料流無互動 |

### 3. 安全與隱私資料邊界

1. **遙測 PII 零落盤**：前端 [static/tracker.js](static/tracker.js) 與後端 [games/analytics.py](games/analytics.py) 實施雙重白名單，僅允許 `game_id`、`keyword_length`、`result_count`、`visible_ms`、`reason`、`field`、`mode`、`rating`、`sort`、`category` 十個鍵值；任意夾帶的帳密、Email 或搜尋原文會被丟棄（已由 `AnalyticsTests.test_event_and_retry` 驗證）。
2. **路徑遍歷與點擊劫持防護**：`views.game_frame()` 以寫死檔名白名單 `{'2048.html', 'ice_and_fire.html', 'rolling_ball.html'}` 防止任意讀檔，並以 `@xframe_options_sameorigin` 限制僅能由本站內嵌。
3. **審計紀錄不可變**：`UIEventAdmin` 與 `FeedbackAdmin` 全面停用增刪改權限，避免測試紀錄遭事後修改。

---

## 四、架構亮點與潛在技術債觀察

### 設計亮點
* **低耦合擴充性**：期中核心功能（`views.py`、`main.js`）與作業二遙測／儀表板（`analytics.py`、`tracker.js`、`feedback.js`、`dashboard.js`）邊界清晰，僅透過 `UITracker.track()` 與 `postJson()` 介面耦合。
* **高容錯設計**：`tracker.js` 具備 `sessionStorage` 離線重試佇列與 `keepalive`，搭配後端 `event_id` 冪等去重；`dashboard.js` 在外部 CDN 失效時自動退回完整數值表格。

### 潛在技術債與注意事項
1. **未串接的後端列表 API 與排序鍵值差異**：[games/views.py](games/views.py) 的 `api_games()` 支援 `?q=&category=&sort=age`，但目前前端列表篩選全由 `main.js` 在記憶體對 `GAMES_DATA` 執行（且 `#sortSelect` 的值為 `score` 與 `rating`，而非 `age`）。現行遊戲數量少時速度最快，未來擴充大量遊戲時建議改接後端分頁 API 並統一排序鍵值。
2. **前端模板字串跳脫一致性**：`main.js` 對 `summary`、`rating_label` 與 `username` 套用了 `escapeHtml()`，但 `title`、`en_title`、`description`、`cover_gradient` 等來自資料庫的欄位直接插入模板字串。目前僅管理員可編輯 `Game`，未來若開放外部投稿建議全面跳脫以防 Stored XSS。
3. **Dashboard 階段篩選口徑**：`Feedback` 已補齊 `test_phase` 欄位，Dashboard 切換測試階段時會同步過濾行為事件與已標記階段之回饋（早期未標記之舊回饋僅於「全部階段」顯示）。
4. **預留但未使用的事件類型**：`analytics.py` 允許 `chart_change` 事件，但目前前台未設置圖表切換功能（僅後台 Dashboard 有圖表）。
5. **`pagehide` 雙重送出與冪等依賴**：`tracker.js` 在 `pagehide` 時呼叫 `settle('pagehide')`（內部已觸發 `track()` → `flush()`）後又補呼一次 `sendEvent(event)` 以提升離頁送達率；雖然可能發出兩次相同請求，但後端 `event_id` 冪等機制會安全回傳 `duplicate: true` 而不重複寫入。
