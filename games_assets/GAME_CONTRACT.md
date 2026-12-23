# i-Gamer HTML5 小遊戲規格書（Game Contract）

本文件為 `igamer-project` 新增、批次產出（AI Coding Agent）與改寫匯入（開源 MIT / Apache-2.0 / CC0）HTML5 小遊戲之標準規格與驗收合約。

---

## 1. 檔案與命名規格
- 所有可遊玩小遊戲皆為**單一自包含 UTF-8 HTML5 檔案**，置於 `games_assets/<slug>.html`。
- 檔名須嚴格符合 `^[a-z0-9][a-z0-9_-]{0,63}\.html$`（禁止大寫、空白、子目錄斜線與 `..`）。
- 檔案大小建議 `<= 150 KB`（系統啟動期硬上限為 `512 KB`）。
- 必須於 `games_assets/catalog.json` 登錄；Django 啟動時由 `games/catalog.py` 執行五重路徑與內容驗證後建立不可變 `ALLOWED_GAME_FILES`，**無須修改 `constants.py` 或 `views.py`**。

## 2. 視口、500px iframe 與全螢幕 RWD 規格
- 必含 `<!DOCTYPE html>`、`<meta charset="UTF-8">` 與 `<meta name="viewport" content="width=device-width, initial-scale=1.0">`。
- `html, body` 設定 `width: 100%; height: 100%; margin: 0; overflow: hidden; user-select: none;`（不可出現內部捲軸）。
- 須同時適配：
  - 桌機劇院 iframe（寬 `760px～1100px` × 高 `500px`）
  - 窄螢幕／平板 iframe（寬 `360px～759px` × 高 `500px`）
  - 全螢幕模式（`100vw × 100vh`）
- 推薦使用 Flexbox 兩段式佈局：上方精簡 HUD（`min-height: 40px`）＋ 下方 `flex: 1; min-height: 0` 主舞台與等比縮放 Canvas（`max-width: 100%; max-height: 100%; aspect-ratio: ...`），避免使用 `position: fixed` 遮擋遊戲主體。

## 3. 深色主題與封面漸層規格
- 遊戲內視覺色票對齊主站 `static/style.css`：
  - 背景：`#0f141c`（或 `#0b0f19`）
  - 表面／HUD：`#18202c` / `#1f2937`，邊框 `#374151`
  - 主強調色：`#38bdf8`；文字 `#f3f4f6`；輔助文字 `#9ca3af`
  - 狀態色：成功 `#34d399`、警示 `#fbbf24`、危險 `#ef4444`
- `catalog.json` 的 `cover_gradient` 受 `GRADIENT_RE` 嚴格驗證：**僅允許 `linear-gradient(...)` 或 `radial-gradient(...)` 搭配 `#HEX` 色碼，禁止使用 `rgba(...)` / `hsl(...)` 內層括號與 `url(...)`**。

## 4. 鍵盤焦點、防捲頁與防卡鍵規格
- 凡監聽 `ArrowUp`、`ArrowDown`、`ArrowLeft`、`ArrowRight`、`Space`，必須在 `keydown` 呼叫 `e.preventDefault()`，防止外層主頁捲動。
- 監聽 `pointerdown` 主動呼叫 `window.focus()`，確保玩家點擊遊戲後即可鍵盤操作。
- 監聽 `window` `blur` 與 `document` `visibilitychange`，立即清空按鍵狀態集合（防卡鍵）並暫停即時動作迴圈。
- 動畫迴圈使用 `requestAnimationFrame` 搭配夾限 `dt`（`Math.min(0.05, ...)`），避免高更新率螢幕速度暴衝。

## 5. `sandbox="allow-scripts"` 與 CSP 安全規格
- 主站 `<iframe id="gameIframe">` 強制掛載 `sandbox="allow-scripts"`（**不加 `allow-same-origin`**），搭配伺服器 `_GAME_FRAME_CSP`：
  - `default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' data:; connect-src 'none'; form-action 'none'; frame-ancestors 'self'`
- **儲存空間防呆（必遵守）**：在 `sandbox="allow-scripts"` 的 opaque origin 下，直接存取 `localStorage` / `sessionStorage` 會拋出 `SecurityError`。所有最高分讀寫**必須**包在 `try { ... } catch (_) {}` 並提供記憶體 fallback（詳見 `scaffold_game` 產出之 `safeGet`/`safeSet`）。
- **零外部依賴與零主站耦合**：
  - 禁止外部 `http://` / `https://` / `//` 腳本、樣式、字體、圖片、音訊。
  - 禁止 `fetch()`、`XMLHttpRequest`、`WebSocket`、`navigator.sendBeacon`、`<form>`、`eval()`、`new Function()`、`<base>`。
  - 禁止存取 `window.parent`、`window.top`、`document.cookie` 或主站 `UITracker`。
  - 如需音效，僅限純 Web Audio API 合成（首次互動後解鎖並附靜音開關）。

---

## 6. 標準化工作流指令（Windows PowerShell）

### 流程 A：AI Coding Agent 批次產出新遊戲
```powershell
# 1. 建立標準暗色骨架與 catalog.json 登錄
$env:DATABASE_URL='sqlite:///:memory:'
.\.venv\Scripts\python.exe manage.py scaffold_game `
  --slug neon_dodge `
  --title "霓虹閃避戰" `
  --en-title "Neon Dodge" `
  --category "休閒趣味" `
  --controls SINGLE_WASD `
  --rating-level 0 `
  --tags "反應力,霓虹,閃避" `
  --cover-gradient "linear-gradient(135deg, #0ea5e9, #6366f1)" `
  --description "在霓虹能量場中閃避雷射障礙並收集核心分數。"

# 2. 在 games_assets/neon_dodge.html 實作遊戲邏輯（保留 safeStorage / preventDefault / blur）

# 3. 執行靜態合約與安全白名單嚴格驗證
$env:DATABASE_URL='sqlite:///:memory:'
.\.venv\Scripts\python.exe manage.py validate_games --strict

# 4. 冪等同步至本機 SQLite 並跑完整單元測試
.\.venv\Scripts\python.exe manage.py seed_games
$env:DATABASE_URL='sqlite:///:memory:'
.\.venv\Scripts\python.exe manage.py test
```

### 流程 B：改寫匯入 GitHub 開源 HTML5 小遊戲（MIT / Apache-2.0 / CC0）
1. 確認來源專案授權屬於允許之 SPDX 清單：`MIT`、`Apache-2.0`、`CC0-1.0`、`BSD-2-Clause`、`BSD-3-Clause`、`ISC`、`Unlicense`（嚴禁 GPL / AGPL / CC-BY-NC / 無授權專案）。
2. 執行匯入與即時合規掃描：
   ```powershell
   $env:DATABASE_URL='sqlite:///:memory:'
   .\.venv\Scripts\python.exe manage.py scaffold_game `
     --slug classic_snake `
     --title "經典貪食蛇" `
     --en-title "Classic Snake" `
     --category "休閒趣味" `
     --controls SINGLE_WASD `
     --origin open_source_adapted `
     --license MIT `
     --author "Original Author" `
     --source-url "https://github.com/example/snake-html5" `
     --import-html "C:\path\to\snake.html"
   ```
3. 依終端機列出的 `[MUST FIX]` 清單移除外部 CDN、補上 `viewport` / `preventDefault` / `try-catch` `localStorage` 與暗色樣式，再跑 `manage.py validate_games --strict`（`THIRD_PARTY_NOTICES.md` 會自動同步更新）。
4. 提交 Git 並推送部署；Render `build.sh` 會自動執行 `python manage.py seed_games` 完成無衝突冪等入庫（不覆蓋後台已編輯欄位、無須新增 DB migration）。
