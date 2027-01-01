# 歌詞靈動島 Lyric Island

螢幕上方一顆像 iPhone 動態島的膠囊，播歌時逐句顯示歌詞（一開始歌詞在螢幕左右兩側，也可以換成在島上）。這個網站是測試版，用來試樣式和互動，播放跟歌詞都是模擬的（歌詞是自己寫的示範歌詞）。

網站：https://jfts0310.github.io/lyric-island/

**English**: Lyric Island is a small island at the top of your Windows screen. It shows the lyrics of whatever the Spotify desktop app is playing (at the sides of the screen, or on the island), plus your schedule and shortcuts. It can also tell you when Claude Code is waiting for you, a download is done or your headphones are low, and other programs on your PC can send notifications and progress to it. Free, no login, no Premium. [Download LyricIsland.exe](../../releases/download/latest/LyricIsland.exe) and run it: it installs itself (no admin rights needed) and shows up in the Start menu. The browser may say it isn't commonly downloaded (⋯ → Keep → Keep anyway), and Windows may say it protected your PC (More info → Run anyway). To remove it: Windows Settings → Apps → Lyric Island → Uninstall.

電腦版（Windows 10、11，免費）：[下載 `LyricIsland.exe`](../../releases/download/latest/LyricIsland.exe) 打開就會裝好，開始功能表找得到。跟著 Spotify 電腦版播的歌顯示歌詞，不用登入，也不用 Premium（網頁版 Spotify、YouTube 不支援）。

- **可能會被擋兩次**：瀏覽器說「不常下載」，按「⋯」→「保留」，直到「仍要保留」；打開時 Windows 說「已保護您的電腦」，按「其他資訊」→「仍要執行」
- **開機自動開**：預設不會。設定的「程式」可以打開
- **更新**：版本 12 起，有新版時島上會說一聲，按一下就自動下載、換好、重開；11 以前的要自己下載換一次。只改到畫面的新功能不用下載，島上說「有新功能，按這裡換」，按一下就換好
- **裝在哪**：`%LOCALAPPDATA%\Programs\LyricIsland`，不用系統管理員。版本 13 以前就在用的，更新後島上會問一次要不要裝；不裝也照樣用
- **移除**：Windows 的「設定」→「應用程式」→「歌詞靈動島」→「解除安裝」，會問設定和行程要不要一起刪。沒有裝、直接執行的：右下角圖示按右鍵「結束」→ 刪掉 `LyricIsland.exe`

## 跟別的程式連動（電腦版，版本 15 起）

預設全部關著，要用哪個就到「設定 → 連動」打開哪個。

- **Claude Code**：在等你按允許或回答時，島右邊變成橘色的「○○ 在等你」，留到你處理完，點一下跳到那個視窗；做完了說一聲，沒看到的留數字；額度用完時寫幾點恢復，恢復了說一聲；正在跑時小圓換成對話圖示。不用改 Claude 的設定。島只問 Claude Code「誰在跑、誰在等」，停下來時再看對話檔最後一則是不是額度或錯誤訊息，對話內容不留、不送出去
- **藍牙耳機和電量**：接上、快沒電時說一次；滑過捷徑小圓，看得到連著的還剩多少
- **下載完成**：下載好說一次，點了打開資料夾
- **別的程式的通知**：選幾個程式，它們的 Windows 通知也放到島上
- **開會、專注模式時先不提醒**：重要的照樣跳，其他的結束後一次說
- **開放接口**：讓自己的程式在島上顯示通知、進度，或問一句等你按。Python 一行就能用，寫法在 [docs/api.md](docs/api.md)。只有這台電腦連得到、要有金鑰，不能執行指令、不能開檔案
- **讓電腦上的 Claude 看你打的行程**：在島上打的行程、待辦，這台電腦上的 Claude 也讀得到

行程也收別家的行事曆：Moodle、Canvas、Outlook、Todoist、iCloud 給的 iCal 網址，在「設定 → 行程」貼上就好。

## 可以測的東西

- **連動 Spotify**：在「Spotify、位置、捷徑、行程 → 連動 Spotify」貼上 Client ID 按「連接 Spotify」，島上就會顯示你 Spotify 正在播的歌和歌詞（歌詞來自 LRCLIB）。Client ID 的申請步驟寫在網頁上。Spotify 規定開發中的 app 擁有者要有 Premium，一個 Client ID 最多給 5 個人用，要先把對方的 Spotify email 加進 app 的 User Management

- **歌詞樣式**：往下捲選一個樣式，再打開「微調」改字體、顏色、動畫。示範桌面下緣可以換桌布，看文字顏色會不會自動變得看得清楚
- **展開**：滑鼠移到島上會展開，點一下可以固定展開
- **位置**：按住島可以拖到任何地方，放開時靠近邊緣或正中間會吸過去；島在左邊往右長、在右邊往左長、在下半部往上展開，左右兩顆小圓和彈出的面板也會跟著排到有空間的那一邊
- **沒播歌時選專輯**：展開島按 ■ 停止播放，再展開就能選專輯
- **行程**（島左邊的小圓）：直接打「明天 14:00 電子學考試」「週五下午3點半 交報告」就會加進去；「每週三 10:00-12:00 電子學」「每月 5 號 繳房租」這種重複的，下面會出現選單，選每天、每週、隔週、每月、每年，持續到某一天、幾週或永遠，整段公告貼進去可以一次加好幾件。時間到（和提前 10 分鐘）島會跳出提醒；考試、口試、報名、繳費這類會提早幾天開始說，而且留在島上，按了才收。其他的 12 秒自己收，想要也按了才收，在「設定 → 行程」打開「其他的行程也留著」。電腦版在你離開時跳的，回來會再說
- **待辦、計時**：在同一個小圓打「買牛奶」是待辦，打「25分 煮麵」是計時
- **調歌詞**（電腦版）：滑鼠移到島上按音符圖示，看整首歌詞、點一句跳過去；這首太早、太晚可以調，也可以換一份或不顯示
- **捷徑**（島右邊的小圓，滑過去就會跳出來）：預設放東海的學生資訊系統、tMail、iLearn、約用系統，可以自己增刪
- **英文、日文歌詞**：每個字體都配了英文和日文字體，日文歌會用日文字體（示範專輯裡有一首英文、一首日文）
- **英文介面**：介紹那一格的右上角可以切換中文／English；電腦版在設定的「程式」
- 選專輯、行程、捷徑可以在「Spotify、位置、捷徑、行程」裡關掉

行程、捷徑、位置和調好的樣式只存在你自己的瀏覽器裡（電腦版存在那台電腦），不會上傳到任何地方。電腦版要換電腦：設定的「程式」→「備份、換電腦」存成檔案，到另一台按「從檔案加入」。找歌詞時會把歌名、歌手送到 LRCLIB。

開發用：讓 Claude Code 把待辦排進行程的方式寫在 [CLAUDE.md](CLAUDE.md)。

## 回報意見

到這個 repo 的 [Issues](../../issues) 開一則，寫下：

- 用什麼電腦、什麼瀏覽器
- 哪個樣式、哪個功能怪怪的（可以附截圖）
- 「目前設定」裡的那段文字（按「複製設定」再貼上）
