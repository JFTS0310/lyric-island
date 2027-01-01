"""歌詞靈動島：從自己的程式把通知、進度、問題送到島上。

先在島的「設定 → 連動」打開「開放接口」，再把這個檔放在自己的程式旁邊。只用標準函式庫，Python 3.8 以上都能用。

    import island

    island.notify("跑完了", "準確率 0.93")

    for f in island.track(files, "轉檔"):              # 一邊跑一邊顯示進度
        ...

    with island.progress("訓練") as p:                 # 自己說做到哪；中間出錯會顯示「停了」
        for i in range(10):
            ...
            p.update((i + 1) / 10, f"epoch {i + 1}/10")

    model.fit(x, y, epochs=10, callbacks=[island.KerasCallback("MobileNet")])

    if island.ask("要接著訓練第二階段嗎？", ["要", "先不要"]) == "要":
        ...

    island.add("明天 14:00 考試")                      # 加進島上的行程，寫法跟島上的輸入框一樣

也能當指令用，不用改程式：

    python island.py run --name 訓練 -- python train.py

島沒開、接口沒打開的時候，全部安靜地回 None 或 False，不會讓你的程式停掉或變慢（進度在背景送，每秒最多一次）。
金鑰和埠自己從 %APPDATA%\\LyricIsland\\link.json 讀，不用寫在程式裡。沒反應的話，跑 python island.py notify 測試，會說原因。
"""
import argparse
import atexit
import functools
import http.client
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse

__all__ = ["notify", "job", "progress", "track", "ask", "add", "state", "agenda", "KerasCallback"]

_me = os.path.basename(sys.argv[0] or "")
SOURCE = _me if _me.endswith((".py", ".pyw")) and not _me.startswith("ipykernel") else "Python"   # 島上顯示是誰送的，可以改
_rest = 0.0     # 連不上：到這個時間之前不再試
_why = ""       # 上一次為什麼沒成，當指令用時印出來


def _call(method, path, body=None, seconds=1.0):
    """送一個請求，回傳 (HTTP 代碼, 島的回答)，沒送到是 (0, {})。連線最多等 0.5 秒、回答最多等 seconds 秒，連不上就 30 秒內不再試。"""
    global _rest, _why
    _why = "島沒開，或接口沒打開（島的設定 → 連動 → 開放接口）"
    if time.monotonic() < _rest:
        return 0, {}
    folder = os.environ.get("LYRIC_DATA") or os.path.join(os.environ.get("APPDATA") or "", "LyricIsland")
    try:
        with open(os.path.join(folder, "link.json"), encoding="utf-8") as f:
            link = json.load(f)
        if not link["on"]:
            return 0, {}
        c = http.client.HTTPConnection("127.0.0.1", link["port"], timeout=0.5)
        head = {"Authorization": "Bearer " + link["key"], "Content-Type": "application/json"}
    except (OSError, ValueError, KeyError, TypeError):
        return 0, {}
    try:
        c.connect()
        c.sock.settimeout(seconds)
        c.request(method, path, None if body is None else json.dumps(body, default=str), head)
        r = c.getresponse()
        d = dict(json.loads(r.read()))
    except (OSError, ValueError, TypeError, http.client.HTTPException):
        _rest = time.monotonic() + 30
        return 0, {}
    finally:
        c.close()
    _why = "" if r.status == 200 else d.get("message", "")
    return r.status, d


def _quiet(default):
    """出什麼錯都不往外丟，回 default（Ctrl+C 照樣有用）。"""
    def wrap(fn):
        @functools.wraps(fn)
        def run(*a, **k):
            try:
                return fn(*a, **k)
            except Exception:
                return default
        return run
    return wrap


def _num(v, low, high):
    """夾在範圍裡；沒給、不是數字就回 None。"""
    try:
        v = float(v)
        return max(low, min(high, v)) if v == v else None
    except (TypeError, ValueError):
        return None


# ---------- 進度：在背景送 ----------
_cv = threading.Condition()
_full, _want, _sent = {}, set(), {}   # 每件工作現在的樣子；有新的還沒送的；上次什麼時候送的
_open = {}                            # 還沒結束的 progress
_pause, _busy, _thread = 0.0, False, None


def _due(i):
    """這件最早什麼時候可以送：每秒最多一次；做完、失敗的馬上送。"""
    return max(_pause, _sent.get(i, -9) + 1 if _full[i]["state"] == "running" else 0)


def _loop():
    global _busy, _pause
    while True:
        with _cv:
            _busy = False
            _cv.notify_all()   # _flush 在等
            while True:
                now = time.monotonic()
                _want.update(i for i, p in _open.items() if p.beat and now - _sent.get(i, now) >= 60)
                i = min((i for i in _full if i in _want), key=_due, default=None)   # 一樣急的照先後
                if i is not None and _due(i) <= now:
                    break
                _cv.wait(min(60, _due(i) - now) if i is not None else 60 if _open else None)
            _want.discard(i)
            body, _busy, _sent[i] = dict(_full[i]), True, now
            for k in ("eta", "again"):
                _full[i].pop(k, None)
            if body["state"] != "running":
                del _full[i], _sent[i]
        if body.pop("again", None):
            _call("DELETE", "/v1/job/" + urllib.parse.quote(i, safe=""))
        code = _call("POST", "/v1/job", body, 3)[0]
        if code == 429:
            time.sleep(.3)
        if code == 429 or code == 0 and body["state"] == "running":   # 送太快、島沒開：留著，等一下送最新的
            with _cv:
                _full.setdefault(i, body)
                _want.add(i)
                _pause = 0.0 if code else time.monotonic() + 30


def _flush():
    """程式要結束了：沒說完的算停了，等背景送完，最多 1.5 秒；島沒開就不等。"""
    global _pause
    for p in list(_open.values()):
        p.end(False, "程式結束了")
    end = time.monotonic() + 1.5
    with _cv:
        _pause = 0.0   # 剛才沒送到的，最後再試一次
        _cv.notify_all()
        while (_busy or any(_due(i) <= time.monotonic() for i in _want)) and time.monotonic() < end:
            _cv.wait(.05)


@_quiet(None)
def _later(id, state="running", **new):
    """排進背景送，同一個 id 只留最新的；值是 None 的照上次。"""
    global _thread
    with _cv:
        _full[id] = {**_full.pop(id, {}), "id": id, "state": state, **{k: v for k, v in new.items() if v is not None}}
        if len(_full) > 50:   # 島一直沒開，不要越積越多
            old = next(iter(_full))
            _full.pop(old), _sent.pop(old, None), _want.discard(old)
        if id not in _want or state != "running":
            _want.add(id)
            _cv.notify_all()
        if _thread is None:
            atexit.register(_flush)
            _thread = threading.Thread(target=_loop, name="island", daemon=True)
            _thread.start()


@_quiet(None)
def job(id, title="", progress=None, text="", eta=None, state="running", url="", stale=None, source=None):
    """有進度的工作。同一個 id 再送一次就是更新，沒給的照上次。在背景送，馬上就回來。

    progress：0～1，不知道多久就不要給；eta：還要幾秒，不給的話島自己估；state：running、done（做完）、failed（停了）；
    url：使用者點了要開的網址；stale：幾秒沒消息就說沒消息了（10～86400，不給是 600）。
    """
    _later(str(id), state, title=str(title) if title else None, progress=_num(progress, 0, 1), text=str(text) if text else None,
           eta=_num(eta, 0, 30 * 86400), url=str(url) if url else None, stale=_num(stale, 10, 86400), source=source or SOURCE)


class progress:
    """with island.progress("訓練") as p: p.update(0.3, "epoch 3/10")。離開時自己說做完，中間出錯就說停了。"""
    beat = True   # 很久沒更新也每分鐘報一次平安，不會被當成沒消息

    def __init__(self, title="處理中", text="", url="", source=None):
        self.id, self._ended = "%d %s" % (os.getpid(), title), None
        self._first = {"title": str(title), "text": str(text), "url": str(url), "source": source or SOURCE}

    def __enter__(self):
        with _cv:
            again = self.id in _open   # 上次的沒說完（在 Jupyter 按了停止又重跑）：從頭算
            _open[self.id], self._ended = self, False
        _later(self.id, stale=180 if self.beat else 600, again=again or None, **self._first)
        _cell(self)
        return self

    def update(self, progress=None, text="", eta=None):
        """progress：0～1；text：說明；eta：還要幾秒（不給的話島自己估）。沒給的照上次。"""
        if self._ended is None:   # 沒有用 with
            self.__enter__()
        if not self._ended:
            job(self.id, "", progress, text, eta, source=self._first["source"])

    def end(self, ok=True, text=""):
        """說做完或停了。離開 with 時會自己說，沒有用 with 才要叫。"""
        if self._ended is False:
            self._ended = True
            with _cv:
                _open.pop(self.id, None)
            _later(self.id, "done" if ok else "failed", text=str(text) if text or ok else None)

    def __exit__(self, kind, e, _):
        ok = kind is None or kind is SystemExit and not e.code
        self.end(ok, "" if ok else "按了停止" if kind is KeyboardInterrupt else _reason(kind, e))


@_quiet(None)
def _cell(p):
    """在 Jupyter：這一格按了停止或出錯，還沒說完的就是停了（Keras、沒有用 with 的，自己不會知道）。"""
    events = sys.modules["IPython"].get_ipython().events

    @_quiet(None)
    def over(*a):
        events.unregister("post_run_cell", over)
        e = getattr(a[0] if a else None, "error_in_exec", None)
        if e is not None and _open.get(p.id) is p:
            p.__exit__(type(e), e, None)
    events.register("post_run_cell", over)


@_quiet("")
def _reason(kind, e):
    return ("%s: %s" % (kind.__name__, e)).rstrip(": ")


_len = _quiet(None)(len)   # 有的東西有 len() 但算不出來（PyTorch 的 IterableDataset）


def track(things, title="處理中", total=None, source=None):
    """for x in island.track(files, "轉檔")：一邊跑一邊顯示進度。算不出總數的（讀檔、產生器）可以自己給 total。"""
    total = _len(things) if total is None else total
    n, last = 0, 0.0
    count = "%d/{}".format(total) if total else "%d"
    with progress(title, source=source) as p:
        try:
            for x in things:
                yield x
                n += 1
                if time.monotonic() - last > .2:
                    last = time.monotonic()
                    p.update(n / total if total else None, count % n)
        except GeneratorExit:   # 迴圈中途離開：break，或裡面出錯
            p.end(False, count % n)
            raise
        p.end(True, count % n)


# ---------- 其他 ----------
@_quiet(False)
def notify(title, text="", url="", source=None, stay=False):
    """在島上說一聲，送到了回 True。url：使用者點了要開的網址（http、https）。stay：留在島上，使用者按了才收（島要版本 17）。"""
    return _call("POST", "/v1/notify", {"title": str(title), "text": str(text), "url": str(url), "source": source or SOURCE, **({"stay": True} if stay else {})})[0] == 200


def ask(title, options, timeout=120, text="", source=None):
    """在島上問一句，等使用者按。回傳選了哪個字；沒人按、被關掉、島沒開都是 None（不要把 None 當成同意）。

    options：1～4 個選項；timeout：最多等幾秒（5～600），None 或 0 是一直等到有人按。
    等的時候島重開（更新、當掉）會再問一次；10 分鐘都連不上才放棄。
    """
    global _rest
    r, last = {}, None
    try:
        d = {"title": str(title), "options": [str(o) for o in options], "text": str(text),
             "timeout": _num(timeout, 5, 600) if timeout else 0, "source": source or SOURCE}
        if timeout:
            last = time.monotonic() + d["timeout"]
        while True:
            code, r = _call("POST", "/v1/ask", d)
            if code == 400 and d["timeout"] == 0:   # 版本 16 以前的島最多留 10 分鐘：時間到了再問一次
                d["timeout"] = 600
                continue
            lost = again = 0
            while r.get("state") == "waiting":
                code, new = _call("GET", "/v1/ask/%s?wait=1" % r["id"], None, 4)   # 有人按就馬上回；一次只等 1 秒，Ctrl+C 才有用
                if code == 429:
                    time.sleep(1)
                elif code == 0 and time.monotonic() < (last or (lost or time.monotonic()) + 600):   # 島卡住或正在重開：同一題等一下再問
                    lost, _rest = lost or time.monotonic(), 0.0
                    time.sleep(2)
                elif code == 404 and (not last or last - time.monotonic() > 5):   # 島重開過，題目不見了
                    again = 1
                    break
                else:
                    r, lost = new, 0
            if again:
                d["timeout"] = last - time.monotonic() if last else 0
                continue
            if last or r.get("state") != "timeout":
                return r.get("answer")
    except Exception:
        return None
    except BaseException:   # Ctrl+C：島上的問題也收起來
        if r.get("id"):
            _call("DELETE", "/v1/ask/" + r["id"])
        raise


@_quiet(None)
def add(text="", source=None, **what):
    """加行程、待辦、計時。text 的寫法跟島上的輸入框一樣："明天 14:00 考試"、"買牛奶"、"25分 煮麵"。

    也可以自己分好：add(kind="event", title="口試", date="2026-12-30", time="14:00", end="15:00", note="…")、
    add(kind="todo", title="買牛奶")、add(kind="timer", minutes=25, title="煮麵")。
    回傳加了什麼（dict；本來就有的 dup 是 True），沒加成回 None。
    """
    code, d = _call("POST", "/v1/add", {**(what or {"text": str(text)}), "source": source or SOURCE}, 8)
    return d if code == 200 else None


@_quiet(None)
def state():
    """現在的歌（song）、下一件行程（next）、計時（timers）。島沒開回 None。"""
    code, d = _call("GET", "/v1/state")
    return d if code == 200 else None


@_quiet(None)
def agenda(days=14):
    """今天起幾天的行程（events，最多 42 天）、待辦（todos）、計時（timers）。島沒開回 None。"""
    code, d = _call("GET", "/v1/agenda?days=%d" % days)
    return d if code == 200 else None


def KerasCallback(title="訓練"):
    """model.fit(..., callbacks=[island.KerasCallback("MobileNet")])。keras、tensorflow 都可以；顯示第幾輪、loss、剩多久。"""
    if "tf_keras" in sys.modules:
        from tf_keras.callbacks import Callback
    else:
        try:
            from keras.callbacks import Callback
        except ImportError:
            from tensorflow.keras.callbacks import Callback

    class Island(Callback):
        @_quiet(None)
        def on_train_begin(self, logs=None):
            self._p, self._from, self._epoch, self._batch, self._steps, self._at, self._logs = progress(title), None, 0, 0, None, 0.0, {}
            self._p.beat = False   # 在 Jupyter 按停止時 Keras 不會說，十分鐘沒消息就是停了
            self._p.__enter__()

        @_quiet(None)
        def on_epoch_begin(self, epoch, logs=None):
            self._from = epoch if self._from is None else self._from
            self._epoch, self._batch = epoch, 0

        @_quiet(None)
        def on_train_batch_end(self, batch, logs=None):
            self._batch = max(self._batch, batch + 1)
            if time.monotonic() - self._at >= 1:
                self._at = time.monotonic()
                steps = self.params.get("steps") or self._steps   # 第一輪可能還不知道一輪有幾批
                self._say(min(1, self._batch / steps) if steps else 0, logs)

        @_quiet(None)
        def on_test_batch_end(self, batch, logs=None):   # 驗證很久的時候也算有消息
            if time.monotonic() - self._at >= 30:
                self._at = time.monotonic()
                self._p.update()

        @_quiet(None)
        def on_epoch_end(self, epoch, logs=None):
            self._steps, self._logs = self._batch, logs
            self._say(1, logs)

        @_quiet(None)
        def on_train_end(self, logs=None):
            self._p.end(True, self._words(self._logs))

        def _say(self, part, logs):
            n = self.params.get("epochs") or self._epoch + 1
            self._p.update((self._epoch - self._from + part) / max(1, n - self._from), "epoch %d/%d %s" % (self._epoch + 1, n, self._words(logs)))

        @staticmethod
        def _words(logs):
            return " ".join("%s %.4g" % (k, float(logs[k])) for k in ("loss", "val_loss", "val_accuracy") if k in (logs or {}))

    me = Island()
    me.async_safe = me._supports_tf_logs = True   # 不說的話，Keras 每一批都要停下來等，訓練會變慢
    return me


# ---------- 當指令用 ----------
def _run(name, cmd, stay=False):
    """跑別的程式，結束說做完或停了。輸入、輸出、結束代碼都跟直接跑一樣。stay：結束時留一則在島上，按了才收。"""
    with progress(name) as p:
        try:
            child = subprocess.Popen([shutil.which(cmd[0]) or cmd[0]] + cmd[1:])
        except OSError as e:
            p.end(False, "打不開 " + cmd[0])
            print("打不開 %s：%s" % (cmd[0], e), file=sys.stderr)
            return 127
        while True:
            try:
                code = child.wait()
                break
            except KeyboardInterrupt:   # 那個程式也收得到 Ctrl+C，等它自己結束
                pass
        p.end(code == 0, "" if code == 0 else "結束代碼 %d" % code)
    if stay:
        notify(name, "做完了" if code == 0 else "停了，結束代碼 %d" % code, stay=True)
    return code - 2 ** 32 if code >= 2 ** 31 else code   # 當掉的代碼（0xC0000005）超過 sys.exit 收的範圍，換成同一個 32 位元的負數


def main(argv=None):
    global SOURCE
    for f in (sys.stdout, sys.stderr):
        if hasattr(f, "reconfigure"):
            f.reconfigure(errors="replace")   # 命令列視窗顯示不出來的字印成 ?，不要當掉
    a = argparse.ArgumentParser(prog="island.py", formatter_class=argparse.RawDescriptionHelpFormatter,
                                description="把通知、進度、問題送到歌詞靈動島。先在島的「設定 → 連動」打開「開放接口」。",
                                epilog="例子：\n"
                                       "  python island.py notify 跑完了 \"準確率 0.93\"\n"
                                       "  python island.py run --name 訓練 -- python train.py\n"
                                       "  python island.py ask \"要重開嗎？\" 重開 先不要\n"
                                       "  python island.py add 明天 14:00 考試\n\n"
                                       "在自己的 Python 程式裡用：import island，寫法在這個檔最上面。")
    s = a.add_subparsers(dest="do", metavar="做什麼")
    x = s.add_parser("notify", help="在島上說一聲")
    x.add_argument("title", help="標題")
    x.add_argument("text", nargs="?", default="", help="說明，可以不寫")
    x.add_argument("--url", default="", help="使用者點了要開的網址")
    x.add_argument("--stay", action="store_true", help="留在島上，按了才收（島要版本 17）")
    r = s.add_parser("run", help="跑別的程式，結束時說做完或停了", description="跑別的程式，結束時在島上說做完或停了。輸出和結束代碼都跟直接跑一樣。")
    r.add_argument("--name", default="", help="島上顯示的名稱，不寫就用指令")
    r.add_argument("--stay", action="store_true", help="結束時留在島上，按了才收（島要版本 17）")
    r.add_argument("cmd", nargs=argparse.REMAINDER, metavar="-- 指令", help="要跑的指令，前面加 --；直接寫 train.py 就用現在這個 Python 跑")
    x = s.add_parser("ask", help="問一句，印出選了什麼；沒人按就不印，結束代碼 1")
    x.add_argument("title", help="問題")
    x.add_argument("options", nargs="+", help="1～4 個選項")
    x.add_argument("--timeout", type=float, default=120, help="最多等幾秒（5～600，預設 120）；0 是一直等到有人按")
    x = s.add_parser("add", help="加行程、待辦、計時，寫法跟島上的輸入框一樣")
    x.add_argument("text", nargs="+", help="例如：明天 14:00 考試")
    s.add_parser("state", help="現在的歌、下一件行程（JSON）")
    x = s.add_parser("agenda", help="今天起的行程、待辦、計時（JSON）")
    x.add_argument("--days", type=int, default=14, help="幾天（1～42，預設 14）")
    o = a.parse_args(argv)
    SOURCE, out = "island.py", None
    if o.do is None:
        a.print_help()
        return 0
    if o.do == "run":
        cmd = o.cmd[1:] if o.cmd[:1] == ["--"] else o.cmd
        if not cmd:
            r.error("後面要寫指令，例如：run --name 訓練 -- python train.py")
        return _run(o.name or " ".join([os.path.basename(cmd[0])] + cmd[1:]), ([sys.executable] if cmd[0].endswith(".py") else []) + cmd, o.stay)
    if o.do == "notify":
        ok = notify(o.title, o.text, o.url, stay=o.stay)
    elif o.do == "ask":
        ok = out = ask(o.title, o.options, o.timeout)
    elif o.do == "add":
        ok = add(" ".join(o.text))
        if ok:
            kind = {"event": "行程", "todo": "待辦", "timer": "計時"}.get(ok.get("kind"))
            out = " ".join(filter(None, [kind, ok.get("date"), ok.get("time"), ok.get("title"), "（本來就有）" if ok.get("dup") else ""]))
    else:
        ok = state() if o.do == "state" else agenda(o.days)
        out = ok and json.dumps(ok, ensure_ascii=False, indent=2)
    if out:
        print(out)
    if not ok and _why:
        print(_why, file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
