# 歌詞靈動島 電腦版（Windows）

把網站的島放到桌面最上方，歌詞跟著電腦上正在播的歌走，節奏效果跟著實際的聲音跳。

- **歌曲和播放位置**：讀 Windows 媒體控制（按音量鍵時跳出來的那個播放資訊），Spotify 電腦版不用登入就讀得到；瀏覽器、其他播放器有接的也可以
- **歌詞**：照樣從 LRCLIB 抓
- **毛玻璃**：程式截島後面的畫面、模糊後當島的背景（Windows 內建的模糊不能做圓角，只能畫成方形）
- **簡體歌詞轉繁體**：用 OpenCC 的字典（repo 根目錄的 `zh-conv.js`）；Windows 給的歌名是繁體、LRCLIB 存簡體時，也會轉成簡體再找一次
- **節奏**：程式聽得到電腦正在放的聲音（`beat.py`），但效果對不上拍，目前先關掉
- **滑鼠**：只有島那一塊收滑鼠，旁邊的透明區域點下去是點到後面的視窗

## 使用

把 `LyricIsland.zip` 解壓縮，執行資料夾裡的 `LyricIsland.exe`（整個資料夾要放在一起，不能只拿 exe 出來）。右下角系統匣會多一個圖示，按右鍵：

| 選項 | 作用 |
|---|---|
| 開啟設定 | 開一個視窗，跟網站一樣選樣式、字體、效果，改完島會跟著變 |
| 島回到螢幕正上方 | 按住島可以拖到別的地方（放開時靠近正中間會對齊，下次開還在那裡），這個選項把它放回最上面正中間 |
| 沒在播放時隱藏島 | 暫停超過 30 秒就把島藏起來 |
| 毛玻璃 | 開著時島會從截圖、錄影裡消失（要截島後面的畫面，不能截到島自己）；關掉就改成深色底 |
| 開機自動啟動 | 登入 Windows 後自動開 |
| 重新載入 | 網站更新後想馬上用新版 |
| 結束 | 關掉 |

畫面用的是網站（`?app=1`），網站更新後重新開程式就是新版；沒有網路時用 exe 裡附的那份。
設定和紀錄在 `%APPDATA%\LyricIsland`（`log.txt` 是錯誤紀錄）。

## 自己打包

```powershell
conda create -n lyric python=3.12
conda activate lyric
pip install -r requirements.txt
.\build.ps1          # 產生 dist\LyricIsland\（整個資料夾）和 dist\LyricIsland.zip
```

開發時直接跑 `python lyric_island.py --local`（用 repo 裡的 index.html）。

| 檔案 | 內容 |
|---|---|
| `lyric_island.py` | 主程式：視窗、系統匣、給網頁呼叫的函式 |
| `media.py` | 讀 Windows 媒體控制、播放控制 |
| `backdrop.py` | 毛玻璃：截島後面的畫面、模糊 |
| `beat.py` | 擷取喇叭聲音、算能量和拍點（目前沒用到） |
| `gen_zh_conv.py` | 從 OpenCC 字典產生 `zh-conv.js` |
| `winutil.py` | 置頂、穿透滑鼠、開機啟動等 Windows API |

視窗用 pywebview 的 Qt 版（PySide6）。WinForms＋WebView2 版的「透明」底下其實會畫一塊深灰色，Qt 的半透明視窗才真的看得到後面；代價是檔案比較大（解壓後約 500 MB）。
