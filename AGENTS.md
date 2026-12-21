# AGENTS.md — i-Gamer 專案開發與維護指南

本文件供自動化編碼代理（Coding Agents）在 `igamer-project` 中進行探索、修改、除錯與驗證時遵循。深入的架構圖與資料流說明請參閱 [ARCHITECTURE.md](ARCHITECTURE.md)。

---

## 1. 核心心智模型 (Architecture Mental Model)

* **單體 Django 5.2 + Single-Template Shell**：
  * 前台三個公開頁面路由（`/`、`/games/<pk>/`、`/games/<pk>/play/`）皆透過 [games/views.py](games/views.py) 的 `shell()` 渲染同一份模板 [templates/index.html](templates/index.html)。
  * 後端將 `Game` 清單（`games-data`）與目前登入者（`viewer-data`）透過 `json_script` 嵌入 HTML，並設定 `window.IGAMER_PAGE`（`'home' | 'detail' | 'play'`）與 `window.IGAMER_GAME_ID`，再由前端 Vanilla JS 接手渲染與狀態管理。
* **無前端打包器（Zero-Build Vanilla JS）**：
  * [templates/index.html](templates/index.html) 底部腳本載入順序**不可調換**：`tracker.js` → `main.js` → `feedback.js`。
  * 跨檔全域依賴：`feedback.js` 直接呼叫 `main.js` 定義的 `postJson()` 以及 `tracker.js` 暴露的 `window.UITracker`；`tracker.js` 的事件監聽會讀取 `main.js` 的全域變數 `filteredGames`。
* **遊戲沙盒隔離**：
  * 可遊玩的 HTML5 遊戲位於 `games_assets/`，透過 `/games/<pk>/frame/` 載入進 `<iframe id="gameIframe">`，不應將主站業務邏輯或會員狀態耦合進遊戲內部 HTML。

---

## 2. 常用開發與驗證指令（Windows PowerShell）

本專案使用位於 `.venv\` 的 Python 3.12 虛擬環境。

```powershell
# Django 設定與模型檢查
.\.venv\Scripts\python.exe manage.py check

# 執行後端單元測試（執行前請確認 .env 未連向正式 Neon DB，以免誤動雲端資料）
.\.venv\Scripts\python.exe manage.py test

# 資料庫遷移與冪等遊戲種子資料寫入
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_games

# 前端 JS 語法檢查（有修改 JS 時必跑）
node --check static/main.js
node --check static/tracker.js
node --check static/feedback.js
node --check static/admin_shell.js
node --check static/dashboard.js

# 啟動本機開發伺服器
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

---

## 3. 關鍵檔案地圖 (Key File Map)

| 路徑 | 職責 |
| :--- | :--- |
| [config/settings.py](config/settings.py) | 環境切換（SQLite vs Neon `DATABASE_URL`）、WhiteNoise、Cookie 安全、密碼驗證器 |
| [config/urls.py](config/urls.py) | 全部 15 條 URL 路由定義（含 2 條後台 Agent API） |
| [games/models.py](games/models.py) | `Game`、`Profile`、`UIEvent`、`Feedback` 資料模型與 `Game.as_dict()` |
| [games/views.py](games/views.py) | `shell()`、`allowed()`、`game_frame()`、`api_games()`、`api_access()`、認證 API |
| [games/analytics.py](games/analytics.py) | `receive_event()`、`receive_feedback()`、`dashboard()` 與允許事件/欄位白名單 |
| [games/analytics_queries.py](games/analytics_queries.py) | 共用零 SQL ORM 聚合、KPI、6 組圖表、PII 遮罩與脫敏脈絡快照 |
| [games/agent_tools.py](games/agent_tools.py) | 雙層級 Agent 唯讀工具介面、`ScopeEnforcer` 視圖鎖定與安全導覽白名單 |
| [games/ai_gateway.py](games/ai_gateway.py) | 零依賴 Gemini SSE Gateway（`thoughtSignature` 保留、20s 預算）與離線規則引擎 |
| [games/admin_agent_views.py](games/admin_agent_views.py) | `@staff_api_required`、`POST /admin/api/agent/nav/` 與 `analyze/` SSE 端點 |
| [games/admin.py](games/admin.py) | 增強版 `GameAdmin`、`ProfileAdmin` 與唯讀 `UIEventAdmin`、`FeedbackAdmin` |
| [games/management/commands/seed_games.py](games/management/commands/seed_games.py) | 5 款預設遊戲資料（`get_or_create` 不覆蓋後台編輯） |
| [games/tests.py](games/tests.py) | `SiteTests`、`AnalyticsTests` 與 `AdminAgentAndShellTests`（共 18 個測試） |
| [templates/index.html](templates/index.html) | 前台共用頁面殼層與 `#authDialog`、`#ratingDialog` |
| [static/main.js](static/main.js) | 搜尋/篩選/排序、詳情鍵盤指南、分級彈窗分流、劇院播放器、認證與 `postJson` |
| [static/tracker.js](static/tracker.js) | `window.UITracker`、opt-in `sessionStorage` 佇列、可見計時與重試邏輯 |
| [static/feedback.js](static/feedback.js) | `#siteFeedbackForm` 驗證與送出至 `/api/feedback/` |
| [templates/admin/base_site.html](templates/admin/base_site.html) | 2合1 統一後台殼層（預設深色、S1 側欄與 Top Bar Agent 1；嚴格隔離登入頁與彈窗） |
| [static/admin_shell.js](static/admin_shell.js) | S1 可收合側邊欄、Portal Tooltip 懸浮 Hint 與 Top Bar 快速導覽命令列（`Ctrl+K`） |
| [templates/admin/dashboard.html](templates/admin/dashboard.html) | L2 左右互換分析工作台（左 58% 圖表／快照｜右 42% 介面分析副駕駛） |
| [static/dashboard.js](static/dashboard.js) | 6 張 Chart.js 圖表、全數 `table.chart-table` 降級、安全匯出與 Agentic 空白骨架串流引擎 |
| [ARCHITECTURE.md](ARCHITECTURE.md) | 完整系統架構、Workflows、Dataflow 與技術債說明 |
| [DEBUG_LOG.md](DEBUG_LOG.md) | 瀏覽器實測與 UX 修正紀錄（含未實作之 Step 1、7、9） |

---

## 4. 不可違反的安全、隱私與架構不變量 (Critical Invariants)

1. **三層年齡分級防禦（`rating_level >= 12`）**：
   * [static/main.js](static/main.js) 的 `#ratingDialog` 分流只是 UX 引導，**不可取代後端驗證**。
   * [games/views.py](games/views.py) 的 `allowed(request, game)` 必須持續在 `/api/games/<pk>/access/`、`play()` 與 `game_frame()` 三處強制執行。
2. **遊戲資源檔名白名單與同源隔離**：
   * `views.game_frame()` 內建寫死白名單 `allowed_filenames = {'2048.html', 'ice_and_fire.html', 'rolling_ball.html'}` 與 `@xframe_options_sameorigin`；嚴禁改為直接信任資料庫 `game.game_file` 任意讀檔。
3. **遙測隱私與雙重欄位白名單**：
   * `UITracker` 必須保持 **Opt-in**（預設停止），不可在未按下「開始測試」時主動送出遙測。
   * 嚴禁記錄帳號、密碼、Email 或完整搜尋文字（搜尋僅記錄 `keyword_length` 與 `result_count`）。
   * 若新增追蹤欄位、頁面或事件類型，必須**同步更新** [static/tracker.js](static/tracker.js) 的 `allowed` 陣列與 [games/analytics.py](games/analytics.py) 的 `PAGES`、`EVENTS`、`LABELS`、`EVENT_LABELS` 及 `receive_event()` 淨化邏輯。
4. **事件冪等去重與稽核不可篡改**：
   * `receive_event()` 依 `event_id` 實作冪等：`event_id` 與所有欄位相同時回傳 `200 {duplicate: true}`；同 `event_id` 但內容相異時必須回傳 `409`。
   * [games/admin.py](games/admin.py) 中的 `UIEventAdmin` 與 `FeedbackAdmin` 必須維持繼承 `ReadOnlyAdmin`（禁止 add/change/delete）。
5. **真實認證與機密保護**：
   * 一律使用 Django Session 認證與 `X-CSRFToken` 標頭，不可改回 `localStorage` 模擬登入。
   * 絕不可提交 `.env`、`db.sqlite3`、`.venv/` 至 Git，亦不可在文件或日誌中印出 `DATABASE_URL` 或 `SECRET_KEY`。
6. **Dashboard 無圖表套件降級能力**：
   * 修改 [static/dashboard.js](static/dashboard.js) 時，必須確保即使外部 Chart.js CDN 載入失敗，頁面仍能輸出完整的 HTML 數值表格（`table.chart-table`）。
7. **後台 2合1 殼層隔離與 AI Gateway 隱私邊界**：
   * [templates/admin/base_site.html](templates/admin/base_site.html) 中的 S1 側欄與 Top Bar Agent 1 必須嚴格包在 `not is_popup and has_permission and user.is_active and user.is_staff` 守衛內（絕不可外洩至 `/admin/login/` 或 `?_popup=1` 彈窗），且不可沿用 Django 原生 `#nav-sidebar`、`#toggle-nav-sidebar`、`#nav-filter` ID。
   * [games/agent_tools.py](games/agent_tools.py) 與 [games/ai_gateway.py](games/ai_gateway.py) 僅允許純唯讀聚合查詢；嚴禁將 `User`、`Profile`、`UIEvent.session_id`、`UIEvent.event_id` 納入脈絡快照或送往外部 Gemini API；文字回饋必經 PII 遮罩並置於 `untrusted_feedback_samples` 隔離區，前端渲染一律使用 `textContent`。
   * 選填 `X-Gemini-Api-Key` / `GEMINI_API_KEY` 只可透過 `x-goog-api-key` Header 傳送並受 `@sensitive_variables` 保護，嚴禁寫入資料庫、Django Session、Log 或 URL Query String。

---

## 5. 常見擴充檢查清單 (Extension Checklists)

### 新增一款可遊玩的 HTML5 遊戲
1. 將獨立單頁遊戲放入 `games_assets/<name>.html`（確保在 `height: 500px` iframe 與全螢幕下皆可正常操作且支援鍵盤焦點）。
2. 將 `<name>.html` 加入 [games/views.py](games/views.py) `game_frame()` 的 `allowed_filenames` 集合。
3. 更新 [games/management/commands/seed_games.py](games/management/commands/seed_games.py)（或透過 Django Admin 新增 `Game` 紀錄並設定 `game_file` 與 `controls_type`）。
4. 若導入新的 `controls_type`，同步擴充 [static/main.js](static/main.js) 的 `renderVisualControls()` 分支；若新增遊戲分類，亦需同步更新 [templates/index.html](templates/index.html) 側邊欄與 [games/analytics.py](games/analytics.py) 的 `category` 允許集合。

### 已知待辦與修改邊界提醒
* [DEBUG_LOG.md](DEBUG_LOG.md) 中記錄了尚待後續處理的 UX 項目：**Step 1（手機版 RWD 側邊欄收合）**、**Step 7（`2048.html` 深色化、高度與計分調整）**、**Step 9（會員資訊頁）**。進行局部修復時請勿擅自涵蓋無關範圍。
* 修改 [static/main.js](static/main.js) 渲染資料庫文字至 `innerHTML` 時，建議比照 `summary` 與 `username` 使用 `escapeHtml()` 跳脫。
* `views.api_games()` 的排序參數使用 `sort=age`，而前台 `#sortSelect` 使用 `rating`；若未來將列表切換為動態呼叫 `/api/games/`，需統一兩端排序鍵值。
