# 歌詞靈動島

**開始前先讀 `docs/handoff.md`**：之前在雲端對話裡做網頁版的背景、使用者的要求、做過的決定和還沒解決的事都在那裡。

單一檔案的靜態網頁（`index.html`），用 GitHub Pages 發布在 https://jfts0310.github.io/lyric-island/ 。改完 push 到 `main` 一兩分鐘後就會更新。目前是給同學測試的網頁版，之後會做成電腦程式。

## 幫使用者把要做的事排進島上的行程

網站沒有後端，行程存在使用者自己瀏覽器的 localStorage。要寫進去就產生一個「點開就匯入」的連結給使用者：

1. 把要做的事整理成 JSON 陣列，存成檔案（放在 repo 外面，例如 `/tmp/events.json`）：
   ```json
   [{"date": "2026-12-12", "time": "14:00", "title": "電子學考試", "note": "第 5、6 章"}]
   ```
   - `date`：`YYYY-MM-DD`；先用 `TZ=Asia/Taipei date` 確認今天日期，不要排在已經過去的日子
   - `time`：`HH:MM`（24 小時制）；沒有固定時間就給 `""`
   - `title`：20 字以內；`note` 可省略
   - 大的工作拆成幾筆，分散到不同天
2. 產生連結：`node scripts/island-link.mjs /tmp/events.json`
   - 加 `--replace`：先清掉原本所有行程再匯入（使用者要你整個重排時用）
   - 預設是加入；日期＋時間＋標題完全一樣的會略過
3. 把連結給使用者，點開後島上會跳出「加入了 N 筆」，左邊的行程小圓就看得到

連結格式是 `#add=<資料>` 或 `#replace=<資料>`，資料是 JSON 陣列的 base64url（也接受 URL 編碼的 JSON）。網站讀到後會把網址的 `#…` 清掉，重新整理不會重複匯入。

**不要把使用者的行程寫進 repo 或 commit**，這個 repo 是公開的。

## Spotify

- 純前端 PKCE 登入（`spLogin()`、`spHandleCallback()`），Redirect URI 是網站網址本身（`location.origin + location.pathname`）
- 預設 Client ID 放在 `SP_DEFAULT_CLIENT`；Spotify 開發模式一個 Client ID 最多 5 個人，擁有者要 Premium
- `spPoll()` 每 3 秒讀 `/me/player/currently-playing`，換歌時 `fetchLyrics()` 從 LRCLIB 抓有時間軸的歌詞
- Spotify 的 audio-features 新 app 拿不到，節奏效果還是模擬鼓點

## 介面語言、字體

- 介面文字用中文寫在 HTML 和程式裡，英文查 `EN` 表；程式裡的文字用 `T("中文", { 代入值 })`。新增介面文字時記得在 `EN` 補英文，比較長、含連結的段落用 `data-en` 放整段英文 HTML
- 會變動的區塊加 `data-dyn`，`translateDOM()` 就不會去翻；切換語言時 `applyUILang()` 會重畫這些區塊
- 歌詞字體：`FONT_PAIRS` 幫每個中文字體配英文和日文字體；`lineLang()` 判斷每一句的語言（假名多的歌整首當日文），日文句子用 `--fontJa`

## 程式在哪
- 示範專輯和歌詞：`ALBUMS`
- 行程：`events`、`parseImport()`、`importFromHash()`、提醒 `checkReminders()`
- 捷徑預設：`DEFAULT_LINKS`
- 島的位置與拖曳：`POS`、`applyPos()`、`movePos()`
- 使用者的設定存在 localStorage，鍵名都以 `lyricIsland.` 開頭
