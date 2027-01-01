# 開放接口：從別的程式送東西到島上

島開著的時候，這台電腦上的程式可以：

- 在島上說一聲（跑完了、出錯了）
- 顯示進度（63%，剩 18 分）
- 問一句，等你按了再繼續
- 加行程、待辦、計時，看接下來的行程
- 看現在播的歌和歌詞，播放、暫停、換歌

用 Python 的話直接看 [island.py](#python用-islandpy最省事)，一行就能用。其他語言送 HTTP 請求就可以。

## 打開

島的「設定 → 連動」，打開「開放接口」。預設是關的，關著的時候沒有任何程式連得到。

## 埠和金鑰

打開之後，這兩樣寫在這個檔案裡：

```
%APPDATA%\LyricIsland\link.json
```

```json
{"v": 1, "on": true, "port": 47771, "key": "你的金鑰"}
```

| 欄位 | 說明 |
|---|---|
| `on` | 接口現在開著嗎。島關掉、接口關掉時是 `false`；島當掉、直接關機時來不及改，連不上就當作沒開 |
| `port` | 埠。平常是 47771，被別的程式用掉時會換一個，所以自己寫程式時從這裡讀 |
| `key` | 金鑰，一串 43 個字。每個請求都要帶，沒帶或帶錯不會理你 |

金鑰等於密碼，不要貼到網路上，也不要放進 git。不小心外流了，在設定頁按「換一把金鑰」，舊的馬上不能用。

## 叫 Claude 幫你接（不用會寫程式）

有裝 Claude Code 的話，打開「開放接口」後把這段貼給它。它會列選項問你要接什麼，也會看你在做什麼，幫你想幾個，選好就幫你接：

```
幫我把這台電腦上的東西接到「歌詞靈動島」。它是螢幕上的小程式，可以顯示通知、進度和按鈕。照順序做：

1. 先讀完說明，用 curl 抓全文：https://jfts0310.github.io/lyric-island/docs/api.md 。Python 用現成的 https://jfts0310.github.io/lyric-island/scripts/island.py ，抓下來放在要用的程式旁邊，不要自己重寫；它會自己讀金鑰。先跑 python island.py state 看連不連得到，連不上就請我打開島的「設定 → 連動 → 開放接口」，等我開好再繼續。別的語言要用金鑰時才讀 %APPDATA%\LyricIsland\link.json，不要印出來，也不要寫進程式或 git。

2. 用選單一次問我這四題（不能跳選單就編號列出來），等我選完再動手：
第一題，常用的，要接哪些（可複選）。就列這四個：
- 跑很久的程式：島上看得到進度，做完或出錯說一聲
- 程式要我決定時：島上跳按鈕，我按了才繼續
- 加行程、待辦、計時：我跟你說一句，你幫我加好
- 傳東西到 Discord 後：島上跳按鈕，按了就打開 Discord
第二題，你看我可能還需要什麼（可複選）。你自己想 3～4 個，適合我的排前面。先看這個資料夾、CLAUDE.md 和你記得的事，看我平常在做什麼；別的資料夾不要翻。每個都寫清楚什麼時候跳、島上寫什麼，要真的做得到，不要跟第一題重複。這些島自己就會，不要列：Claude Code 在等我或做完了、藍牙電量、下載完成、別的程式的 Windows 通知、日曆提醒。看不出我在做什麼，就先問我平常用電腦做什麼，再想。
第三題，怎麼提醒（選一個）：說一聲就好，幾秒後收起來／留在島上，我不按就不收
第四題，用在哪裡（選一個）：只有這個資料夾／整台電腦，以後每個 Claude Code 對話都照做
我選了加行程的話，再單獨問一題，行程放哪裡（選一個）：Google 日曆，手機也看得到（建議）／只放在島上，只有這台電腦看得到。CLAUDE.md 已經寫了放哪裡，就照它，不用問。

3. 照我選的接好。行程放 Google 日曆的，用你的 Google 日曆工具加，不要用島的 add；沒有這個工具就帶我接上。島要看得到，島的「設定 → 行程」也要連上 Google 日曆，沒連就帶我連。待辦、計時照樣放島上。留在島上的，通知用 stay=True，要等我選的用 timeout=None，不要自己定時重跳；這要島的版本 17，state 印出來的 version 比較小，就先請我到島的「設定 → 程式」按更新。要改我原本的程式或設定，先說要改哪裡，我說好才改。以後的對話也要照做的，寫成一小段「歌詞靈動島」放進 CLAUDE.md：選這個資料夾就放這裡的，選整台電腦就放 ~/.claude/CLAUDE.md，island.py 也改放 ~/.claude/island/。只加這一段，原本的內容不要動，寫之前先給我看。缺什麼（例如 Discord 的 Webhook）就一步一步帶我弄。
4. 每接好一個，就真的在島上跳一次，問我有沒有看到。沒看到就找原因修好。
5. 最後用白話告訴我：每一個以後怎麼用、你放了哪些檔案在哪裡、不想要了怎麼拿掉。選整台電腦的話，提醒我已經開著的對話要重開才會照做。
```

設定頁的「怎麼用 → 複製要貼的話」就是這段。在你平常做事的資料夾裡貼，它想的會比較準。

## 5 分鐘上手

三段都是送一則通知，貼上去跑，島的右邊會出現「跑完了」。設定頁的「複製範例」給的就是這三段。

### curl

把 `你的金鑰` 換成 link.json 裡的 `key`（設定頁複製的已經填好）。命令提示字元、PowerShell、Git Bash 都能貼：

```sh
curl.exe http://127.0.0.1:47771/v1/notify -H "Authorization: Bearer 你的金鑰" -H "Content-Type: application/json" -d "{'title':'跑完了','text':'花了 12 分'}"
```

- 要寫 `curl.exe`。在 PowerShell 5.1 裡，`curl` 是另一個指令的別名。
- JSON 本來要用雙引號，但 Windows 的命令列會把雙引號吃掉，所以這個接口也收整段用單引號的寫法。文字裡面要用到引號時，改用 PowerShell 或 Python。

### PowerShell

金鑰和埠自己從檔案讀，不用改：

```powershell
$link = Get-Content "$env:APPDATA\LyricIsland\link.json" -Raw | ConvertFrom-Json
$body = @{ title = "跑完了"; text = "花了 12 分" } | ConvertTo-Json
Invoke-RestMethod "http://127.0.0.1:$($link.port)/v1/notify" -Method Post -Headers @{ Authorization = "Bearer $($link.key)" } -ContentType "application/json; charset=utf-8" -Body $body
```

- `charset=utf-8` 不能省，少了它中文會變成問號。
- 存成 `.ps1` 檔的話，編碼要選「UTF-8 (具有 BOM)」，不然 PowerShell 5.1 會讀成亂碼。

### Python

不用裝套件：

```python
import http.client, json, os

with open(os.path.expandvars(r"%APPDATA%\LyricIsland\link.json"), encoding="utf-8") as f:
    link = json.load(f)
c = http.client.HTTPConnection("127.0.0.1", link["port"], timeout=3)
c.request("POST", "/v1/notify", json.dumps({"title": "跑完了", "text": "花了 12 分"}),
          {"Authorization": "Bearer " + link["key"], "Content-Type": "application/json"})
print(c.getresponse().read().decode())
```

## Python：用 island.py（最省事）

設定頁按「存 island.py」，或直接下載 <https://jfts0310.github.io/lyric-island/scripts/island.py>，把它放在你的程式旁邊。只有一個檔，只用標準函式庫，Python 3.8 以上都能用。金鑰和埠它自己讀。

```python
import time
import island

island.notify("跑完了", "準確率 0.93")

for x in island.track(range(20), "轉檔"):       # 像 tqdm，一邊跑一邊顯示進度
    time.sleep(0.1)

with island.progress("訓練") as p:              # 自己說做到哪；中間出錯會顯示「停了」
    for i in range(10):
        time.sleep(0.2)
        p.update((i + 1) / 10, f"epoch {i + 1}/10")

if island.ask("要接著訓練第二階段嗎？", ["要", "先不要"]) == "要":
    print("繼續")

island.add("明天 14:00 考試")
print(island.state())
```

Keras（keras、tensorflow 都可以），顯示第幾輪、loss、剩多久：

```python
model.fit(x, y, epochs=10, callbacks=[island.KerasCallback("MobileNet")])
```

Jupyter 裡也一樣用。按停止或中間出錯，島上馬上顯示「停了」。

不改程式也行，用它來跑別的程式，結束時會說做完或停了。輸出和結束代碼都跟直接跑一樣（`python` 換成你平常用的；直接寫 `-- train.py` 就用同一個 Python 跑）：

```sh
python island.py run --name 訓練 -- python train.py
```

其他指令看 `python island.py --help`。

| 函式 | 做什麼 | 回傳 |
|---|---|---|
| `notify(title, text="", url="", stay=False)` | 說一聲。`url` 是使用者點了要開的網址。`stay=True` 留在島上，按了才收（島要版本 17） | 送到了 `True`，沒有 `False` |
| `track(things, title, total=None)` | 包住 `for` 迴圈，顯示進度。中途離開（`break`、出錯）會顯示「停了」 | 原本的東西一個一個給你 |
| `with progress(title) as p` | `p.update(0.3, "epoch 3/10")` 更新 | |
| `job(id, title, progress, text, eta, state)` | 自己管的進度，欄位跟下面的 `/v1/job` 一樣 | |
| `ask(title, options, timeout=120)` | 問一句，等到有人按。`timeout=None` 一直等，不按就不收；等的時候島重開會再問一次 | 選了哪個字；沒人按、被關掉是 `None` |
| `add(text)` | 加行程、待辦、計時 | 加了什麼，沒加成 `None` |
| `state()`、`agenda(days=14)` | 現在的歌、行程 | 內容見下面，沒開 `None` |
| `KerasCallback(title)` | Keras 的 callback | |

島沒開、接口沒打開的時候，這些函式安靜地回 `None` 或 `False`，不會丟例外。連不上最多等 0.5 秒，之後 30 秒內不再試。進度在背景送，每秒最多一次，不會拖慢訓練。

`ask` 回 `None` 不等於同意。會刪東西、花錢的動作，要寫成「回傳的字等於某個選項才做」，像上面那樣。

## 每個網址

網址都是 `http://127.0.0.1:47771/v1/…`，標頭要有 `Authorization: Bearer 金鑰`。`POST` 的內容是 JSON（UTF-8），標頭要有 `Content-Type: application/json`。回答也是 JSON。

文字欄位都會變成一行純文字：換行變成空白，太長的截掉加「…」。標題最多 60 個字、說明 120、來源 24、選項 20。沒列在表裡的欄位會被忽略。

`source` 是誰送的，會顯示在島上，每個 `POST` 都可以給。

### POST /v1/notify：說一聲

| 欄位 | 型別 | 說明 |
|---|---|---|
| `title` | 文字，必填 | 標題 |
| `text` | 文字 | 說明 |
| `url` | 文字 | 使用者點了要開的網址，只收 `http://`、`https://` |
| `stay` | `true`、`false` | `true`：留在島上，使用者按了才收。有 `url` 的多一顆「打開」。預設 `false` |
| `source` | 文字 | 誰送的 |

回答 `{"ok": true}`。通知在清單裡留 10 分鐘。同一個 `source` 30 秒內最多說 6 次，多的只進清單。

`stay` 要版本 17（`/v1/state` 的 `version`），舊的會當成一般通知。同一個 `source`、同一個 `title` 再送一次會換掉舊的，不會疊兩則；最多留 10 則。島更新、重開之後還在（版本 17 重開就沒了）。

### POST /v1/job：進度

```sh
curl.exe http://127.0.0.1:47771/v1/job -H "Authorization: Bearer 你的金鑰" -H "Content-Type: application/json" -d "{'id':'train','title':'MobileNet','progress':0.42,'text':'第 21/50 輪'}"
```

| 欄位 | 型別 | 說明 |
|---|---|---|
| `id` | 文字，必填 | 自己取，最多 60 個字。同一個 `id` 再送一次就是更新，沒給的欄位照上次 |
| `title` | 文字 | 名稱，沒給就用 `id` |
| `progress` | 0～1 或 `null` | 做了多少，0.42 是 42%。不知道就不要給，或給 `null` |
| `text` | 文字 | 說明，例如第幾輪 |
| `eta` | 數字 | 還要幾秒。不給的話，照最近 5 分鐘的進度估；忽快忽慢時不估 |
| `state` | 文字 | `running`（預設）、`done`（做完了）、`failed`（停了） |
| `stale` | 10～86400 | 幾秒沒送更新，就說「沒消息了」。預設 600 |
| `url` | 文字 | 使用者點了要開的網址 |
| `source` | 文字 | 誰送的 |

回答 `{"ok": true}`。做完或停了會說一聲，在清單裡留 10 分鐘。程式當掉來不及說的，過了 `stale` 秒島會說「沒消息了」，之後再送更新就恢復。

要拿掉、不出聲：

```sh
curl.exe -X DELETE http://127.0.0.1:47771/v1/job/train -H "Authorization: Bearer 你的金鑰"
```

### POST /v1/ask：問一句

```sh
curl.exe http://127.0.0.1:47771/v1/ask -H "Authorization: Bearer 你的金鑰" -H "Content-Type: application/json" -d "{'title':'要重開 bot 嗎？','options':['重開','先不要'],'wait':60}"
```

| 欄位 | 型別 | 說明 |
|---|---|---|
| `title` | 文字，必填 | 問題 |
| `options` | 1～4 個文字，必填 | 選項。每個只顯示 20 個字，切掉後長一樣的不收 |
| `text` | 文字 | 說明 |
| `timeout` | 5～600，或 0 | 幾秒沒人按就收起來，預設 120。0：留到有人按（要版本 17，舊的回 400） |
| `wait` | 0～120 | 這個請求最多等幾秒，有人按就馬上回答。預設 0，不等 |
| `source` | 文字 | 誰問的 |

回答裡的 `state`：

| `state` | 意思 |
|---|---|
| `answered` | 有人按了：`{"id": "3f9c21ab", "state": "answered", "answer": "重開", "index": 0}` |
| `waiting` | 還沒按。用 `id` 再問：`GET /v1/ask/3f9c21ab?wait=25` |
| `timeout` | 時間到，沒人按 |
| `closed` | 使用者關掉了，或接口關掉了 |

- 只有 `answered` 是真的有人按，其他都不要當成同意。
- `timeout` 是 0 的，要一直用 `GET` 等答案：60 秒沒來問，島就當你的程式關掉了，把問題收起來（`closed`）。等到一半島重開的話會先連不上，連上後查是 404，再問一次就好（`island.py` 會自己做）。
- 最多同時 10 個問題。答案留 10 分鐘，之後查會是 404。
- 有給 `wait` 的請求，等到一半你的程式斷線，問題會自己收起來。
- `DELETE /v1/ask/3f9c21ab` 收回問題。

### POST /v1/add：加行程、待辦、計時

寫一句，讀法跟島上的輸入框一樣：

```sh
curl.exe http://127.0.0.1:47771/v1/add -H "Authorization: Bearer 你的金鑰" -H "Content-Type: application/json" -d "{'text':'明天 14:00 考試'}"
```

或自己分好：

| 欄位 | 說明 |
|---|---|
| `kind` | `event`（行程）、`todo`（待辦）、`timer`（計時） |
| `title` | 名稱。計時可以不給 |
| `date`、`time`、`end` | 行程用：`2026-12-30`、`14:00`、`15:00`。`time`、`end` 可以不給 |
| `note` | 行程的備註 |
| `minutes` | 計時用：幾分鐘，1～1440 |

回答加了什麼，像 `{"ok": true, "kind": "event", "title": "考試", "date": "2026-12-29", "time": "14:00", "end": "", "dup": false}`。計時的 `time` 是幾點會響；重複的行程寫第一次那天。同一天、同時間、同名稱的已經有了就不會再加，`dup` 是 `true`。加在島上，不會寫進 Google 日曆。

### GET /v1/state：現在怎樣

```sh
curl.exe http://127.0.0.1:47771/v1/state -H "Authorization: Bearer 你的金鑰"
```

| 欄位 | 說明 |
|---|---|
| `app`、`version` | `lyric-island`、第幾版 |
| `song` | 現在的歌：`title`、`artist`、`playing`（播放中）、`pos`（第幾秒）、`dur`（全長）、`line`（現在這句歌詞）、`next`（下一句）。沒有歌是 `null` |
| `next` | 下一件行程：`title`、`date`、`time`、`end`、`note`。沒有是 `null` |
| `timers` | 計時：`title`、`left`（剩幾秒） |
| `quiet` | `meet`（開會中）、`focus`（專注模式）或空的。有打開那兩項才知道 |

### GET /v1/agenda：行程

`GET /v1/agenda?days=14`，今天起幾天，1～42，預設 14。

```sh
curl.exe "http://127.0.0.1:47771/v1/agenda?days=7" -H "Authorization: Bearer 你的金鑰"
```

| 欄位 | 說明 |
|---|---|
| `events` | `date`、`time`、`end`、`title`、`note`、`from`（`google` 或 `island`）、`done`（做完了）。整天的 `time` 是空的 |
| `todos` | 待辦：`title` |
| `timers` | 計時：`title`、`left`（剩幾秒） |

### POST /v1/do：播放和顯示

```sh
curl.exe http://127.0.0.1:47771/v1/do -H "Authorization: Bearer 你的金鑰" -H "Content-Type: application/json" -d "{'do':'pause'}"
```

`do` 是 `play`、`pause`、`next`（下一首）、`prev`（上一首）、`show`（叫出島）、`hide`（藏起來）。做到了 `{"ok": true}`，做不到（例如沒有在播歌）是 `false`。

## 錯誤

不成功時，HTTP 代碼不是 200，內容像 `{"error": "key", "message": "金鑰不對"}`。`error` 是固定的代號，`message` 是給人看的，之後可能會改字。

| HTTP | `error` | 意思 |
|---|---|---|
| 400 | `json` | 內容不是 JSON |
| 400 | `value` | 欄位少了、型別不對、超出範圍。`message` 會說是哪一個 |
| 400 | `unclear` | `/v1/add` 那句看不懂 |
| 400 | `request` | 不是正常的 HTTP 請求 |
| 401 | `key` | 沒帶金鑰，或金鑰不對 |
| 403 | `browser` | 從瀏覽器的網頁送來的 |
| 403 | `host` | `Host` 不是 `127.0.0.1` 或 `localhost` |
| 404 | `path` | 沒有這個網址 |
| 404 | `id` | 沒有這件工作、這個問題 |
| 405 | `method` | 這個網址不能用這個方法 |
| 411 | `length` | 沒有 `Content-Length` |
| 413 | `big` | 內容超過 64 KB |
| 415 | `type` | `Content-Type` 不是 `application/json` |
| 429 | `fast` | 太快了。瞬間最多 40 個，之後每秒 10 個；`/v1/add` 瞬間最多 30 個，之後每 10 秒 1 個 |
| 429 | `busy` | 同時超過 16 條連線。多半收不到這個回答，連線直接被切斷 |
| 429 | `many` | 已經有 10 個問題還沒回答 |
| 500 | `error` | 島這邊出錯了 |
| 503 | `not_ready` | `/v1/add` 等了 5 秒島還沒加好（剛打開的時候） |

## 沒反應的時候

- 跑 `python island.py notify 測試`，沒送到會說原因。
- 連不上：島沒開，或接口沒打開。看 link.json 的 `on`。
- 401：金鑰換過了，重新複製。
- 每次都慢 2 秒：網址寫 `127.0.0.1`，不要寫 `localhost`。
- curl 印出來的中文是亂碼：先打 `chcp 65001` 再跑。只影響顯示，送過去的中文是對的。
- 送出去是 `true` 但沒看到：同一個來源 30 秒內說超過 6 次，或正在開會、專注模式（結束後會一次說）。清單裡還是會有。
- WSL 2、Docker 裡的程式多半連不到，它們的 127.0.0.1 是自己。

## 安全

做了什麼：

- 只聽 127.0.0.1，同一個網路的別台電腦連不到。
- 每個請求都要金鑰。錯的一律同一個回答，看不出差在哪。
- 瀏覽器的網頁送來的一律不收（看 `Origin`、`Sec-Fetch-Site`），也不回答跨網域的詢問；`Host` 不是這台電腦的不收。你逛的網站碰不到它。
- 送來的只當成文字顯示。網址只收 `http(s)`，而且要你自己點了才開。沒有「執行指令」「開檔案」「讀檔案」的功能。
- 大小、速度、連線數都有上限，一個請求 15 秒內沒送完就關掉。
- 金鑰不寫進記錄檔。

擋不住什麼：金鑰放在你自己的資料夾裡，用同一個 Windows 帳號跑的程式都讀得到。它防的是別台電腦和網頁，防不了已經在你電腦上跑的惡意程式。
