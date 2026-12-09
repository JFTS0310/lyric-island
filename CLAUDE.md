# 歌詞靈動島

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

## 程式在哪
- 示範專輯和歌詞：`ALBUMS`
- 行程：`events`、`parseImport()`、`importFromHash()`、提醒 `checkReminders()`
- 捷徑預設：`DEFAULT_LINKS`
- 島的位置與拖曳：`POS`、`applyPos()`、`movePos()`
- 使用者的設定存在 localStorage，鍵名都以 `lyricIsland.` 開頭
