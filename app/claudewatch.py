"""Claude Code 的工作階段：在跑、在等你、做完了。給 link.py 的 Hub 用，打開那個開關才載入。

用官方給程式讀的 claude agents --json（https://code.claude.com/docs/en/agent-view），只讀，不會動到任何工作階段。
它說「停下來了」的時候，分不出是做完還是額度用完：這時才看那個對話檔最後一則回覆是不是錯誤訊息（last），內容不留、不送出去。
"""
import ctypes
import datetime as dt
import glob
import json
import os
import re
import subprocess
import time
from ctypes import byref, c_int, c_void_p, wintypes as wt

from link import clean
from pcwatch import Folder, Handle, Off, Source, _k32, _ole, born, log, procs, wait
from volume import _Com, _guid

LONG = 120   # 跑超過這麼久，做完才說
SURE = 2     # 在等你、跑很久才停的：隔 2 秒還是這樣才算
# 每個開著的工作階段在這裡有一個檔，狀態變了會重寫。格式不是公開的，所以只看「有沒有變動」，不讀內容
HOME = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser(r"~\.claude")
SESSIONS = os.path.join(HOME, "sessions")
CHATS = os.path.join(HOME, "projects")   # 對話檔：projects\資料夾\編號.jsonl
RESET = re.compile(r"resets?\s+(?:([a-z]{3})[a-z]*\s+(\d{1,2}),?\s+)?(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)", re.I)
MONTH = "jan feb mar apr may jun jul aug sep oct nov dec".split()
WHY = {"permission prompt": "permission", "sandbox request": "permission", "input needed": "input"}   # 其他的是 other

_u32 = ctypes.WinDLL("user32")
for _f, _res, *_args in (
        (_u32.FindWindowExW, wt.HWND, wt.HWND, wt.HWND, wt.LPCWSTR, wt.LPCWSTR),
        (_u32.GetAncestor, wt.HWND, wt.HWND, wt.UINT),
        (_u32.GetWindowThreadProcessId, wt.DWORD, wt.HWND, c_void_p),
        (_u32.GetWindowTextW, c_int, wt.HWND, wt.LPWSTR, c_int),
        (_u32.IsWindow, wt.BOOL, wt.HWND),
        (_u32.IsWindowVisible, wt.BOOL, wt.HWND),
        (_u32.IsIconic, wt.BOOL, wt.HWND),
        (_u32.ShowWindow, wt.BOOL, wt.HWND, c_int),
        (_u32.BringWindowToTop, wt.BOOL, wt.HWND),
        (_u32.SetForegroundWindow, wt.BOOL, wt.HWND),
        (_u32.GetForegroundWindow, wt.HWND),
        (_u32.AttachThreadInput, wt.BOOL, wt.DWORD, wt.DWORD, wt.BOOL),
        (_k32.QueryUnbiasedInterruptTime, wt.BOOL, c_void_p)):
    _f.restype, _f.argtypes = _res, _args


# ---------- 問 claude ----------
def find():
    """claude 在哪：PATH、原生安裝、npm 全域；沒有是空字串。WindowsApps 裡的是桌面版，不是 Claude Code。"""
    dirs = os.environ.get("PATH", "").split(os.pathsep) + [os.path.expanduser(r"~\.local\bin"), os.path.join(os.environ.get("APPDATA", ""), "npm")]
    for d in dirs:
        for name in ("claude.exe", "claude.cmd"):
            p = os.path.join(d.strip('"'), name)
            if os.path.isabs(p) and "\\windowsapps\\" not in p.lower() and os.path.isfile(p):
                return p
    return ""


def running(exe):
    """電腦上有沒有 claude 程序（npm 裝的可能叫 node.exe）。"""
    names = ("claude.exe", "node.exe") if exe.lower().endswith(".cmd") else ("claude.exe",)
    return any(e.lower() in names for _, e in procs().values())


def ask(exe):
    """跑一次 claude agents --json（約 0.1 秒）。"""
    p = subprocess.Popen([exe, "agents", "--json"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         creationflags=0x08000000, cwd=os.path.dirname(exe))
    try:
        out, err = p.communicate(timeout=10)
    except subprocess.TimeoutExpired:   # npm 裝的是 claude.cmd：連底下真正在跑的 node 一起停
        subprocess.run([os.path.expandvars(r"%SystemRoot%\System32\taskkill.exe"), "/PID", str(p.pid), "/T", "/F"], creationflags=0x08000000, capture_output=True)
        raise
    if p.returncode:
        if re.search(rb"unknown (option|command)", err):
            raise Off("old")
        raise OSError(f"claude agents: exit {p.returncode}")
    data = json.loads(out.decode("utf-8", "replace"))
    if not isinstance(data, list):
        raise ValueError("claude agents: not a list")
    return data


def tidy(data):
    """整理成 {編號: {st: run／wait／idle, …}}。看不懂的狀態當成閒著。"""
    out = {}
    for x in data:
        i = isinstance(x, dict) and (x.get("sessionId") or x.get("id") or x.get("pid"))
        if not i or x.get("state") == "stopped":   # 自己停掉的，跟關掉一樣
            continue
        # 背景的另外有 state：程序先停掉了、或在兩步中間，status 看不出來
        st = {"busy": "run", "waiting": "wait"}.get(str(x.get("status"))) or {"working": "run", "blocked": "wait"}.get(str(x.get("state")), "idle")
        folder, what = os.path.basename(str(x.get("cwd") or "").rstrip("\\/")), str(x.get("waitingFor"))
        out[str(i)] = {"st": st, "why": WHY.get(what, "other"), "menu": what == "dialog open", "ok": x.get("state") != "failed", "dir": folder,
                       "title": clean(x.get("name") or folder or "Claude", 200), "pid": x.get("pid") if x.get("kind") == "interactive" else None}
    return out


def awake():
    """電腦醒著的秒數：睡眠的時間不算，睡醒才不會變成跑了 8 小時。"""
    t = ctypes.c_ulonglong()
    _k32.QueryUnbiasedInterruptTime(byref(t))
    return t.value / 1e7


def resets(text, at):
    """「resets 2:20am」「resets Dec 21, 12am」是什麼時候（at 是說這句話的時間）；看不懂是 0。"""
    m = RESET.search(text)
    if not m:
        return 0
    mon, day, hour, minute, half = m.groups()
    was = dt.datetime.fromtimestamp(at)
    try:
        t = was.replace(hour=int(hour) % 12 + 12 * (half.lower() == "pm"), minute=int(minute or 0), second=0, microsecond=0)
        if mon:
            t = t.replace(month=MONTH.index(mon.lower()) + 1, day=int(day))
            if t < was - dt.timedelta(days=2):   # 12 月說的「1 月 3 日」
                t = t.replace(year=t.year + 1)
        elif t < was - dt.timedelta(minutes=1):
            t += dt.timedelta(days=1)
        return t.timestamp()
    except ValueError:
        return 0


def last(path):
    """對話檔最後一則回覆：(什麼時候, limit／error／空的, 額度幾點恢復)；找不到是 None。從檔尾往回找，找到就停。"""
    with open(path, "rb") as f:
        size = f.seek(0, 2)
        for n in (1 << 18, 1 << 22):
            f.seek(max(0, size - n))
            lines = f.read(n).split(b"\n")
            for x in reversed(lines[1:] if size > n else lines):
                if b'"assistant"' not in x:
                    continue
                try:
                    d = json.loads(x)
                    if d["type"] != "assistant" or d.get("isSidechain"):
                        continue
                    at = dt.datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00")).timestamp()
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
                if not d.get("isApiErrorMessage"):
                    return at, "", 0
                if d.get("error") != "rate_limit":
                    return at, "error", 0
                return at, "limit", resets(json.dumps(d.get("message")), at)
            if size <= n:
                break
    return None


# ---------- 視窗 ----------
def _windows(cls=None):
    h = _u32.FindWindowExW(None, None, cls, None)
    while h:
        yield h
        h = _u32.FindWindowExW(None, h, cls, None)


def _pid(h):
    p = wt.DWORD()
    _u32.GetWindowThreadProcessId(h, byref(p))
    return p.value


def _text(h):
    buf = ctypes.create_unicode_buffer(512)
    _u32.GetWindowTextW(h, buf, 512)
    return clean(buf.value, 512)


def top(h):
    """h 掛在哪個大視窗底下（自己就是的話是自己）。分頁可以拖到別的視窗，所以每次重問。"""
    return _u32.GetAncestor(h, 3)


def consoles():
    """終端機的每個分頁有一個看不見的小視窗，記著是哪個程序的：[(小視窗, 程序)]。"""
    return [(h, _pid(h)) for cls in ("PseudoConsoleWindow", "ConsoleWindowClass") for h in _windows(cls)]


def line(pid):
    """這個程序和它一路往上的父程序 [(編號, 檔名)]。父程序結束後編號會給別人用：比小孩晚開的不算。"""
    every, out, child = procs(), [], None
    while pid in every and len(out) < 12:
        h = _k32.OpenProcess(0x1000, False, pid)
        t = born(Handle(h)) if h else 0
        if child is not None and not 0 < t <= child:
            break
        out.append((pid, every[pid][1].lower()))
        pid, child = every[pid][0], t
    return out


def window(pid, folder=""):
    """這個程序在哪個視窗：Windows Terminal、主控台回傳那個分頁的小視窗，VS Code 這類回傳大視窗；沒有是 0。"""
    up, mine = line(pid), {p: h for h, p in consoles()}
    con = next((mine[p] for p, _ in up if p in mine), 0)
    if con and _u32.IsWindowVisible(top(con)) and _text(top(con)):
        return con
    for p, exe in up[1:]:
        if exe in ("explorer.exe", "windowsterminal.exe"):   # 終端機裡面的上面就找到了；到這裡的是別的程式在背景開的
            break
        hs = [h for h in _windows() if _pid(h) == p and _u32.IsWindowVisible(h) and top(h) == h and _text(h)]
        if hs:   # VS Code 好幾個視窗是同一個程序：標題有資料夾名稱的優先
            return next((h for h in hs if folder and folder in _text(h)), hs[0])
    return 0


def looking(win, name):
    """使用者正在看這個分頁：大視窗在最前面，而且標題有它的名稱，或那個視窗只有一個分頁。"""
    h = top(win)
    return bool(h) and _u32.GetForegroundWindow() == h and (name in _text(h) or sum(top(c) == h for c, _ in consoles()) < 2)


class _VARIANT(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("pad", ctypes.c_ushort * 3), ("v", ctypes.c_longlong), ("v2", ctypes.c_longlong)]


def pick_tab(h, name):
    """Windows Terminal 一個視窗好幾個分頁：照名稱切過去。用 Windows 的 UI 自動化（螢幕朗讀程式也是用這個）。
    好幾個分頁、名稱都對不上（分頁自己改過名）才回 False。"""
    com, p = _ole.CoInitializeEx(None, 0), c_void_p()
    try:
        if _ole.CoCreateInstance(byref(_guid("ff48dba4-60ef-4201-aa87-54103eef594e")), None, 1,
                                 byref(_guid("30cbe57d-d9d0-452a-ab13-7ac5ac4825ee")), byref(p)) < 0:
            return True
        with _Com(p) as ui, ui.out(23, (c_int, _VARIANT), 30003, _VARIANT(3, v=50019)) as is_tab, ui.out(6, (wt.HWND,), h) as win, \
                win.out(6, (c_int, c_void_p), 4, is_tab.p) as tabs:   # 底下所有的「分頁」
            found, n = [], tabs.out(3, kind=c_int)
            for i in range(n):
                with tabs.out(4, (c_int,), i) as tab:
                    s = tab.out(23).p
                    title = clean(ctypes.wstring_at(s), 512) if s else ""
                    ctypes.windll.oleaut32.SysFreeString(s)
                    if name in title:
                        found.append((len(title), i))
            if found:   # 標題最短的那個最像：「報告」不要選到「寫報告」
                with tabs.out(4, (c_int,), min(found)[1]) as tab, \
                        tab.out(14, (c_int, c_void_p), 10010, byref(_guid("a8efa66a-0fda-421a-9194-38021f3578ea"))) as item:
                    item.call(3, ())
            return bool(found) or n < 2
    except (OSError, ValueError) as e:
        log.info("tab: %s", e)
    finally:
        if com >= 0:
            _ole.CoUninitialize()
    return True


def came(h):
    """h 到最前面了沒。剛換過去時 Windows 會說「現在沒有最前面的視窗」，要等它一下，不然會當成沒成功。"""
    end, no = time.monotonic() + 1, 0
    while time.monotonic() < end and no < 10:   # 連續約 0.1 秒都是別的視窗：真的沒換過去
        now = _u32.GetForegroundWindow()
        if now == h:
            return True
        no += bool(now)
        time.sleep(.01)
    return False


def front(h):
    """把視窗叫到前面，縮小了先還原。回傳有沒有成功。"""
    if _u32.IsIconic(h):
        _u32.ShowWindow(h, 9)
    _u32.SetForegroundWindow(h)
    if came(h):
        return True
    me, other = _k32.GetCurrentThreadId(), _u32.GetWindowThreadProcessId(_u32.GetForegroundWindow(), None)
    if not other or not _u32.AttachThreadInput(me, other, True):
        return False
    _u32.BringWindowToTop(h)   # Windows 不讓背景的程式搶：接上現在前景那個的輸入，再試一次
    _u32.SetForegroundWindow(h)
    _u32.AttachThreadInput(me, other, False)
    return came(h)


# ---------- 來源 ----------
class Claude(Source):
    key = "claude"

    def __init__(self, hub):
        super().__init__(hub)
        self._all = {}   # 編號 → 這個工作階段現在怎樣
        self._lim = self._was = None   # 額度用完了：(什麼時候撞到的, 幾點恢復)；上一次說的是幾點恢復
        self._files = {}   # 編號 → (對話檔, 改過的時間, 最後一則回覆)

    def status(self):
        st = [s["st"] for s in list(self._all.values())]
        return {**super().status(), "n": len(st), "run": st.count("run"), "wait": st.count("wait")}

    def open(self, item_id):
        s = self._all.get(str(item_id).partition(":")[2])
        if not s or not self._win(s):
            return False
        h = top(s["win"])
        if h != s["win"] and not pick_tab(h, s["title"]):   # 先切好分頁再叫出來，不會先看到別的分頁
            self.hub.say("tab", id="claude", src="Claude", title=s["title"])
        return front(h)

    def _clear(self):
        self._all, self._files, self._lim = {}, {}, None
        super()._clear()

    def _run(self, stop):
        exe = find()
        if not exe:
            raise Off("none")
        self._all, bad, missed, told = {}, 0, 0, False
        try:
            hint = Folder(SESSIONS, 0x11)   # 檔名、寫入時間
        except OSError:
            hint = None
        try:
            while True:
                began, soon, rows = time.monotonic(), False, None
                if self._all or running(exe):
                    try:
                        rows, bad = tidy(ask(exe)), 0
                    except (OSError, ValueError, subprocess.SubprocessError):   # 剛好在更新：先當作沒變
                        bad += 1
                        if bad > 2:
                            raise
                if stop.on():
                    return
                self._why = ""
                if rows is not None:
                    soon, moved = self._see(rows)
                    if hint and moved and not told and not hint.ring.on():
                        missed += 1
                        if missed > 2:   # 狀態變了資料夾卻沒動（Claude Code 改版、背景的工作階段）：改成照時間問
                            hint.close()
                            hint = None
                elif self._lim:   # Claude 都關掉了，還是要說恢復了
                    self._limit(time.time())
                busy = any(s["st"] in ("run", "wait") for s in self._all.values())
                if soon:
                    sec = SURE
                elif hint:
                    sec = 20 if busy else 60   # 有變資料夾會說，這裡只是怕漏掉
                elif busy or not self._all:
                    sec = 4 if busy else 30
                else:
                    sec = 60 if self.hub.idle() > 300 else 8
                due, told = began + sec, False
                while True:
                    i = wait([stop, hint.ring] if hint else [stop], due - time.monotonic())
                    if i == 0:
                        return
                    if i is None:
                        break
                    hint.take()
                    told = True
                    if not soon:   # 一連串的變動合成一次，兩次至少隔 4 秒
                        due = min(due, max(time.monotonic() + .3, began + 4))
        finally:
            if hint:
                hint.close()

    def _see(self, rows):
        """跟上一次比：更新清單、該說的說。回傳 (要不要 2 秒後再看一次, 有沒有誰的狀態變了)。"""
        t, now, soon, moved, first, look = awake(), time.time(), False, False, not self._all, bool(self._lim)
        for i in [i for i in self._all if i not in rows]:   # 關掉了：拿掉，不說做完
            self._files.pop(i, None)
            if self._all.pop(i)["item"]:
                self.hub.drop("claude:" + i)
        for i, r in rows.items():
            s = self._all.setdefault(i, {"st": "", "raw": r["st"], "since": t, "t": t, "ran": 0, "at": now, "pid": r["pid"], "win": None, "item": None, "end": None})
            if r["menu"] and s["st"] == "idle":   # 閒著的時候自己打開的選單，不是在等你
                r["st"] = "idle"
            s["ran"], s["t"] = s["ran"] + (t - s["t"] if s["st"] == "run" else 0), t
            if r["st"] != s["raw"]:
                s["raw"], s["since"], moved = r["st"], t, True
            s.update(title=r["title"], dir=r["dir"], win=s["win"] if r["pid"] == s["pid"] else None, pid=r["pid"])
            if r["st"] != s["st"]:
                # 馬上就按掉的、停一下又接著跑的不要跳：隔 2 秒還是這樣才算
                if (r["st"] == "wait" or r["st"] == "idle" and s["ran"] > LONG) and t - s["since"] < SURE - .5:
                    soon = True
                else:
                    look = look or r["st"] == "idle"
                    self._turn(i, s, r, now)
            self._show(i, s, r, now)
        if look:
            self._limit(now, first)
        return soon, moved

    def _turn(self, i, s, r, now):
        """狀態真的變了。第一次看到的（剛啟動就在等的）只放進清單，不說。"""
        was, what, began = s["st"], "", now - s["ran"]
        s.update(st=r["st"], at=now - (s["t"] - s["since"]), end=None)
        if r["st"] == "run" and was != "wait":   # 回答完接著跑的算同一次
            s["ran"] = 0
        elif r["st"] == "wait" and was:
            what = "wait"
        elif r["st"] == "idle" and was == "run" and s["ran"] > LONG:
            end = self._last(i)
            if end and end[1] and end[0] < began:   # 更早以前的錯誤，不是這次
                end = None
            if end and end[1] == "limit" and end[2] > now:   # 額度用完才停的不是做完，由 _limit 說
                return
            r["ok"] = r["ok"] and not (end and end[1])
            what = "done" if r["ok"] else "fail"
        if what and not (self._win(s) and looking(s["win"], s["title"])):
            secs = {} if what == "wait" else {"secs": round(s["ran"])}
            s["end"] = secs and {"ok": r["ok"], **secs}
            self._show(i, s, r, now)   # 清單先有這一件再說：網頁要對得到
            self.hub.say(what, id="claude:" + i, src="Claude", title=s["title"], **secs)

    def _last(self, i):
        """這個工作階段最後一則回覆（見 last）。檔案沒變就用上次看的。"""
        path, when, got = self._files.get(i) or ("", 0, None)
        try:
            if not path:
                path = next(iter(glob.glob(os.path.join(CHATS, "*", glob.escape(i) + ".jsonl"))), "")
            new = path and os.stat(path).st_mtime_ns
            if path and new != when:
                when, got = new, last(path)
        except OSError:
            path, when, got = "", 0, None
        self._files[i] = (path, when, got)
        return got

    def _limit(self, now, quiet=False):
        """額度用完了沒：看最新的一則回覆是不是額度訊息。是就在清單放一件，寫幾點恢復；到了說一聲。
        換了帳號、加買額度的，之後會有新的回覆，就拿掉不說。quiet：剛打開時就這樣的只放清單。"""
        new, old = max((x for x in map(self._last, list(self._all)) if x), default=None), self._lim
        if new and new[1] == "limit" and new[2] > now:
            self._lim = (new[0], new[2])
            if not old or abs(old[1] - new[2]) > 60:
                self.hub.put({"id": "claude:limit", "src": "Claude", "icon": "hour", "title": "Claude", "text": "", "go": False, "kind": "limit", "at": new[0], "till": new[2]})
                if not quiet and not (self._was and abs(self._was - new[2]) <= 60):
                    self.hub.say("limit", id="claude:limit", src="Claude", title="Claude", till=new[2])
                self._was = new[2]
        elif old and (now >= old[1] or new and new[0] > old[0] + 60):   # 同一瞬間別的工作階段剛好回完的不算
            self._lim = None
            self.hub.drop("claude:limit")
            if now >= old[1]:
                self.hub.say("back", id="claude:limit", src="Claude", title="Claude")

    def _show(self, i, s, r, now):
        """清單上那一列；沒變就不送。"""
        old, item = s["item"], None
        if s["st"] == "run":
            item = {"kind": "run", "at": now - s["ran"]}
        elif s["st"] == "wait":
            item = {"kind": "wait", "at": s["at"], "why": r["why"]}
        elif s["end"]:
            item = {"kind": "end", "at": s["at"], **s["end"]}
        if item:
            item = {"id": "claude:" + i, "src": "Claude", "icon": "chat", "title": s["title"], "text": "", "go": bool(self._win(s)), **item}
            if old and old["kind"] == item["kind"] and abs(old["at"] - item["at"]) < 30:   # 差一點點的不算變（電腦睡過才會差很多）
                item["at"] = old["at"]
        if item != old:
            s["item"] = item
            self.hub.put(item) if item else self.hub.drop("claude:" + i)

    @staticmethod
    def _win(s):
        """它的視窗，找過就記著，關掉了重找；沒有是 0。"""
        if s["win"] is None or s["win"] and not _u32.IsWindow(s["win"]):
            s["win"] = window(s["pid"], s["dir"]) if s["pid"] else 0
        return s["win"]
