"""本機的 HTTP 接口：別的程式把通知、進度、問題送到島上，也能加行程、看現在的歌。每個網址怎麼用見 docs/api.md。

只聽 127.0.0.1（別台電腦連不到），每個請求都要金鑰，瀏覽器送來的一律不收；沒有執行指令、開檔案、讀檔案的功能。
金鑰擋不住已經在這台電腦上、用同一個帳號跑的程式。
"""
import datetime as dt
import hmac
import http.client
import http.server
import io
import json
import logging
import re
import socket
import threading
import time
import urllib.parse

from link import SIZE, clean

log = logging.getLogger("linkhttp")

PORTS = (*range(47771, 47791), 0)   # 照順序試，都被占用就隨便一個空的；用哪個寫在 link.json
BODY = 64 * 1024     # 內容最大
CONNS = 16           # 同時幾條連線
SLOW = 15            # 一個請求幾秒內要送完
BURST, RATE = 40, 10   # 瞬間幾個、之後每秒幾個


class Bad(Exception):
    """(HTTP 代碼, 代號, 一句話)"""


def pack(code, data, head=False):
    body = json.dumps(data, ensure_ascii=False).encode("utf-8", "replace")
    return (f"HTTP/1.1 {code} {http.client.responses[code]}\r\nContent-Type: application/json; charset=utf-8\r\nContent-Length: {len(body)}\r\n"
            "Cache-Control: no-store\r\nConnection: close\r\n\r\n").encode() + (b"" if head else body)


class Bucket:
    """一個請求拿一個，拿完就要等：每秒補 rate 個，最多存 burst 個。"""

    def __init__(self, rate=RATE, burst=BURST):
        self.rate, self.burst = rate, burst
        self.n, self.at, self.lock = burst, time.monotonic(), threading.Lock()

    def take(self):
        with self.lock:
            now = time.monotonic()
            self.n, self.at = min(self.burst, self.n + (now - self.at) * self.rate), now
            ok = self.n >= 1
            self.n -= ok
            return ok


class Reader(io.RawIOBase):
    """讀一個請求。限制總共多久、多大：一次送一個字的，也不會一直占著一條連線。"""

    def __init__(self, sock):
        self.sock, self.end, self.room = sock, time.monotonic() + SLOW, BODY + 32 * 1024

    def readable(self):
        return True

    def readinto(self, b):
        left = self.end - time.monotonic()
        if left <= 0 or self.room <= 0:
            raise TimeoutError
        self.sock.settimeout(left)
        n = self.sock.recv_into(b)
        self.room -= n
        return n


# ---------- 檢查送來的內容 ----------
def text(d, k, n, need=False):
    v = d.get(k)
    if v is not None and not isinstance(v, str):
        raise Bad(400, "value", f"{k} 要是文字")
    v = clean(v, n)
    if need and not v:
        raise Bad(400, "value", f"{k} 不能是空的")
    return v


def num(d, k, lo, hi, default=None):
    v = d.get(k)
    if v is None:
        return default
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
        raise Bad(400, "value", f"{k} 要是 {lo}～{hi} 的數字")
    return v


def web(d):
    v = d.get("url")
    if v is None or v == "":
        return ""
    # 引號、空白都轉成 %22、%20：點了之後網址會放進瀏覽器的命令列
    u = urllib.parse.quote(v.strip(), safe="!#$%&'()*+,/:;=?@[]~", errors="replace") if isinstance(v, str) else ""
    if len(u) > 2000 or not re.match(r"https?://[^/?#]", u, re.I):
        raise Bad(400, "value", "url 只收 http:// 或 https:// 開頭的")
    return u


def day(d, k):
    v = d.get(k)
    try:
        if re.fullmatch(r"\d{4}-\d\d-\d\d", v) and dt.date.fromisoformat(v):
            return v
    except (TypeError, ValueError):
        pass
    raise Bad(400, "value", f"{k} 要是 2026-12-30 這種日期")


def clock(d, k):
    v = d.get(k)
    if v is None or v == "":
        return ""
    if not isinstance(v, str) or not re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]", v):
        raise Bad(400, "value", f"{k} 要是 14:00 這種時間")
    return v


class Handler(http.server.BaseHTTPRequestHandler):
    """一條連線只做一個請求，回完就關。"""
    protocol_version = "HTTP/1.1"   # PowerShell 送內容前會先問能不能送，1.1 才會回它

    def setup(self):
        self.connection, self.hub = self.request, self.server.hub
        self.rfile, self.wfile = io.BufferedReader(Reader(self.connection)), self.connection.makefile("wb", 0)

    def handle(self):
        self.handle_one_request()

    def log_message(self, *a):
        pass

    def send_error(self, code, message=None, explain=None):   # 連請求都看不懂時 http.server 會叫這個，本來是回一頁 HTML
        self._fail(*((405, "method", "這個網址不能這樣用") if code == 501 else (int(code), "request", "看不懂這個請求")))

    def _fail(self, code, error, message):
        self.connection.settimeout(SLOW)
        self.connection.sendall(pack(code, {"error": error, "message": message}, self.command == "HEAD"))
        # 還沒讀的內容收掉再關，不然 Windows 會直接切斷，對方看不到這個回答
        try:
            self.connection.shutdown(socket.SHUT_WR)
            self.connection.settimeout(.3)
            end = time.monotonic() + 1
            while self.connection.recv(65536) and time.monotonic() < end:
                pass
        except OSError:
            pass

    def _check(self):
        """可以收回 None，不能就回 (HTTP 代碼, 代號, 一句話)。"""
        h, port = self.headers, self.server.port
        if self.command == "OPTIONS" or h.get("Origin") is not None or h.get("Sec-Fetch-Site") is not None:
            return 403, "browser", "不收瀏覽器網頁送來的"
        if [x.strip().lower() for x in h.get_all("Host") or []] not in ([f"127.0.0.1:{port}"], [f"localhost:{port}"]):   # 惡意網域改指到這台電腦時，這裡會是它的名字
            return 403, "host", f"Host 要是 127.0.0.1:{port}"
        way, _, key = (h.get("Authorization") or "").partition(" ")
        if way.lower() != "bearer" or not key or not hmac.compare_digest(key.strip().encode("utf-8", "replace"), self.hub.key.encode()):
            return 401, "key", "金鑰不對"

    def _go(self):
        why = self._check()
        if not self.server.rate[why is None].take():   # 沒有金鑰的分開算，不會把正常的擠掉
            why = 429, "fast", f"太快了，每秒最多 {RATE} 個"
        try:
            if why:
                raise Bad(*why)
            r = self._route()
            self.connection.settimeout(SLOW)
            self.connection.sendall(pack(200, r))
        except Bad as e:
            self._fail(*e.args)
        except (ConnectionError, TimeoutError):
            raise
        except Exception:  # noqa: BLE001
            log.exception("request failed")
            self._fail(500, "error", "島這邊出錯了")

    do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = _go

    def _route(self):
        path, _, query = self.path.partition("?")
        p = [urllib.parse.unquote(x) for x in path.strip("/").split("/")]
        ways = WAYS.get(p[1]) if p[0] == "v1" and len(p) in (2, 3) else None
        if not ways:
            raise Bad(404, "path", "沒有這個網址")
        fn = ways.get((self.command, len(p) > 2))
        if not fn:
            raise Bad(405, "method", "這個網址不能這樣用")
        return fn(self, self._body()) if self.command == "POST" else fn(self, p[-1], dict(urllib.parse.parse_qsl(query)))

    def _body(self):
        h = self.headers
        if h.get_content_type() != "application/json":
            raise Bad(415, "type", "Content-Type 要是 application/json")
        if not re.fullmatch(r"[0-9]{1,12}", h.get("Content-Length") or ""):
            raise Bad(411, "length", "要有 Content-Length")
        n = int(h["Content-Length"])
        if n > BODY:
            raise Bad(413, "big", "內容最多 64 KB")
        raw = self.rfile.read(n)
        if len(raw) < n:
            raise ConnectionError
        try:
            s = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            s = raw.decode("mbcs", "replace")   # 有的程式照 Windows 的語言送（Big5）
        if '"' not in s:
            s = s.replace("'", '"')   # 雙引號會被 Windows 的命令列吃掉，所以整段用單引號也可以
        try:
            d = json.loads(s)
        except (ValueError, RecursionError):
            d = None
        if not isinstance(d, dict):
            raise Bad(400, "json", "內容要是 JSON，像 {\"title\": \"跑完了\"}")
        self.server.saw(text(d, "source", SIZE["src"]))
        return d

    def _gone(self):
        """對方已經斷線了。"""
        try:
            self.connection.settimeout(0)
            return not self.connection.recv(1, socket.MSG_PEEK)
        except BlockingIOError:
            return False
        except OSError:
            return True

    @staticmethod
    def _query(q, k, lo, hi, default):
        try:
            return num({k: float(q[k])} if k in q else {}, k, lo, hi, default)
        except ValueError:
            raise Bad(400, "value", f"{k} 要是 {lo}～{hi} 的數字") from None

    # ---------- 每個網址 ----------
    def _state(self, _, q):
        h = self.hub
        return {"app": "lyric-island", "version": h.app.version, "song": h.song(), "next": h.next(), "timers": h.timers(), "quiet": h.hush()}

    def _agenda(self, _, q):
        h = self.hub
        return {"events": [{k: v for k, v in e.items() if k[0] != "_"} for e in h.plans(int(self._query(q, "days", 1, 42, 14)))],
                "todos": h.todos(), "timers": h.timers()}

    def _notify(self, d):
        if not isinstance(d.get("stay", False), bool):
            raise Bad(400, "value", "stay 要是 true 或 false")
        self.hub.note(text(d, "title", SIZE["title"], True), text(d, "text", SIZE["text"]), text(d, "source", SIZE["src"]), web(d), d.get("stay", False))
        return {"ok": True}

    def _job(self, d):
        state = d.get("state") or "running"
        if state not in ("running", "done", "failed"):
            raise Bad(400, "value", "state 要是 running、done 或 failed")
        new = {k: text(d, f, SIZE[k]) for k, f in (("title", "title"), ("text", "text"), ("src", "source")) if d.get(f) is not None}   # 沒給的照上次
        if not new.get("title"):
            new.pop("title", None)
        if d.get("url") is not None:
            new["url"] = web(d)
        if "progress" in d:
            new["progress"] = num(d, "progress", 0, 1)
        if d.get("stale") is not None:
            new["stale"] = num(d, "stale", 10, 86400)
        self.hub.job(text(d, "id", 60, True), state, eta=num(d, "eta", 0, 30 * 86400), **new)
        return {"ok": True}

    def _job_drop(self, name, q):
        if not self.hub.job_drop(clean(name, 60)):
            raise Bad(404, "id", "沒有這件工作")
        return {"ok": True}

    def _ask(self, d):
        o, wait = d.get("options"), num(d, "wait", 0, 120, 0)
        if not isinstance(o, list) or not 1 <= len(o) <= 4 or not all(isinstance(x, str) and clean(x, 20) for x in o):
            raise Bad(400, "value", "options 要是 1～4 個文字")
        if len({clean(x, 20) for x in o}) < len(o):
            raise Bad(400, "value", "有兩個選項看起來一樣：每個只顯示 20 個字，前面寫不一樣的")
        last = num(d, "timeout", 0, 600, 120)
        if 0 < last < 5:
            raise Bad(400, "value", "timeout 要是 5～600 的數字，或 0（留到有人按）")
        i = self.hub.ask(text(d, "title", SIZE["title"], True), o, text(d, "text", SIZE["text"]), text(d, "source", SIZE["src"]), last)
        if not i:
            raise Bad(429, "many", "已經有 10 個問題還沒回答")
        r = self.hub.ask_wait(i, wait, self._gone)
        if wait and r["state"] == "waiting" and self._gone():
            self.hub.ask_drop(i)   # 還沒拿到代號就走了：答了也沒有人收
        return r

    def _ask_get(self, i, q):
        r = self.hub.ask_wait(i, self._query(q, "wait", 0, 120, 0), self._gone)
        if not r:
            raise Bad(404, "id", "沒有這個問題")
        return r

    def _ask_drop(self, i, q):
        if not self.hub.ask_drop(i):
            raise Bad(404, "id", "沒有這個問題")
        return {"ok": True}

    def _add(self, d):
        kind = d.get("kind")
        if kind is None:
            what = {"do": "text", "text": text(d, "text", SIZE["text"], True)}
        elif kind == "event":
            what = {"do": kind, "title": text(d, "title", SIZE["title"], True), "date": day(d, "date"), "time": clock(d, "time"), "end": clock(d, "end"), "note": text(d, "note", SIZE["text"])}
        elif kind == "todo":
            what = {"do": kind, "title": text(d, "title", SIZE["title"], True)}
        elif kind == "timer":
            what = {"do": kind, "min": num({"minutes": d.get("minutes") or 0}, "minutes", 1, 1440), "title": text(d, "title", SIZE["title"])}
        else:
            raise Bad(400, "value", "kind 要是 event、todo 或 timer")
        if not self.server.adds.take():
            raise Bad(429, "fast", "加太快了，10 秒後再加下一個")
        r = self.hub.add(what)
        if r is None:
            raise Bad(503, "not_ready", "島還沒準備好，等一下再試")
        if not r.get("ok"):
            raise Bad(400, "unclear", clean(r.get("error"), 120) or "島看不懂這句，換個寫法，像「明天 14:00 考試」")
        return {"ok": True, **{k: r[k] for k in ("kind", "title", "date", "time", "end", "dup") if k in r}}

    def _do(self, d):
        what = d.get("do")
        if what not in ("play", "pause", "next", "prev", "show", "hide"):
            raise Bad(400, "value", "do 要是 play、pause、next、prev、show 或 hide")
        return {"ok": bool(self.hub.app.act(what))}


# 網址 → {(方法, 後面有沒有代號): 做什麼}
WAYS = {"state": {("GET", False): Handler._state},
        "agenda": {("GET", False): Handler._agenda},
        "notify": {("POST", False): Handler._notify},
        "job": {("POST", False): Handler._job, ("DELETE", True): Handler._job_drop},
        "ask": {("POST", False): Handler._ask, ("GET", True): Handler._ask_get, ("DELETE", True): Handler._ask_drop},
        "add": {("POST", False): Handler._add},
        "do": {("POST", False): Handler._do}}


class Server:
    """收連線、一條一個執行緒。沒用 http.server 的 ThreadingHTTPServer：它不限制幾條，沒人連時每秒也要醒來兩次。"""
    key = "api"

    def __init__(self, hub):
        self.hub, self.port, self.rate = hub, 0, {True: Bucket(), False: Bucket()}
        self.adds = Bucket(.1, 30)   # 加行程另外算：程式寫錯一直加，會把島存東西的地方塞滿
        self._sock, self._why = None, ""
        self._lock, self._conns, self._last = threading.Lock(), set(), {}

    def start(self):
        if self._sock:
            return
        for port in PORTS:
            s = socket.socket()
            try:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)   # 別的程式不能搶同一個埠來騙金鑰
                s.bind(("127.0.0.1", port))
                s.listen(32)
                break
            except OSError:
                s.close()
        else:
            self._why = "port"
            log.warning("no free port")
            return
        self.port = s.getsockname()[1]
        try:
            self.hub.remember(True, self.port)
        except Exception:
            s.close()
            raise
        self._sock, self._why = s, ""
        threading.Thread(target=self._accept, args=(s,), name="linkhttp", daemon=True).start()
        log.info("listening on 127.0.0.1:%d", self.port)

    def stop(self, leaving=False):
        """leaving：島要結束了（更新、重開、關掉）。問題不回「關掉了」，問的程式等島回來會再問一次。"""
        s, self._sock, self._why = self._sock, None, ""
        if not s:
            return
        s.close()
        if not leaving:
            self.hub.drop_src("api")   # 正在等答案的先放掉，讓它們回給對方
        end = time.monotonic() + .5
        while self._conns and time.monotonic() < end:
            time.sleep(.01)
        with self._lock:
            left, self._conns = self._conns, set()   # 切斷後它的執行緒最多再等 15 秒才發現，不用等它
        for c in left:
            try:
                c.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self.hub.remember(False)
        log.info("closed")

    def status(self):
        with self._lock:
            last = [{"src": s, "at": t} for s, t in reversed(self._last.items())]
        return {"ok": not self._why, "why": self._why, "port": self.port, "last": last}

    def saw(self, src):
        """設定頁的「最近送來的」，留 5 個。"""
        with self._lock:
            self._last.pop(src, None)
            self._last[src] = time.time()
            if len(self._last) > 5:
                del self._last[next(iter(self._last))]

    def _accept(self, s):
        while True:
            try:
                conn, _ = s.accept()
            except OSError:
                if s.fileno() < 0:   # 關掉了
                    return
                time.sleep(.05)
                continue
            with self._lock:
                full = len(self._conns) >= CONNS
                if not full:
                    self._conns.add(conn)
            if full:
                try:
                    conn.settimeout(0)
                    conn.send(pack(429, {"error": "busy", "message": f"同時最多 {CONNS} 條連線"}))
                except OSError:
                    pass
                conn.close()
            else:
                threading.Thread(target=self._serve, args=(conn,), name="linkhttp", daemon=True).start()

    def _serve(self, conn):
        try:
            Handler(conn, None, self)
        except OSError:   # 對方走了、送太慢
            pass
        except Exception:  # noqa: BLE001
            log.exception("connection failed")
        finally:
            with self._lock:
                self._conns.discard(conn)
            conn.close()
