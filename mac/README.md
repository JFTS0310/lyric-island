# 歌詞靈動島 macOS 版（測試中）

跟網站、Windows 版用同一份 `index.html`。這裡只有外殼（透明視窗、讀 Spotify、選單列圖示）和 Mac 專用的 `mac.js`。需要 macOS 14 以上、Apple 晶片。

## 打包

```bash
mac/build.sh        # 編譯並放到 ~/Applications/LyricIsland.app
```

只要 Xcode Command Line Tools。簽章是臨時的，但指定只認識別碼，所以換新版通常不用重新允許控制 Spotify。

## 用法

- 第一次打開，系統會問能不能控制 Spotify，要按「允許」。按錯了到「系統設定 → 隱私權與安全性 → 自動化」打開
- 選單列的音符圖示，或在島上按右鍵：播放、複製歌名、設定、藏起來、全螢幕時隱藏、登入時自動啟動、結束
- 歌詞在白色視窗上看不清：設定 → 字體、動畫 → 兩側歌詞加深色描邊
- 紀錄在 `~/Library/Logs/LyricIsland.log`，不寫歌名和網址

## 檔案

| 檔案 | 內容 |
|---|---|
| `Sources/main.swift` | 主程式：視窗、選單、載入網頁、沒網路時用附的那份 |
| `Sources/Windows.swift` | 透明視窗的類別、網頁和程式互相呼叫 |
| `Sources/Api.swift` | 網頁叫得到的函式，格式跟 `app/lyric_island.py` 的 `Api` 一樣 |
| `Sources/Gcal.swift`、`gcal.js` | 行事曆：抓 iCal 網址、整理成行程，規則和輸出跟 `app/gcal.py` 一樣。改了要跑 `python mac/tests/run.py`，拿 `app/tests/test_gcal.py` 和亂數日曆對答案 |
| `vendor/ical.js` | [ical.js](https://github.com/kewisch/ical.js) 2.2.1（MPL-2.0），展開重複的活動 |
| `Sources/Updater.swift` | 自動更新：抓 `mac-latest` Release，核對後換掉自己；新版打不開會放回舊的 |
| `mac.js` | 網頁載入後才加的：Mac 的說明文字、多的兩個開關、沒授權時的提示。改 `index.html` 時要留意它用到的東西 |
| `release.sh` | 發布新版 |
| `Sources/Spotify.swift` | 用 Apple Event 讀歌、控制播放、音量 |

## 還沒做

毛玻璃（現在是深色底）、Google 日曆和別家的 iCal、連動（Claude Code、藍牙、下載、通知）、全螢幕時不提醒（可以整個隱藏）、字體存到電腦、給別人用的簽章。

## 發布

`mac/Info.plist` 的兩個版本加一、存進 git，再跑 `mac/release.sh`（`--dry` 只打包）。裝過的人會看到「程式有新版」。

## 開發

- `open ~/Applications/LyricIsland.app --args --local`：用打包時附的網頁，不連網站
- `open --env LYRIC_DEBUG=資料夾 …`：在資料夾放 `eval`（設定視窗是 `seteval`），內容當 JS 跑，結果在 `eval.out`；內容是 `!shot` 會存畫面 `eval.png`；`!mouse x y` 假裝滑鼠移過去
- 再加 `--env LYRIC_UPDATE_BASE=http://127.0.0.1:8931/`：從本機試更新（只有開發模式有效）
- 開發模式的日曆放在 `$LYRIC_DEBUG/data`，剪貼簿也用另一個，不會動到自己的；`--env LYRIC_ICS_BASE=http://127.0.0.1:8932/` 用本機的假日曆
