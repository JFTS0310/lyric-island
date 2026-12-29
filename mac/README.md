# 歌詞靈動島 macOS 版（測試中）

跟網站、Windows 版用同一份 `index.html`。這裡只有外殼：透明視窗、讀 Spotify、選單列圖示。需要 macOS 14 以上、Apple 晶片。

## 打包

```bash
mac/build.sh        # 編譯並放到 ~/Applications/LyricIsland.app
```

只要 Xcode Command Line Tools。每次重新打包，系統可能會再問一次能不能控制 Spotify（簽章是臨時的）。

## 用法

- 第一次打開，系統會問能不能控制 Spotify，要按「允許」。按錯了到「系統設定 → 隱私權與安全性 → 自動化」打開
- 選單列的音符圖示，或在島上按右鍵：播放、設定、藏起來、登入時自動啟動、結束
- 紀錄在 `~/Library/Logs/LyricIsland.log`，不寫歌名和網址

## 檔案

| 檔案 | 內容 |
|---|---|
| `Sources/main.swift` | 主程式：視窗、選單、載入網頁、沒網路時用附的那份 |
| `Sources/Windows.swift` | 透明視窗的類別、網頁和程式互相呼叫 |
| `Sources/Api.swift` | 網頁叫得到的函式，格式跟 `app/lyric_island.py` 的 `Api` 一樣 |
| `Sources/Spotify.swift` | 用 Apple Event 讀歌、控制播放、音量 |

## 還沒做

毛玻璃（現在是深色底）、Google 日曆和別家的 iCal、連動（Claude Code、藍牙、下載、通知）、全螢幕時不提醒、字體存到電腦、自動更新、給別人用的簽章。網頁裡寫給 Windows 的說明文字也還沒換。

## 開發

- `open ~/Applications/LyricIsland.app --args --local`：用打包時附的網頁，不連網站
- `open --env LYRIC_DEBUG=資料夾 …`：在資料夾放 `eval`（設定視窗是 `seteval`），內容當 JS 跑，結果在 `eval.out`；內容是 `!shot` 會存畫面 `eval.png`；`!mouse x y` 假裝滑鼠移過去
