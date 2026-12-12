# i-Gamer 專案 Debug 與 UX 修正日誌

## 基本資訊
* **紀錄日期**：2026-12-13
* **Git 分支 / 基準 Commit**：`main`（基準：`988a9b2`）
* **測試環境**：Windows / Django 本機開發伺服器（`http://127.0.0.1:8000/`）、Google Chrome `158.0.8127.108` + Chrome DevTools MCP

---

## 一、環境除錯紀錄（Chrome DevTools MCP 連線異常）
* **現象**：首次呼叫瀏覽器自動化工具時失敗，回報找不到 `C:\Users\user\AppData\Local\Google\Chrome\User Data\DevToolsActivePort` 與 `Unexpected server response: 403`。
* **成因分析**：
  1. Chrome 主程序（PID `9780`）以 `--no-startup-window /prefetch:5` 背景模式啟動，未帶 `--remote-allow-origins=*`。
  2. 開啟 `chrome://inspect/#remote-debugging` 後 `DevToolsActivePort`（Port `9222`）已產生，但帶有 `Origin` 標頭的 WebSocket 交握在彈出「允許遠端偵錯？」前即遭 Chrome 直接回傳 `HTTP/1.1 403 Forbidden` 攔截；此外沙盒內無權限讀取使用者 `AppData\Local\Google\Chrome\User Data`。
* **排除方式**：完整關閉 Chrome 背景程序後，改以 `"C:\Program Files\Google\Chrome\Application\chrome.exe" --remote-allow-origins=*` 重新啟動前景視窗並保持遠端偵錯開啟，連線恢復正常。

---

## 二、前期初訪測試與問題分析

### 1. 初訪實測摘要（訪客模式 ＆ `testuser_ux01`）
* **訪客瀏覽**：桌機版深色介面與分級徽章清楚，`2048`、`冰火姊妹：神殿探險`、`翻滾小球` 可直接遊玩且即時搜尋順暢；但出現以下體驗斷點：
  * 點擊 `12+`/`18+` 遊戲時，彈窗主按鈕仍顯示「我已了解分級規範，開始遊戲」，點擊後觸發 `GET /api/games/<id>/access/ [403]` 且缺乏前往登入引導；標題「`「18+ 限制級」`」出現孤字換行（`級」` 換至第二行）。
  * 手機尺寸（`375×812`）側邊欄未收合導致版面嚴重擠壓跑版。
  * 搜尋欄同時顯示瀏覽器原生 `×` 與自訂 `✕` 清除鈕；分類與標籤交叉篩選無結果時，空狀態擠在單欄且無重置鈕。
  * `2048` 內嵌畫面為亮米色且高度超出視窗、初始計分異於常規；詳情頁誤用動作/準心操作說明；卡片摘要截斷出現 `。...`／`！...`。
* **會員實測（`testuser_ux01`，生日 `1998-05-15`，`28 歲`）**：
  * 註冊彈窗缺少事前密碼規則提示，驗證失敗訊息（`400`）為淺白字體不夠醒目；缺少 `<label for>` 與 `autocomplete` 屬性。
  * 登入為 28 歲會員後，`12+`/`18+` 分級彈窗仍誤顯「⚠️ 此遊戲需要先登入…」；進入 `火力全開：特種交鋒` 與 `賽博滾球 3D` 後發現皆為靜態展示畫面（尚未提供 HTML5 遊戲內容），但列表/詳情無任何展示標示且工具列仍保留無作用的「重新開始／全螢幕」鈕。

### 2. 修正範圍決策
依影響程度拆分為 Step 1–9，本次採最小必要幅度依序實作 **Step 2、3、4、5、6、8**（彼此獨立，暫緩 Step 1 手機版 RWD、Step 7 `2048` 畫面與計分、Step 9 會員資訊頁）。

---

## 三、實作變更紀錄（Step 2、3、4、5、6、8）

### 修改檔案清單
* `templates/index.html`
* `static/main.js`
* `static/style.css`
* `games/management/commands/seed_games.py`
* 本機資料庫同步：`db.sqlite3`（未納入版控）已將 `Game(pk=5, title='2048')` 的 `controls_type` 更新為 `'PUZZLE_SLIDE'`

### 各 Step 實作細節
1. **Step 2 — 分級彈窗狀態與動線修正**
   * `templates/index.html`：為 `#ageVerifySection` 內提示 `<label>` 新增 `id="ageVerifyMessage"`。
   * `static/style.css`：調整 `.rating-header` 字級為 `17px` 並新增 `.rating-label-nowrap`（`white-space: nowrap`）防止「`級」`」換行；新增 `.age-verify-box.verified` 綠色驗證樣式與 `.btn-primary:disabled`。
   * `static/main.js`（`initiateGameLaunch`）：依登入與年齡狀態分流：訪客顯示「前往登入 / 註冊」直接關閉分級彈窗並開啟登入視窗（不觸發 403）；未達齡會員停用按鈕顯示「年齡未達標準」；合格會員顯示綠色「✅ 已驗證登入會員年齡（X 歲）符合本遊戲分級規範。」。
2. **Step 3 — 未開放遊玩遊戲的標示與工具列修正**
   * `static/style.css`：新增 `.card-cover-badges`、`.preview-badge`、`.preview-chip`。
   * `static/main.js`：`!game.game_url` 的遊戲於首頁卡片顯示「展示頁・尚未開放遊玩」與「查看展示」，詳情頁顯示 `🚧 展示頁・尚未開放遊玩` 與「👁️ 檢視展示畫面 (含分級提示)」，展示頁 `/play/` 顯示「展示預覽：」並隱藏「↻ 重新開始」與「⛶ 全螢幕」（僅保留「常駐分級標示」與「✕ 返回詳情」）。
3. **Step 4 — 註冊表單規則提示與錯誤視覺強化**
   * `templates/index.html`：為 4 個驗證欄位補齊 `<label for>`、`autocomplete` 屬性、密碼規則提示 `#passwordHint` 與 `role="alert"`。
   * `static/style.css` / `static/main.js`：登入模式隱藏 `#passwordHint` 並切換 `current-password`／`new-password`；新增 `.feedback-msg.error` 紅底框警示樣式與 `.feedback-msg.info`。
4. **Step 5 — 遊戲列表空狀態排版與重設按鈕**
   * `static/style.css` / `static/main.js`：新增 `.empty-state`（`grid-column: 1 / -1`）與「顯示全部遊戲」按鈕（`resetAllFilters()` 重置分類、搜尋字詞、標題與側邊欄選中項）。
5. **Step 6 — 搜尋欄清除鈕去重**
   * `static/style.css`：隱藏 `.search-box input[type="search"]::-webkit-search-cancel-button` 與 `::-webkit-search-decoration`，僅保留自訂 `#clearSearchBtn`。
6. **Step 8 — 遊戲操作說明與卡片摘要文案校正**
   * `static/main.js`：新增 `formatCardSummary()` 於截斷前移除尾端標點符號；`renderVisualControls()` 新增 `PUZZLE_SLIDE` 分支說明滑動合併與畫面方向鈕操作。
   * `games/management/commands/seed_games.py`：將 `2048`（`id: 5`）`controls_type` 由 `'SINGLE_WASD'` 改為 `'PUZZLE_SLIDE'`。

---

## 四、驗證與審查紀錄

### 1. 後端單元測試
* 指令：`.\.venv\Scripts\python.exe manage.py test`
* 結果：修改後與審查微調後皆執行通過（`Ran 10 tests` → `OK`）。

### 2. 獨立子代理程式碼審查
* 審查結論：**PASS**（確認未誤動 Step 1、Step 7、Step 9、追蹤或後端視圖；`node --check static/main.js` 與資料庫 `PUZZLE_SLIDE` 查詢皆正常）。
* 依審查建議完成之低風險微調：
  1. `initiateGameLaunch` 開頭重置 `verifyMsg.textContent = ''`，避免舊訊息殘留。
  2. `resetAllFilters()` 改以 `onclick` 屬性比對 `'全部'`，不依賴按鈕順序索引。
  3. `.preview-chip` 加上 `cursor: default`，避免靜態狀態標籤顯示手形游標。

### 3. 瀏覽器實機複測（`1280×800`，強制清除快取，測試帳號：`testuser_ux02` / `1998-05-15`）

| 項目 | 預期驗證結果 | 實測結果 | 狀態 |
| :--- | :--- | :--- | :---: |
| **Step 2** | 訪客可直接跳登入（無 403）；合格會員顯示綠色年齡通過；標題不折字。 | 訪客顯示「前往登入 / 註冊」且無 403；`testuser_ux02` 顯示綠色驗證框；「`18+ 限制級`」單行顯示。 | **PASS** |
| **Step 3** | 未實作遊戲標示展示狀態，展示頁隱藏無效工具列按鈕；可玩遊戲不受影響。 | 首頁/詳情/展示頁標示完整且隱藏無效鈕；`翻滾小球` 工具列與 `↻ 重新開始` 正常。 | **PASS** |
| **Step 4** | 顯示密碼規則，錯誤訊息高對比呈現，註冊與重登流程順暢。 | 顯示規則提示；輸入 `TestUser02!` 觸發醒目紅框錯誤；改用 `GamerPass#2026!` 自動登入並成功測試登出／重登。 | **PASS** |
| **Step 5** | 無結果時置中跨欄顯示，並可一鍵重設。 | `射擊遊戲` + `#雙人同樂` 觸發全寬空狀態，點「顯示全部遊戲」恢復 5 款遊戲。 | **PASS** |
| **Step 6** | 搜尋框僅出現單一自訂 `✕` 清除鈕。 | 輸入「小球」僅見右側單一自訂 `✕`，點擊可正常清除。 | **PASS** |
| **Step 8** | 卡片摘要無 `。...`／`！...`；`2048` 顯示滑動合併操作指南。 | 兩項文案皆正確呈現。 | **PASS** |

* **尚未處理項目（本次範圍外或留待後續）**：Step 1（手機版 RWD）、Step 7（`2048` 配色/高度/計分）、Step 9（會員資訊頁）、`/favicon.ico` 404 與 1 筆表單 label 提示。

---

## 五、手動複測指令與項目

### PowerShell 啟動與停止指令
```powershell
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```
（測試完成後於同一個終端機視窗按 `Ctrl + C` 停止伺服器；瀏覽器開啟 `http://127.0.0.1:8000/` 並建議以無痕或 `Ctrl + F5` 強制重整。）

### 手動驗證步驟
1. **首頁卡片與搜尋（Step 3、6、8）**：確認 `火力全開：特種交鋒`、`賽博滾球 3D` 有「展示頁・尚未開放遊玩」標示且摘要無 `。...`；搜尋框輸入文字後僅見單一 `✕` 按鈕。
2. **空狀態重置（Step 5）**：點左側 `🎯 射擊遊戲` 再點 `#雙人同樂`，確認空狀態跨欄置中並點「顯示全部遊戲」恢復全部遊戲。
3. **訪客轉註冊與表單提示（Step 2、4）**：以未登入狀態點 `火力全開：特種交鋒`「查看展示」，點「前往登入 / 註冊」跳轉後切至「免費註冊」，確認密碼規則提示；可先故意輸入近似帳號之密碼確認紅框錯誤提示，再完成註冊。
4. **會員驗證與展示／遊玩檢查（Step 2、3、8）**：登入成年會員後，點 `2048`「詳情說明」確認滑動操作指南；點 `火力全開：特種交鋒` 確認分級彈窗顯示綠色年齡驗證通過，進入展示預覽頁確認未顯示「重新開始／全螢幕」；另開 `翻滾小球` 確認正常遊玩與工具列運作。
