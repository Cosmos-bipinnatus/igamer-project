# i-Gamer 測試體系建置任務紀錄（單一真相來源）

> 本文件記錄本次「測試體系設計與實作」序列任務的完整規格、已確認決策、執行計畫、即時進度與交接資訊。每次完成一個小步驟皆即時更新，以支援隨時中斷並於新對話無縫接續。

---

## (a) 任務目標
為 `igamer-project` 建立可重複執行、分層清楚、具安全與覆蓋率防線的自動化測試體系、統一檢查入口與維護守則，涵蓋：
- 第 0 層：靜態安全與架構不變量守門
- 第 1 層：後端單元與整合測試（由單檔 `games/tests.py` 全面重寫並拆分至 `tests/backend/`）
- 第 2 層：前端 Vanilla JS 單元測試（`node:test` + `jsdom`）
- 第 3 層：Playwright 端到端測試與 12 款 HTML5 遊戲執行期檢查
- 統一驗證入口 `scripts/check.ps1` 與維護守則 `TESTING.md`（同步更新 `AGENTS.md` / `ARCHITECTURE.md` / `README.md`）

---

## (b) 已確認決策表

| 項目 | 已確認決定 |
|---|---|
| 實作範圍 | 第 0 層靜態守門、第 1 層後端（全面重寫）、第 2 層 JS 單元、第 3 層 E2E 與遊戲執行檢查、`scripts/check.ps1`、`TESTING.md` |
| 不在本次範圍 | 第 4 層部署後唯讀檢查（Render/Neon）、GitHub Actions CI |
| 後端測試工具 | `pytest` + `pytest-django` + `pytest-cov` + `ruff`（列於 `requirements-dev.txt`，不影響 Render 正式依賴） |
| E2E 測試工具 | Python Playwright（`pytest-playwright`，裝於同一 `.venv`） |
| 前端 JS 測試工具 | Node 內建 `node:test` + `jsdom`（`package.json` + 提交 `package-lock.json`） |
| 測試目錄位置 | 專案根目錄 `tests/`（含 `backend/`、`static_guards/`、`js/`、`e2e/`） |
| 舊 43 個測試處置 | 全面重寫為小而單一的測試，並以 `tests/MIGRATION_MAP.md` 100% 對照每個舊斷言；完成且覆蓋率 ≥ 舊基準後刪除 `games/tests.py` |
| 覆蓋率門檻 | 整體僅產生報告不強制失敗；安全關鍵 4 模組（`games/views.py`、`games/agent_policy.py`、`games/game_proposals.py`、`games/catalog.py`）各自要求 ≥ 90% |
| AI 與外部網路策略 | 全部用 Mock，絕不對外連線（含 E2E；AI 一律走 `LocalRuleAgentProvider` 或假 SSE） |
| 資料庫安全規則 | 一律在記憶體 SQLite 執行（`$env:DATABASE_URL='sqlite:///:memory:'` + `config/settings_test.py` + `conftest.py` 強制檢查），絕不可讀取/印出 `.env` 或連線 Neon |
| 同意的兩處正式程式碼改動 | 1. `config/settings.py`：`RUNNING_TESTS` 增加 `or os.environ.get('IGAMER_TESTING') == '1'`<br>2. `static/admin_shell.js`：IIFE 內公開 `window.IGSafeMarkdown = Object.freeze({ render: renderSafeMarkdown });` |

---

## (c) 完整實作計畫（步驟 0～8）

### 總則
照順序執行；每完成一個小步驟就更新本文件（勾選、寫明「下一步」、記錄遇到的問題）。所有 Python 指令都用 `.\.venv\Scripts\python.exe`，並加上 `$env:DATABASE_URL='sqlite:///:memory:'`。絕不可讀取或印出 `.env`，也不可連線 Neon。

### 步驟 0：建立 `TESTING_TASK_LOG.md`（專案根目錄）
建立本文件，包含 (a)–(h) 所有章節。

### 步驟 1：基礎設施
- `config/settings.py` 第 9 行改為 `RUNNING_TESTS = (len(sys.argv) >= 2 and sys.argv[1] == 'test') or os.environ.get('IGAMER_TESTING') == '1'`。
- 新增 `config/settings_test.py`：
  - 先 `import os; os.environ['IGAMER_TESTING'] = '1'`，再 `from .settings import *  # noqa`
  - `DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}}`
  - `PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']`
  - `STORAGES = {'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}}`
  - `SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = False`、`SECURE_SSL_REDIRECT = False`、`SECURE_HSTS_SECONDS = 0`
  - `CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}`
- 新增 `requirements-dev.txt`：`-r requirements.txt`、pytest、pytest-django、pytest-cov、ruff、pytest-playwright。安裝：`.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt`，再執行 `.\.venv\Scripts\python.exe -m playwright install chromium`。
- 新增 `pytest.ini`：
  - `DJANGO_SETTINGS_MODULE = config.settings_test`
  - `testpaths = tests`
  - `python_files = test_*.py`（舊的 `games/tests.py` 不被收集）
  - `addopts = -m "not e2e" --strict-markers`
  - markers：`security`、`slow`、`e2e`
- 新增 `tests/__init__.py`（視需要）和 `tests/conftest.py`：
  - `pytest_configure`：確認 `settings.DATABASES['default']['ENGINE']` 結尾為 `sqlite3`，否則 `pytest.exit('Refusing non-SQLite DB')`
  - autouse fixture：`cache.clear()`、`monkeypatch.delenv('GEMINI_API_KEY', raising=False)`
  - autouse 網路防護：monkeypatch `socket.socket.connect`，位址 host 不在 `{'127.0.0.1', 'localhost', '::1'}` 就拋 `RuntimeError`
  - 角色 fixture：`superuser`、`analyst`（view_analytics / view_uievent / view_feedback）、`game_manager`（只有 view_game / change_game）、`adult_member`（Profile 生日滿 18 歲）、`child_member`（未滿 12 歲）、`guest_client`（對照舊 `games/tests.py` setUp）
- 新增 `tests/factories.py`：純函式 `make_game` / `make_event` / `make_feedback` / `make_proposal`。
- `.gitignore` 加入 `node_modules/`、`.coverage`、`htmlcov/`、`.pytest_cache/`、`test-results/`、`.ruff_cache/`。
- 新增 `ruff.toml`：`line-length = 120`；`[lint] select = ["E", "F"]`、`ignore = ["E501"]`；`exclude = ["games/migrations", ".venv", "node_modules"]`。只修真正的 F 類錯誤；無行為改變修正記錄到本文件。
- 驗證：`pytest --collect-only -q` 成功執行。

### 步驟 2：盤點舊測試
- 建立 `tests/MIGRATION_MAP.md`：逐一列出 `games/tests.py` 43 個測試中的每個斷言（附行號和簡述），並保留「新測試 id」欄位，步驟 3 時填入。
- 量測舊覆蓋率基準：`coverage run --source=games manage.py test`，再 `coverage report`（整體與四個安全模組數字記下）。

### 步驟 3：重寫後端測試（`tests/backend/`）
- 每個測試只驗一件事，命名為 `test_<主體>_<條件>_<期望>`；能參數化的就用 `pytest.mark.parametrize`。
- 檔案：`test_auth.py`、`test_rating_access.py`、`test_game_frame_sandbox.py`、`test_telemetry_events.py`、`test_feedback_export.py`、`test_dashboard.py`、`test_rbac_matrix.py`、`test_admin_shell_isolation.py`、`test_agent_router.py`、`test_gemini_gateway.py`、`test_stream_limiter.py`、`test_proposals.py`、`test_catalog_security.py`、`test_commands.py`、`test_pii_masking.py`、`test_models.py`。
- 舊 `_FakeSSEResponse` 搬至 `tests/backend/fakes.py`。
- 管理指令輸出用 `stdout=io.StringIO()` 吞掉，避免雜訊。
- 安全相關測試標 `security`；超過 1 秒或使用真實執行緒的標 `slow`。
- 每寫完一個檔案就更新 `tests/MIGRATION_MAP.md` 與本文件。
- 驗證：`pytest tests/backend -q` 全數通過；`tests/MIGRATION_MAP.md` 每一列都已對應；`pytest --cov=games` 整體 ≥ 舊基準；四個安全模組各 ≥ 90%。

### 步驟 4：`tests/static_guards/test_invariants.py`（標 `security`）
1. `static/admin_shell.js` 不含 `innerHTML`、`outerHTML`、`insertAdjacentHTML`。
2. `templates/` 和 `static/` 都不含 `allow-same-origin`；`#gameIframe` 的 sandbox 恰為 `allow-scripts`。
3. `templates/index.html` 中 `tracker.js` → `main.js` → `feedback.js` 載入順序。
4. `templates/admin/base_site.html` 中 `ig_ai_widget` include 和 `admin_shell.js` 位於含 `is_popup` 與 `is_staff` 的 `{% if %}` 區塊內。
5. `static/admin_shell.css` 含 `[hidden]` 與 `display: none !important`。
6. `git ls-files` 不含 `.env`、`db.sqlite3`、`.venv/`。
7. `tracker.js` 的 `ALLOWED_FIELDS` 等於後端白名單常數。
8. 引用 `admin_shell.*`、`dashboard.*` 時帶 `?v=`。
9. 專案 `templates/` / `static/` 不出現 `nav-sidebar`、`toggle-nav-sidebar`、`nav-filter` ID。

### 步驟 5：JS 單元測試（`tests/js/`）
- `static/admin_shell.js`：於 `renderSafeMarkdown` 定義之後加上 `window.IGSafeMarkdown = Object.freeze({ render: renderSafeMarkdown });`。
- 根目錄 `package.json`：`{"private": true, "type": "module", "scripts": {"test:js": "node --test tests/js/"}, "devDependencies": {"jsdom": "^25"}}`，執行 `npm install`（提交 `package-lock.json`）。
- `tests/js/helpers.mjs`：JSDOM + 可設定狀態碼並記錄請求的假 `fetch` + `IGAMER_*` + `window.eval`。
- 測試檔：`tracker.test.mjs`、`safe_markdown.test.mjs`、`main.test.mjs`、`feedback.test.mjs`。
- 驗證：`npm run test:js` 通過；`node --check static/admin_shell.js` 通過。

### 步驟 6：E2E（`tests/e2e/`，標 `e2e`）
- `tests/e2e/conftest.py`：`DJANGO_ALLOW_ASYNC_UNSAFE=true`、`live_server`、`transactional_db`、`seed_games`、`login_as` cookie 注入、收集並斷言零 console error / pageerror、攔截非 live_server 請求。
- 測試檔：`test_guest_rating_flow.py`、`test_member_play.py`、`test_admin_roles_ui.py`、`test_dashboard_fallback.py`、`test_ai_confirm_card.py`、`test_games_runtime.py`（12 款可玩遊戲參數化）。
- 驗證：`pytest -m e2e` 全數通過。

### 步驟 7：`scripts/check.ps1`
- 參數 `-Level quick|full|e2e`（預設 `quick`）；強制記憶體 SQLite 與 `config.settings_test`；失敗立即印出步驟並 `exit 1`。
- `quick`：ruff + 5 JS `node --check` + `pytest -m "not e2e and not slow" -q` + `npm run test:js`。
- `full`：ruff + 5 JS `node --check` + `manage.py check` + `manage.py validate_games --strict` + `pytest -m "not e2e" --cov=games --cov-report=term-missing --cov-report=html` + 四大安全模組 `--fail-under=90` + `npm run test:js`。
- `e2e`：`pytest -m e2e`。

### 步驟 8：收尾
- `tests/MIGRATION_MAP.md` 100% 對應且覆蓋率 ≥ 基準後，刪除 `games/tests.py`。
- 新增 `TESTING.md`。
- 更新 `AGENTS.md`（§2、§3、§6C）、`ARCHITECTURE.md`、`README.md`。
- 最終執行 `scripts/check.ps1 -Level full` 與 `-Level e2e` 皆通過；確認 `git status` 無 `.env`、`db.sqlite3`、`node_modules`。
- 於本文件標記任務完成。

---

## (d) 進度勾選清單

### 步驟 0：進度文件
- [x] 建立 `TESTING_TASK_LOG.md`

### 步驟 1：基礎設施
- [x] 修改 `config/settings.py`（`RUNNING_TESTS` 支援 `IGAMER_TESTING=1`）
- [x] 新增 `config/settings_test.py`
- [x] 新增 `requirements-dev.txt` 並安裝套件與 Playwright Chromium
- [x] 新增 `pytest.ini`
- [x] 新增 `tests/conftest.py` 與 `tests/factories.py`
- [x] 更新 `.gitignore`
- [x] 新增 `ruff.toml` 並確認 `ruff check .`（僅修正 `manage.py:2` 的 `E401` 單行多 import，正式程式碼 0 個 F 類錯誤；其餘 20 項皆在待刪除之 `games/tests.py`）
- [x] 驗證 `pytest --collect-only -q` 通過

### 步驟 2：盤點舊測試
- [x] 量測舊 `games/tests.py` 覆蓋率基準並記入本文件與 `tests/MIGRATION_MAP.md`
- [x] 建立 `tests/MIGRATION_MAP.md`（43 個測試全部斷言清單）

### 步驟 3：重寫後端測試（`tests/backend/`）
- [x] `tests/backend/fakes.py`
- [x] `tests/backend/test_auth.py`
- [x] `tests/backend/test_rating_access.py`
- [x] `tests/backend/test_game_frame_sandbox.py`
- [x] `tests/backend/test_telemetry_events.py`
- [x] `tests/backend/test_feedback_export.py`
- [x] `tests/backend/test_dashboard.py`
- [x] `tests/backend/test_rbac_matrix.py`
- [x] `tests/backend/test_admin_shell_isolation.py`
- [x] `tests/backend/test_agent_router.py`
- [x] `tests/backend/test_gemini_gateway.py`
- [x] `tests/backend/test_stream_limiter.py`
- [x] `tests/backend/test_proposals.py`
- [x] `tests/backend/test_catalog_security.py`
- [x] `tests/backend/test_commands.py`
- [x] `tests/backend/test_pii_masking.py`
- [x] `tests/backend/test_models.py`
- [x] 驗證 `pytest tests/backend -q` 全數通過（251 passed in 6.25s）、`MIGRATION_MAP.md` 100% 對應、整體覆蓋率 87% ≥ 基準 83%、四大安全模組各 ≥ 90%（`views 94%`、`agent_policy 96%`、`game_proposals 90%`、`catalog 98%`）

### 步驟 4：靜態守門
- [x] 新增 `tests/static_guards/test_invariants.py`（9 項不變量，標 `security`）
- [x] 驗證 `pytest tests/static_guards -q` 通過（9 passed in 0.23s；`ruff check tests/` 通過）

### 步驟 5：前端 JS 單元測試
- [x] 修改 `static/admin_shell.js`（公開 `window.IGSafeMarkdown`）並通過 `node --check`
- [x] 新增 `package.json` 並 `npm install`（產生 `package-lock.json`）
- [x] 新增 `tests/js/helpers.mjs`
- [x] 新增 `tests/js/tracker.test.mjs`
- [x] 新增 `tests/js/safe_markdown.test.mjs`
- [x] 新增 `tests/js/main.test.mjs`
- [x] 新增 `tests/js/feedback.test.mjs`
- [x] 驗證 `npm run test:js` 通過（12 passed in 2.02s）

### 步驟 6：Playwright E2E
- [x] 新增 `tests/e2e/conftest.py`
- [x] 新增 `tests/e2e/test_guest_rating_flow.py`
- [x] 新增 `tests/e2e/test_member_play.py`
- [x] 新增 `tests/e2e/test_admin_roles_ui.py`
- [x] 新增 `tests/e2e/test_dashboard_fallback.py`
- [x] 新增 `tests/e2e/test_ai_confirm_card.py`
- [x] 新增 `tests/e2e/test_games_runtime.py`（12 款可玩遊戲參數化）
- [x] 驗證 `pytest -m e2e` 全數通過（20 passed in 19.21s；預設 `pytest -q` 通過 260 passed / 20 deselected in 3.88s）

### 步驟 7：統一檢查入口
- [x] 新增 `.coveragerc` 與 `scripts/check.ps1`
- [x] 驗證 `scripts/check.ps1 -Level quick`、`full`、`e2e` 皆通過（皆以 exit 0 結束）

### 步驟 8：收尾與文件
- [x] 確認對照表與覆蓋率後刪除 `games/tests.py`
- [x] 新增 `TESTING.md`
- [x] 更新 `AGENTS.md`（§2、§3、§6C）、`ARCHITECTURE.md`、`README.md`
- [x] 最終驗證 `scripts/check.ps1 -Level full` 與 `-Level e2e` 通過、`git status` 乾淨（無 `.env`、`db.sqlite3`、`node_modules`、`.coverage`、`htmlcov`）

---

## (e) 目前進度 / 下一步
- **目前進度**：**任務全部完成（步驟 0～8 全數勾選並通過最終驗證）**。
  - `.\scripts\check.ps1 -Level quick`：PASS（ruff + 5 JS 語法 + 260 pytest + 12 JS 單元測試）
  - `.\scripts\check.ps1 -Level full`：PASS（整體覆蓋率 `87%` ≥ 舊基準 `83%`；四大安全模組 `views 94%`、`agent_policy 96%`、`game_proposals 90%`、`catalog 98%` 全數 ≥ 90%；`validate_games --strict` 通過；`manage.py check` 通過）
  - `.\scripts\check.ps1 -Level e2e`：PASS（20 個 Playwright E2E 與 12 款 HTML5 遊戲執行期測試全數通過）
- **下一步**：無（可依需要直接提交變更至 Git）。

---

## (f) 問題與決策紀錄
- `ruff check .` 檢查結果：正式程式碼零 F 類錯誤；僅 `manage.py:2` 存在 `E401`（`import os, sys`），已做無行為改變之換行拆分；其餘 20 項皆位於將於步驟 8 刪除的 `games/tests.py`。
- E2E 與 Windows `live_server`：直接相容於記憶體 SQLite，無須切換暫存檔 SQLite。Chromium 161 針對 Django `contrib.admin` 內建 `RelatedObjectLookups.js` 會發出 `Permissions policy violation: unload`，已於 `tests/e2e/conftest.py` 精準排除該內建檔雜訊，同時對專案自有資源與遊戲維持嚴格零 console error / pageerror 斷言。

---

## (g) 需要回頭重新規劃的情況
- 安全關鍵模組（`games/views.py`、`games/agent_policy.py`、`games/game_proposals.py`、`games/catalog.py`）覆蓋率 < 90%，且補足需要修改正式程式碼。
- 發現舊斷言其實在驗證錯誤行為，或發現新的安全漏洞。
- `jsdom` 無法載入某支前端 JS（需要大量真實佈局 API）。
- Playwright 與 `live_server` 在 Windows 上無法運作，且暫存檔 SQLite 亦無法解決。
- 需要修改本計畫列出兩處以外的正式程式碼（不含 ruff F 類零行為改變修正）。

---

## (h) 現況基準（開始前實測）
- 舊測試套件：`games/tests.py` 共 43 個測試，全數通過（`OK`）。
- 執行耗時：`manage.py test`（記憶體 SQLite）約 62–86 秒；最慢為 `test_stage3_review_fixes_sse_crlf_read1_perms_and_ip_spoof`（12.238s），其餘慢測試多約 1.7–2.7s（主因為 PBKDF2 密碼雜湊）。
- 舊覆蓋率基準（不含 `migrations` 與 `tests.py`）：
  - **整體 `games/`**：`83%`（3390 stmts / 585 miss）
  - `games/views.py`：`83%`（242 / 42）
  - `games/agent_policy.py`：`88%`（223 / 26）
  - `games/game_proposals.py`：`76%`（270 / 66）
  - `games/catalog.py`：`77%`（247 / 56）
  - （附註：`games/management/commands/validate_games.py` 原為 `0%`，將於 `test_commands.py` 補測）
