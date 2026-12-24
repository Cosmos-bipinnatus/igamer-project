# AGENTS.md — i-Gamer 專案開發與維護指南

本文件供自動化編碼代理（Coding Agents）與子代理（Sub-Agents）在 `igamer-project` 中進行探索、修改、除錯、程式碼審查與瀏覽器驗證時遵循。深入的系統架構與資料流請參閱 [ARCHITECTURE.md](ARCHITECTURE.md)。

---

## 1. 核心心智模型 (Architecture Mental Model)

* **單體 Django 5.2 + Single-Template Shell（前台）**：
  * 前台三個公開頁面路由（`/`、`/games/<pk>/`、`/games/<pk>/play/`）皆透過 [games/views.py](games/views.py) 的 `shell()` 渲染同一份模板 [templates/index.html](templates/index.html)。
  * 後端將 `Game` 清單（`games-data`）與目前登入者（`viewer-data`，含 `is_staff`）透過 `json_script` 嵌入 HTML，並設定 `window.IGAMER_PAGE`（`'home' | 'detail' | 'play'`）、`window.IGAMER_GAME_ID` 與 `window.IGAMER_TRACK_PHASE`（一般訪客／會員為 `'live'`，員工為 `'self_test'`），再由前端 Vanilla JS 接手渲染與狀態管理。
* **無前端打包器（Zero-Build Vanilla JS）**：
  * [templates/index.html](templates/index.html) 底部腳本載入順序**不可調換**：`tracker.js` → `main.js` → `feedback.js`。
  * 跨檔全域依賴：`feedback.js` 直接呼叫 `main.js` 定義的 `postJson()` 以及 `tracker.js` 暴露的 `window.UITracker`；`tracker.js` 的事件監聽會讀取 `main.js` 的全域變數 `filteredGames`。
* **遊戲沙盒隔離**：
  * 可遊玩的 HTML5 遊戲位於 `games_assets/` 並登錄於 [games_assets/catalog.json](games_assets/catalog.json)，由 [games/catalog.py](games/catalog.py) 於啟動期完成五重安全驗證後建立不可變 `ALLOWED_GAME_FILES`，透過 `/games/<pk>/frame/`（搭配 `_GAME_FRAME_CSP` 與 `@xframe_options_sameorigin`）載入進 `<iframe id="gameIframe" sandbox="allow-scripts">`（嚴禁加入 `allow-same-origin`），不應將主站業務邏輯或會員狀態耦合進遊戲內部 HTML。
* **統一管理後台（無 Left Bar，Top Bar 五分頁 + 右下角浮動／分割 AI 助手）**：
  * `/admin/` 依嚴格最小權限 RBAC（`resolve_staff_landing_url`）`302` 導向已授權首頁：具 `games.view_analytics` / `view_uievent` / `view_feedback` 者導向 `/admin/dashboard/`；純遊戲管理員（僅 `games.view_game`/`change_game`）導向 `/admin/games/game/` 且存取 `/admin/dashboard/` 回傳 `403`；未登入或非 staff 導向 `/admin/login/`。
  * 所有非 popup 的 staff 頁面共用 [templates/admin/base_site.html](templates/admin/base_site.html)：Top Bar 提供 **5 個依權限動態顯示的一級分頁**（`📊 營運分析`、`🕹️ 遊戲管理`、`👥 會員與帳號`、`🧾 行為事件`、`📝 文字回饋`；其中 `遊戲管理` 內含 `遊戲目錄清單` ↔ `AI 變更稽核紀錄` 子分頁）、支援亮／暗／自動主題變數（`--ig-topbar-*`）與另開新分頁的「前台 ↗」連結。
  * `/admin/dashboard/` 為 **100% 全寬數據工作台**（6 KPI + 6 圖表 + 3 脫敏快照；依權限隱藏無權限的回饋圖表／快照）。
  * `Game`、`AdminActionProposal`、`UIEvent`、`Feedback` 四個清單頁均透過 [games/templatetags/ig_admin_tags.py](games/templatetags/ig_admin_tags.py) 將原生右側 `#changelist-filter` 收斂至搜尋欄右側單列中文下拉選單，並將 `新增` 按鈕收入 `.ig-module-header-actions`（避免負邊距跑版）。
  * 全站統一右下角浮動 AI 頭像（`#igAiFab`）與聊天視窗（`#igAiWidget`）：單一統一入口 `POST /admin/api/agent/chat/`（雙速混合 Router：Fast-Path 導覽＋純聚合圖表單輪 Context Prefetch＋SSE 串流＋Per-User 1／Global 4 併發保護）；在 `Game` 清單／編輯頁開放零個資沙盒合約診斷（`inspect_game_health`）與受控乾跑提案（`propose_game_update` → 純 DOM 差異確認卡 → 人工點擊 `commit`/`reject` + 樂觀鎖 + 雙軌唯讀稽核）；**登出自動清空金鑰與所有對話紀錄**。
  * 靜態資源版本號：修改 `admin_shell.*` 或 `dashboard.*` 時，記得同步遞增 [templates/admin/base_site.html](templates/admin/base_site.html) / [templates/admin/dashboard.html](templates/admin/dashboard.html) 上的 `?v=YYYYMMDD` 快取參數（本地 `DEBUG=True` 無 Manifest 雜湊）。

---

## 2. 常用開發與驗證指令（Windows PowerShell）

本專案使用位於 `.venv\` 的 Python 虛擬環境，並提供統一檢查腳本 [scripts/check.ps1](scripts/check.ps1)（完整測試分層、覆蓋率門檻與維護守則詳見 [TESTING.md](TESTING.md)）。

```powershell
# 統一檢查入口（自動強制記憶體 SQLite 與 config.settings_test，絕不誤動 Neon DB）
.\scripts\check.ps1 -Level quick   # ruff + node --check + 快速後端／靜態測試 + JS 單元
.\scripts\check.ps1 -Level full    # 加入 manage.py check、validate_games --strict、覆蓋率報告與四大安全模組 >= 90%
.\scripts\check.ps1 -Level e2e     # Playwright E2E 與 12 款 HTML5 遊戲執行期檢查

# 獨立執行後端 + 靜態守門測試（預設略過 e2e）
$env:DATABASE_URL='sqlite:///:memory:'
.\.venv\Scripts\python.exe -m pytest -q

# 僅執行安全與不變量測試 / 前端 JS 單元測試
.\.venv\Scripts\python.exe -m pytest -m security -q
npm run test:js

# Django 設定與遊戲目錄靜態安全驗證
$env:DATABASE_URL='sqlite:///:memory:'
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py validate_games --strict

# 資料庫遷移與冪等遊戲種子資料寫入（本地 SQLite，零 DB 遷移衝突）
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_games

# 啟動本機開發伺服器
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

> ⚠️ **安全提醒**：`pytest.ini` 已固定指向 [config/settings_test.py](config/settings_test.py)（記憶體 SQLite + `tests/conftest.py` 非 SQLite 立即中止防護）；手動執行 `manage.py` 驗證指令時仍**一律顯式設定** `$env:DATABASE_URL='sqlite:///:memory:'`。絕不可讀取或印出 `.env` 內容。

---

## 3. 關鍵檔案地圖 (Key File Map)

| 路徑 | 職責 |
| :--- | :--- |
| [config/settings.py](config/settings.py) | 環境切換（SQLite vs Neon `DATABASE_URL`）、WhiteNoise、Cookie 安全、密碼驗證器 |
| [config/urls.py](config/urls.py) | 全部 18 條 URL 路由定義（含 `/admin/` 依權限轉址、統一 `/admin/api/agent/chat/` 與提案 `commit`/`reject` API） |
| [games/models.py](games/models.py) | `Game`（含 `view_analytics` 權限與 `clean()` 分級／白名單驗證）、`Profile`、`UIEvent`、`Feedback`、`AdminActionProposal` |
| [games/constants.py](games/constants.py) | `RATING_PRESETS` SSOT、透過 `catalog.py` 載入 `ALLOWED_GAME_FILES`，定義 `GAME_CATEGORIES`、`CONTROLS_LABELS`、`TEST_PHASES` 與漸層檢查 |
| [games/catalog.py](games/catalog.py) | 讀取版控 `games_assets/catalog.json`、五重啟動期安全檢核、HTML5 規格書靜態檢查與第三方授權同步 |
| [games/views.py](games/views.py) | `shell()`、`allowed()`、`game_frame()`、`api_games()`、`api_access()`、認證 API 與共用 `parse_json_or_error()` |
| [games/analytics.py](games/analytics.py) | `admin_index_redirect()`（RBAC 轉址）、`receive_event()`、`receive_feedback()`、`export_feedback_csv()`、`dashboard()` |
| [games/analytics_queries.py](games/analytics_queries.py) | 共用零 SQL ORM 聚合、指紋快取 `build_view_fact()`（`CanonicalViewFact`）、PII 遮罩與 Spotlighting Nonce 封裝 |
| [games/agent_policy.py](games/agent_policy.py) | 集中式三角色 RBAC 權限矩陣、`can_view_event_analytics()`、`can_access_analytics()`、`ScopePolicy` 視圖與 Taint Isolation 守衛、安全導覽白名單 |
| [games/game_proposals.py](games/game_proposals.py) | 受控 `Game` 欄位白名單乾跑提案（`create_game_update_proposal`）、樂觀鎖 `commit`/`reject` 與 Django `LogEntry` 雙軌稽核 |
| [games/agent_tools.py](games/agent_tools.py) | 依 `ScopePolicy` 動態掛載之 Agent 工具集（導覽、遊戲捷徑、圖表／快照、沙盒健康度、`propose_game_update`） |
| [games/ai_gateway.py](games/ai_gateway.py) | 雙速混合 Router（Fast-Path + 單輪 Context Prefetch）、零依賴 Gemini SSE Gateway（`StreamConcurrencyLimiter(4, 1)`、`thoughtSignature` 保留、20s 預算）與 `LocalRuleAgentProvider` |
| [games/admin_agent_views.py](games/admin_agent_views.py) | `@staff_api_required`、`POST /admin/api/agent/chat/`（SSE/JSON）與 `proposals/<id>/commit/`、`reject/` 端點 |
| [games/admin.py](games/admin.py) | `GameAdmin`（動態白名單下拉）、`ProfileAdmin` 與唯讀稽核 `UIEventAdmin`、`FeedbackAdmin`、`AdminActionProposalAdmin` |
| [games/templatetags/ig_admin_tags.py](games/templatetags/ig_admin_tags.py) | `inline_filter_dropdowns`（中文下拉篩選）與 `ig_ai_ui_config`（安全布林旗標） |
| [games/management/commands/seed_games.py](games/management/commands/seed_games.py) | 讀取 `catalog.json` 執行兩階段無衝突冪等同步（不覆蓋後台編輯、自動相容既有 `legacy_pk` 與 Neon 資料庫） |
| [games/management/commands/scaffold_game.py](games/management/commands/scaffold_game.py) | 一鍵建立合規暗色 HTML5 遊戲骨架或匯入開源（MIT / Apache-2.0 / CC0）單檔並同步登錄 `catalog.json` |
| [games/management/commands/validate_games.py](games/management/commands/validate_games.py) | 批次檢查 `catalog.json`、五重檔案安全閘門、開源授權與 HTML5 遊戲合約（`--strict` / `--check-db`） |
| [config/settings_test.py](config/settings_test.py) | 測試專用 Django 設定（強制記憶體 SQLite、MD5 雜湊加速、關閉 Secure Cookie、`IGAMER_TESTING=1`） |
| [tests/](tests/) | 分層自動化測試套件（`static_guards/` 9 項靜態守門、`backend/` 16 領域 251 項 pytest、`js/` 12 項 `node:test`+jsdom、`e2e/` 20 項 Playwright 與 12 款遊戲執行期檢查；詳見 [TESTING.md](TESTING.md)） |
| [scripts/check.ps1](scripts/check.ps1) | 統一測試與品質檢查入口（`-Level quick \| full \| e2e`），內含四大安全模組覆蓋率 ≥ 90% 閘門 |
| [TESTING.md](TESTING.md) | 專案測試分層架構、命名與 Marker 規範、資料庫與 Mock 防護政策、覆蓋率門檻與開發回歸守則 |
| [games_assets/catalog.json](games_assets/catalog.json) | 唯讀 Git 版控遊戲目錄與安全白名單單一真相來源（含 `provenance` 授權溯源） |
| [games_assets/GAME_CONTRACT.md](games_assets/GAME_CONTRACT.md) | 標準化 i-Gamer HTML5 小遊戲開發、AI 批次產出與開源改寫匯入規格書 |
| [games_assets/THIRD_PARTY_NOTICES.md](games_assets/THIRD_PARTY_NOTICES.md) | 第三方開源改寫遊戲著作權與 SPDX 授權聲明清冊（由 CLI 自動維護） |
| [templates/index.html](templates/index.html) | 前台共用頁面殼層（去作業化暗色介面、RWD 橫向分類、頁尾回饋區與隱私說明、`#authDialog`、`#ratingDialog`） |
| [static/main.js](static/main.js) | 搜尋/聯想鍵盤無障礙/篩選/排序、詳情鍵盤指南、分級彈窗分流、劇院播放器、認證（登入/登出連動 `UITracker` 階段）與 `postJson` |
| [static/tracker.js](static/tracker.js) | `window.UITracker`、預設背景啟用（`igamer-tracker-v3` 輕量佇列、員工自動 `self_test`、400/403/409/413 防阻塞）、可見計時與重試邏輯 |
| [static/feedback.js](static/feedback.js) | `#siteFeedbackForm` 驗證、即時字數統計、評價膠囊高亮與送出至 `/api/feedback/`（自動帶入 `test_phase`） |
| [templates/admin/base_site.html](templates/admin/base_site.html) | 統一後台殼層（5 分頁 Top Bar、亮暗切換、掛載 AI widget；嚴格隔離登入頁與彈窗） |
| [templates/admin/includes/ig_ai_widget.html](templates/admin/includes/ig_ai_widget.html) | `#igAiFab`、`#igAiWidget`、共用遮罩 `#igAiModalBackdrop` 與歷史／設定懸浮彈窗 |
| [templates/admin/change_list.html](templates/admin/change_list.html) | 統一 `.ig-module-header`、`Profile`/`User` Sub-tabs、標頭新增鈕、單列下拉篩選（Game/UIEvent/Feedback） |
| [templates/admin/change_form.html](templates/admin/change_form.html) | 統一表單頁標頭（返回清單、唯讀徽章、Game 前台預覽新分頁與快照連結） |
| [templates/admin/dashboard.html](templates/admin/dashboard.html) | 100% 全寬數據工作台（6 KPI、6 圖表容器、3 脫敏快照） |
| [static/admin_shell.css](static/admin_shell.css) | 統一亮暗 Top Bar（`--ig-topbar-*`）、清單／表單卡片、下拉篩選、浮動／分割 AI 與懸浮彈窗樣式 |
| [static/admin_shell.js](static/admin_shell.js) | 單一統一入口 `/admin/api/agent/chat/` SSE 串流、純 DOM 安全 Markdown 與差異確認卡、依 `context_key` 隔離之近期 5 筆對話 `sessionStorage`、ResizeObserver 同步 `--ig-topbar-h`、懸浮彈窗焦點循環與登出清除 |
| [static/dashboard.css](static/dashboard.css) | 全寬分析工作台、6 KPI 響應式（含分割模式 `3×2`）與圖表／快照表格樣式 |
| [static/dashboard.js](static/dashboard.js) | 6 張 Chart.js 圖表、全數 `table.chart-table` 降級、遊戲健康度與回饋快照篩選排序、安全匯出與 `ig:dashboard-view-changed` 廣播 |

---

## 4. 後台 UI 分布與路由快速對照表

| URL | View / ModelAdmin | 模板 | 主要 JS / CSS | 權限守衛 | 關鍵 DOM ID / Class |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `/admin/` | `analytics.admin_index_redirect` | —（`302` → 依權限導向 `/admin/dashboard/` 或 `/admin/games/game/`） | — | `@staff_member_required` + `resolve_staff_landing_url` | 未登入導向 `/admin/login/` |
| `/admin/dashboard/` | `analytics.dashboard` | `admin/dashboard.html` | `dashboard.*`, `admin_shell.*` | `can_access_analytics`（`403`）；行為指標與 `snap_games` 另檢 `can_view_event_analytics`，回饋／事件另檢 `view_feedback`/`view_uievent` | `#igDashboardRoot`, `.ig-workspace-pane--full`, `.ig-kpi-strip`, `#igAiFab`, `#igAiWidget` |
| `/admin/dashboard/export/feedback/` | `analytics.export_feedback_csv` | CSV（UTF-8 BOM） | — | `games.view_feedback`（無權限 `403`） | PII 遮罩 + CSV 公式防護 |
| `/admin/games/game/` | `GameAdmin` | `admin/change_list.html` | `admin_shell.*` | `games.view_game` / `change_game` | `.ig-subtabs`（目錄 ↔ AI 稽核）、`.ig-search-filter-bar`、`.ig-filter-select`（`page_scope='game_changelist'`） |
| `/admin/games/game/<id>/change/` | `GameAdmin` | `admin/change_form.html` | `admin_shell.*` | Django `ModelAdmin` | `.ig-module-header--compact`, 前台遊戲頁 `target="_blank"`（`page_scope='game_changeform'`） |
| `/admin/games/adminactionproposal/` | `AdminActionProposalAdmin` (`ReadOnlyAdmin`) | `admin/change_list.html` | `admin_shell.*` | `games.view_adminactionproposal`（禁 add/change/delete） | `唯讀稽核` 徽章、`.ig-subtabs`、`.ig-filter-select` |
| `/admin/games/profile/` | `ProfileAdmin` | `admin/change_list.html` | `admin_shell.*` | `games.view_profile` | `.ig-subtabs`（會員年齡檔案 ↔ 帳號與員工權限） |
| `/admin/auth/user/` | `UserAdmin` | `admin/change_list.html` | `admin_shell.*` | `auth.view_user` | `.ig-subtabs` |
| `/admin/games/uievent/` | `UIEventAdmin` (`ReadOnlyAdmin`) | `admin/change_list.html` | `admin_shell.*` | `games.view_uievent`（禁 add/change/delete） | `唯讀稽核` 徽章、`.ig-search-filter-bar`、`.ig-filter-select` |
| `/admin/games/feedback/` | `FeedbackAdmin` (`ReadOnlyAdmin`) | `admin/change_list.html` | `admin_shell.*` | `games.view_feedback`（禁 add/change/delete） | `唯讀稽核` 徽章、`.ig-search-filter-bar`、`.ig-filter-select` |
| `/admin/login/`、`?_popup=1` | Django Admin 原生 | `admin/login.html` / 隔離殼層 | 僅基本樣式（**不載入** `admin_shell.js`） | 公開 / popup | **禁止**出現 `.ig-top-nav`、`#igAiFab`、`#igAiWidget`、`.ig-module-header`、`IG_PAGE_CONTEXT` |
| `POST /admin/api/agent/chat/` | `admin_agent_views.agent_chat_api` | SSE / JSON | `admin_shell.js` | `@staff_api_required` + `ScopePolicy` + `context_key` 綁定 + Taint Isolation | 統一雙速 Router（Fast-Path Nav + Prefetch + Tools） |
| `POST /admin/api/agent/proposals/<id>/commit/` (`reject/`) | `admin_agent_views.agent_proposal_commit_api` (`reject`) | JSON | `admin_shell.js` | `@staff_api_required` + 提案者本人 + 即時 `change_game` + TTL + OCC `base_hash` | 獨立人工確認套用端點（LLM 無法自行呼叫）+ 雙軌 Audit Log |

---

## 5. 不可違反的安全、隱私與架構不變量 (Critical Invariants)

1. **三層年齡分級防禦（`rating_level >= 12`）**：
   * [static/main.js](static/main.js) 的 `#ratingDialog` 分流只是 UX 引導，**不可取代後端驗證**。
   * [games/views.py](games/views.py) 的 `allowed(request, game)` 必須持續在 `/api/games/<pk>/access/`、`play()` 與 `game_frame()` 三處強制執行。
2. **遊戲資源檔名白名單與沙盒隔離**：
   * `ALLOWED_GAME_FILES` 必須由唯讀版控的 [games_assets/catalog.json](games_assets/catalog.json) 經 [games/catalog.py](games/catalog.py) 五重安全驗證建立（嚴禁由資料庫 `game.game_file` 或外部上傳動態放行）。
   * 前台 `<iframe id="gameIframe">` 必須維持 `sandbox="allow-scripts"`（禁止加入 `allow-same-origin`），搭配 `views.game_frame()` 的 `@xframe_options_sameorigin` 與 `_GAME_FRAME_CSP`。
3. **遙測預設啟用、員工自動分流與雙重欄位白名單**：
   * `UITracker` 預設於背景自動啟用並寫入 `UIEvent`（一般訪客／會員自動標記 `test_phase='live'`，登入員工帳號自動標記 `test_phase='self_test'`，登入切換階段時呼叫 `switchPhase()` 結算並輪換 `session_id`）；前台畫面不露出手動測試控制面板，頁尾提供匿名統計隱私聲明，僅保留 Console 除錯 API（`stop()` / `start()` / `setPhase()` / `switchPhase()`）。
   * 嚴禁記錄帳號、密碼、Email 或完整搜尋文字（搜尋僅記錄 `keyword_length` 與 `result_count`）。
   * 若新增追蹤欄位、頁面或事件類型，必須**同步更新** [static/tracker.js](static/tracker.js) 的 `ALLOWED_FIELDS` 陣列與 [games/analytics.py](games/analytics.py) / [games/analytics_queries.py](games/analytics_queries.py) 的白名單與淨化邏輯。
4. **事件冪等去重與稽核不可篡改**：
   * `receive_event()` 依 `event_id` 實作冪等：`event_id` 與所有欄位相同時回傳 `200 {duplicate: true}`；同 `event_id` 但內容相異時必須回傳 `409`。
   * [games/admin.py](games/admin.py) 中的 `UIEventAdmin` 與 `FeedbackAdmin` 必須維持繼承 `ReadOnlyAdmin`（禁止 add/change/delete）。
5. **真實認證與機密保護**：
   * 一律使用 Django Session 認證與 `X-CSRFToken` 標頭，不可改回 `localStorage` 模擬登入。
   * 絕不可提交 `.env`、`db.sqlite3`、`.venv/` 至 Git，亦不可在文件、測試報告或日誌中印出 `DATABASE_URL`、`SECRET_KEY` 或真實 API Key。
6. **Dashboard 無圖表套件降級能力**：
   * 修改 [static/dashboard.js](static/dashboard.js) 時，必須確保即使外部 Chart.js CDN 載入失敗，頁面仍能輸出完整的 HTML 數值表格（`table.chart-table`）。
7. **統一後台殼層隔離、浮動 AI 視窗與隱私邊界**：
   * [templates/admin/base_site.html](templates/admin/base_site.html) 中的 Top Bar 分頁（`.ig-top-nav`）、浮動 AI（`#igAiFab`、`#igAiWidget`、懸浮彈窗 `#igAiHistoryPanel`/`#igAiSettingsPanel`）與 `admin_shell.js` 必須嚴格包在 `not is_popup and has_permission and user.is_active and user.is_staff` 守衛內（絕不可外洩至 `/admin/login/` 或 `?_popup=1` 彈窗），且不可沿用 Django 原生 `#nav-sidebar`、`#toggle-nav-sidebar`、`#nav-filter` ID。
   * 所有 `[hidden]` 元素必須受到 CSS 保護（`display: none !important`），避免 `.ig-mini-btn` / `.ig-ai-float-modal` 等 `display: flex` 規則覆蓋 `hidden`。
   * [games/agent_policy.py](games/agent_policy.py)、[games/agent_tools.py](games/agent_tools.py) 與 [games/ai_gateway.py](games/ai_gateway.py) 嚴格實施三角色 RBAC 與 Taint Isolation：嚴禁將 `User`、`Profile`、`UIEvent.session_id`、`UIEvent.event_id` 納入脈絡或送往外部 Gemini API；文字回饋必經 `mask_pii()` 與單次隨機 Nonce Spotlighting 封裝，且與 `propose_game_update` 互斥；AI 僅可透過乾跑工具建立待確認 `AdminActionProposal`（絕不可直接 `Game.save()`），實際套用必須由原提案管理員點擊前端純 DOM Confirm Card 呼叫獨立 `commit` 端點並寫入雙軌不可變稽核紀錄（`AdminActionProposalAdmin` 維持繼承 `ReadOnlyAdmin`）；AI 輸出禁止使用 LaTeX，前端 `renderSafeMarkdown()` 與 Confirm Card 一律採純 DOM 建立（**零 `innerHTML`**）。
   * 選填 `X-Gemini-Api-Key` / `GEMINI_API_KEY` 只可透過 `x-goog-api-key` Header 傳送並受 `@sensitive_variables` 保護；登出時 `admin_shell.js` 必須清除 `sessionStorage.ig_gemini_api_key` 與所有 `ig_admin_ai_recent_v1:*` 對話快取。
   * **Caveat**：[templates/admin/change_list.html](templates/admin/change_list.html) 在非 popup 頁面覆寫停用了原生 `{% block object-tools %}`，改將新增鈕置於 `.ig-header-object-tools`；未來若有子模板覆寫 `{% block object-tools-items %}` 需改擴充標頭區。

---

## 6. 測試資料、雙環境（SQLite / Neon）與 Sub-Agent 驗證規範

### A. 建議保留的本地測試資料（SQLite 開發庫）
為加速本機介面檢視與自動化驗收，建議在本地 `db.sqlite3`（已列於 `.gitignore`，**勿提交**）固定維護以下測資：
* **帳號矩陣**：1 組 superuser（完整 5 分頁）、1 組僅有 `games.view_game` 的受限 staff（驗證細粒度權限隱藏）、1 組已滿 18 歲會員與 1 組未滿 12 歲會員（驗證三層年齡分級 `200` / `403`）。
* **遊戲資料**：執行 `manage.py seed_games`（14 款：12 款可玩白名單［3 原生 + 4 MIT 開源改寫 + 5 AI 原創］+ 2 款僅預覽）。
* **行為事件與回饋樣本**：涵蓋 `live`（一般使用）、`peer_test`（同儕測試）與 `self_test`（功能驗證／員工自測）之 `UIEvent` 與 `Feedback`（含 `like`/`dislike` 與模擬個資字串以驗證後台遮罩）。

### B. 雙資料庫環境測試準則（本地 SQLite vs 正式 Neon PostgreSQL）
* **本地 SQLite（開發、單元測試、UI 實測）**：
  * 所有 `pytest` / `scripts/check.ps1` 皆透過 [config/settings_test.py](config/settings_test.py) 與 `tests/conftest.py` 強制隔離於記憶體 SQLite 並封鎖非 localhost 對外連線；手動 `manage.py` 驗證指令一律使用 `$env:DATABASE_URL='sqlite:///:memory:'`。
  * 既定 E2E 與 12 款遊戲執行期驗證優先執行 `.\scripts\check.ps1 -Level e2e`；探索性手動瀏覽器實測時再建立獨立臨時 SQLite 檔，完成後停止伺服器並刪除。
* **Neon 雲端 PostgreSQL（部署後 Smoke Test）**：
  * 僅執行**非破壞性唯讀驗收**，確認：Render 部署狀態健康、靜態檔雜湊載入正常、`/admin/` 302 導向 `/admin/dashboard/`、亮／暗主題 Top Bar 對比、`Game`/`UIEvent`/`Feedback` 下拉篩選與 `新增 遊戲` 位置正常、受限帳號權限隔離、`UIEvent`/`Feedback` 禁增刪改、回饋快照與匯出 CSV 確實完成 PII 遮罩、前台 `12+`/`18+` 遊戲對訪客與未達齡會員仍回傳 `403`。
  * 如需在雲端建立 `self_test` 追蹤事件，務必清楚標記 `test_phase='self_test'`，避免混入正式 `peer_test` 分析。

### C. Sub-Agent 分工與操作規範

| 子代理類型 | 適用情境 | 操作權限與完成規範 |
| :--- | :--- | :--- |
| **`research`（唯讀審查）** | 程式碼審查、檢查 CSS `[hidden]` / z-index / 斷點、核對 `AGENTS.md` 安全不變量、評估重構風險 | **不啟動伺服器、不改檔案、不讀 `.env`**；依 Critical / Recommended / Optional 回報確切檔名與行號。 |
| **`browser`（Chrome DevTools）** | 使用者已同意 Chrome 遠端偵錯視窗時的互動式視覺驗證 | 若回報連線逾時（等待 "Allow remote debugging?"），**不要重試**，立即改用 Playwright 驗證或請使用者允許。 |
| **`playwright_verifier`（MCP 唯讀 QA）** | 探索性視覺微調、RWD 斷點檢視或尚未腳本化的新 UI 驗證（既定回歸請直接跑 `.\scripts\check.ps1 -Level e2e`） | 主代理先以隔離 SQLite 檔啟動 `--noreload` 伺服器（注意：修改 Python 檔後**必須重啟**）；子代理驗證完必須呼叫 `browser_close`；主代理收尾必須 `kill` 伺服器並刪除臨時 SQLite 檔；確認修好後應將關鍵斷言補入 `tests/e2e/`。 |

---

## 7. 常見擴充檢查清單 (Extension Checklists)

### 新增一款可遊玩的 HTML5 遊戲
1. 遵循 [games_assets/GAME_CONTRACT.md](games_assets/GAME_CONTRACT.md) 規格（單檔自包含 UTF-8、適配 `height: 500px` iframe 與全螢幕、`sandbox="allow-scripts"` 安全 `try/catch` 儲存、`e.preventDefault()` 防捲頁、`blur` 防卡鍵、零外部依賴）。
2. 執行 `manage.py scaffold_game --slug <slug> --title "<名稱>" ...` 自動建立骨架檔（或搭配 `--origin open_source_adapted --license MIT --source-url https://... --author "..." --import-html <path>` 匯入開源遊戲），並登錄至 [games_assets/catalog.json](games_assets/catalog.json)（[games/constants.py](games/constants.py) 啟動時會透過 [games/catalog.py](games/catalog.py) 五重安全驗證自動載入 `ALLOWED_GAME_FILES`，無須手改 `constants.py` 或 `views.py`）。
3. 執行 `manage.py validate_games --strict` 確認靜態合約、授權與安全閘門零錯誤，再執行 `manage.py seed_games`（冪等不覆蓋後台編輯、無須新增 DB migration）。
4. 若導入新的 `controls_type`，同步擴充 [static/main.js](static/main.js) 的 `renderVisualControls()` 分支；若新增遊戲分類，亦需同步更新 [templates/index.html](templates/index.html) 側邊欄與 [games/constants.py](games/constants.py) 的 `GAME_CATEGORIES`。

### 已知待辦與修改邊界提醒
* [DEBUG_LOG.md](DEBUG_LOG.md) 中記錄的 **Step 1（手機版 RWD 側邊欄橫向收合）** 已於前台改版中完成；尚待後續處理的項目為 **Step 7（`2048.html` 深色化、高度與計分調整）** 與 **Step 9（會員資訊頁）**。進行局部修復時請勿擅自涵蓋無關範圍。
* 修改 [static/main.js](static/main.js) 渲染資料庫文字至 `innerHTML` 時，建議比照 `summary` 與 `username` 使用 `escapeHtml()` 跳脫。
* `views.api_games()` 已同時支援 `sort=age` 與 `sort=rating`；若未來將列表切換為動態呼叫 `/api/games/`，可進一步評估後端分頁。
