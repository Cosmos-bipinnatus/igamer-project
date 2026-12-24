# TESTING.md — i-Gamer 測試體系與品質守則

本文件規範 `igamer-project` 的分層測試架構、執行方式、目錄與命名規則、資料庫安全防護、覆蓋率門檻，以及開發與 AI Agent 驗證流程。系統架構與不變量請搭配參閱 [AGENTS.md](AGENTS.md) 與 [ARCHITECTURE.md](ARCHITECTURE.md)。

---

## 1. 分層測試架構

| 層級 | 位置 | 工具 | 驗證重點 | 預估耗時 |
|---|---|---|---|---:|
| **第 0 層：靜態守門** | `tests/static_guards/test_invariants.py` + `ruff` + `node --check` + `validate_games --strict` | `pytest`、`ruff`、`node`、Django CLI | 零 `innerHTML`、無 `allow-same-origin`、腳本順序、staff/popup 隔離、`[hidden]` CSS、Git 防洩密、前後端 `ALLOWED_FIELDS` 一致、`?v=` 快取版本號、無原生 sidebar ID、遊戲合約 | < 2s |
| **第 1 層：後端單元與整合** | `tests/backend/`（16 個領域模組） | `pytest` + `pytest-django` + `pytest-cov` | 認證與頻率限制、三層年齡分級、遊戲沙盒 iframe、遙測白名單與冪等、回饋與 CSV 公式防護、Dashboard 聚合、三角色 RBAC 矩陣、後台隔離、AI Router、Gemini SSE Gateway、限流器、受控提案與雙軌稽核、遊戲目錄五重安全、管理指令、PII 遮罩、模型校驗 | ~4–6s |
| **第 2 層：前端 JS 單元** | `tests/js/*.test.mjs` | Node `node:test` + `jsdom` | `UITracker` 佇列／200 上限／階段切換／400·403·409·413 防阻塞／白名單、`IGSafeMarkdown` 純 DOM 防 XSS、`main.js` 跳脫與篩選排序、`feedback.js` 驗證與送出 | ~2s |
| **第 3 層：瀏覽器 E2E 與遊戲執行** | `tests/e2e/`（6 個模組） | Python `pytest-playwright` + `live_server` | 訪客 18+ 導流零 403、會員遊玩與未達齡停用、後台各角色分頁與 `[hidden]` 計算樣式、Chart.js CDN 斷線降級表格、AI 提案確認卡實際寫入、12 款可玩 HTML5 遊戲逐一載入零 Console/Page 錯誤與方向鍵防捲動 | ~20s |

---

## 2. 常用執行指令（Windows PowerShell）

### 統一檢查入口（推薦）
```powershell
# 快速回歸（開發中隨手跑：ruff + node --check + 快速後端/靜態測試 + JS 單元）
.\scripts\check.ps1 -Level quick

# 完整檢查（合併前必跑：加入 manage.py check、validate_games --strict、覆蓋率報告與四大安全模組 >= 90%）
.\scripts\check.ps1 -Level full

# 瀏覽器 E2E 與 12 款 HTML5 遊戲執行期檢查
.\scripts\check.ps1 -Level e2e
```

### 各層獨立執行指令
```powershell
$env:DATABASE_URL='sqlite:///:memory:'

# 預設 pytest（執行第 0 層靜態守門 + 第 1 層後端，自動略過 e2e）
.\.venv\Scripts\python.exe -m pytest -q

# 僅跑安全與不變量相關測試
.\.venv\Scripts\python.exe -m pytest -m security -q

# 僅跑 Playwright E2E
.\.venv\Scripts\python.exe -m pytest -m e2e -q

# 僅跑前端 JS 單元測試
npm run test:js

# 程式碼風格與靜態檢查
.\.venv\Scripts\python.exe -m ruff check .
```

### 初次建置開發測試環境
```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m playwright install chromium
npm install
```

---

## 3. 檔案放置、命名規則與 Marker

- **位置**：所有自動化測試統一置於根目錄 `tests/`，依層級分目錄：
  - `tests/static_guards/`：靜態安全與架構不變量守門
  - `tests/backend/`：Django 後端單元與整合測試（共用假物件置於 `tests/backend/fakes.py`）
  - `tests/js/`：前端 Vanilla JS 單元測試（檔名 `*.test.mjs`，共用載入器置於 `tests/js/helpers.mjs`）
  - `tests/e2e/`：Playwright 端到端與遊戲執行期測試
  - 共用 Fixture 置於 `tests/conftest.py`（角色：`superuser`、`analyst`/`ux_analyst`、`junior_analyst`、`game_manager`、`adult_member`、`child_member`、`guest_client`）；測試資料建立函式置於 `tests/factories.py`。
- **命名規則**：
  - Python 測試檔一律 `test_<domain>.py`，函式一律 `test_<主體>_<條件>_<期望>`（每個測試只驗證單一行為或單一權限矩陣）。
  - 凡多組邊界值或角色矩陣，優先使用 `@pytest.mark.parametrize`。
- **Marker（定義於 `pytest.ini`，啟用 `--strict-markers`）**：
  - `@pytest.mark.security`：安全、隱私、RBAC、分級、XSS/CSP/沙盒與靜態不變量測試。
  - `@pytest.mark.slow`：單一測試超過 ~1 秒或涉及真實執行緒／長時間串流者（`check.ps1 -Level quick` 會略過）。
  - `@pytest.mark.e2e`：Playwright 瀏覽器測試（預設 `pytest` 不執行，須顯式 `-m e2e`）。

---

## 4. 資料庫安全、Mock 與外部網路政策

1. **強制記憶體 SQLite 與 Neon 防護**：
   - `pytest.ini` 固定指向 `config.settings_test`，該設定強制 `DATABASES['default']` 使用記憶體 SQLite、停用 Secure Cookie、改用 `MD5PasswordHasher` 加速，並設 `IGAMER_TESTING=1`。
   - `tests/conftest.py` 於 `pytest_configure` 階段強制驗證資料庫引擎為 `sqlite3`，否則直接 `pytest.exit` 中止，杜絕誤連 `.env` 中的 Neon PostgreSQL。
   - 任何手動執行 `manage.py` 測試或驗證指令前，一律顯式設定 `$env:DATABASE_URL='sqlite:///:memory:'`；嚴禁讀取或印出 `.env`。
2. **全 Mock、絕不對外連線**：
   - `tests/conftest.py` 以 `autouse` fixture 清除 `GEMINI_API_KEY`、清空 Django cache，並攔截 `socket.socket.connect`（除 `127.0.0.1`、`localhost`、`::1` 外一律拋出 `RuntimeError`）。
   - `tests/e2e/conftest.py` 透過 `context.route('**/*')` 攔截並 `abort` 所有非 `live_server` 外部請求（含外部 CDN 與 Gemini API），同時驗證瀏覽器零 Console Error 與零 Uncaught Page Error。
   - AI 測試一律走 `LocalRuleAgentProvider` 或 `tests/backend/fakes.py` 的 `FakeSSEResponse` / `ChunkSSEResponse`。

---

## 5. 覆蓋率門檻

- 覆蓋率組態定義於 `.coveragerc`（`source = games`，排除 `games/migrations/*`）。
- **整體覆蓋率**：`scripts/check.ps1 -Level full` 產出終端機 `term-missing` 與 `htmlcov/` 報告，僅供檢視不設硬性失敗門檻（應維持不低於基準 `83%`）。
- **四大安全關鍵模組硬性門檻（各 ≥ 90%，未達標即失敗）**：
  1. `games/views.py`（三層年齡門禁、認證與頻率限制、遊戲 iframe 沙盒）
  2. `games/agent_policy.py`（集中式 RBAC、ScopePolicy、Taint Isolation、內部 URL 白名單）
  3. `games/game_proposals.py`（受控提案乾跑、OCC 樂觀鎖、TTL、雙軌稽核）
  4. `games/catalog.py`（五重遊戲資源安全驗證與 HTML5 合約檢查）

---

## 6. 開發與回歸守則

### 每修一個 Bug 必補一個回歸測試
- 修正任何功能或安全 Bug 時，必須在對應領域測試檔補上至少一個「修前必敗、修後必過」的回歸測試；安全類 Bug 須同時標註 `@pytest.mark.security`。
- 禁止用寬鬆斷言繞過失敗，亦不可刪除或弱化 `tests/static_guards/test_invariants.py` 任一守門規則。

### 常見變更的測試擴充清單
- **新增或修改 HTML5 遊戲**：
  1. 執行 `manage.py validate_games --strict`。
  2. 執行 `scripts/check.ps1 -Level e2e`，`tests/e2e/test_games_runtime.py` 會自動讀取 `games_assets/catalog.json` 對所有可玩遊戲參數化，驗證載入無 Console Error、iframe 沙盒屬性與方向鍵／空白鍵不捲動外層頁面。
- **新增或修改追蹤欄位（`UIEvent.data`）**：
  1. 同步更新 `static/tracker.js` 的 `ALLOWED_FIELDS` 與 `games/analytics.py` 的白名單。
  2. `tests/static_guards/test_invariants.py::test_tracker_allowed_fields_matches_backend_allowlist` 會自動驗證兩側完全一致。
  3. 同步於 `tests/backend/test_telemetry_events.py` 與 `tests/js/tracker.test.mjs` 補上邊界測試。
- **新增或修改後台權限／頁面／AI 工具**：
  1. 更新 `tests/backend/test_rbac_matrix.py` 的角色 × URL 矩陣。
  2. 若修改 `static/admin_shell.*` 或 `static/dashboard.*`，記得遞增模板上的 `?v=` 版本號（靜態守門會驗證 `?v=` 存在）。

---

## 7. AI Agent 驗證分工指引

| 驗證情境 | 首選工具 | 說明 |
|---|---|---|
| 日常程式碼修改後回歸 | `.\scripts\check.ps1 -Level quick` / `full` | 優先跑自動化測試與靜態守門，不需手動起站 |
| 驗證既定 E2E 流程或 12 款遊戲執行期 | `.\scripts\check.ps1 -Level e2e` | 可完全重現、零外部連線、自動斷言零 Console Error |
| 探索性視覺微調、RWD 斷點截圖、新 UI 實機審查 | `playwright_verifier`（MCP）或 `browser`（Chrome DevTools） | 僅針對尚未腳本化的互動或視覺細節；確認修好後應將關鍵斷言沉澱至 `tests/e2e/` |
