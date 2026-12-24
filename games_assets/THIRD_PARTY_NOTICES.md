# Third-Party Open-Source Game Notices

本文件記錄 `games_assets/` 中由開源 HTML5 小遊戲改寫匯入（`origin: "open_source_adapted"`）之第三方著作權與授權聲明。

## 授權合規政策
- **允許匯入之 SPDX 授權**：`MIT`、`Apache-2.0`、`CC0-1.0`、`BSD-2-Clause`、`BSD-3-Clause`、`ISC`、`Unlicense`。
- **禁止匯入**：`GPL*`、`AGPL*`、`CC-BY-NC*`、未標示授權條款或來源不明之程式碼。
- 所有匯入遊戲必須於 `games_assets/catalog.json` 的 `provenance` 欄位完整登錄 `license`、`source_url`（`https://...`）與 `author`，並由 `manage.py scaffold_game` / `sync_third_party_notices()` 自動更新下表。

## 第三方開源遊戲清冊

<!-- BEGIN_OSS_GAMES -->
| 遊戲名稱 | 檔案 | 原作者 | 授權條款 | 原始來源 | 改寫備註 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 經典貪食蛇 | `oss_snake.html` | Jason D. Straughan | `MIT` | https://github.com/JDStraughan/html5-snake | 移除外部相依與淺色樣式，改為 i-Gamer 深色主題、500px iframe 零捲軸自適應畫布、沙盒安全儲存、防捲頁與失焦暫停 |
| 經典俄羅斯方塊 | `oss_tetris.html` | Jake Gordon | `MIT` | https://github.com/jakesgordon/javascript-tetris | 移除 stats.js 與外部相依，保留 16-bit 位元遮罩方塊與 4-bag 隨機機制，改為深色主題、單檔自包含 Canvas、沙盒安全儲存與防卡鍵暫停 |
| 經典踩地雷 | `oss_minesweeper.html` | Ayman Bagabas | `MIT` | https://github.com/aymanbagabas/jsminesweeper | 整併為單檔 UTF-8 HTML5 Canvas 版本，移除外部相依、改為深色主題與 500px iframe 零捲軸佈局，支援難度切換、鍵鼠雙控與沙盒安全最佳秒數儲存 |
| 小行星射擊 | `oss_asteroids.html` | Doug McInnes | `MIT` | https://github.com/dmcinnes/HTML5-Asteroids | 移除 jQuery 與外部 WAV/JS 資源，改為純 Vanilla JS 單檔與 Web Audio API 合成音效、深色霓虹向量風格、500px iframe 自適應、沙盒安全儲存與防卡鍵機制 |
<!-- END_OSS_GAMES -->

## MIT License 標準授權條款（適用於上表所列 MIT 專案）

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
