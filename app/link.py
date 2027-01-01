"""連動：把這台電腦上的事（Claude、開會、下載…）和別的程式送來的通知、進度、問題收在一起，給網頁顯示。

每一項預設關著；關著就不載入那個模組、不開執行緒。自己看的在 claudewatch.py、pcwatch.py、toastwatch.py，別的程式從 linkhttp.py 送進來
（怎麼用見 docs/api.md）。網頁用 wait() 等它變；文字由網頁組，這裡只給代號和資料。
"""
import ctypes
import datetime as dt
import json
import logging
import os
import re
import subprocess
import threading
import time

import updater

log = logging.getLogger("link")

KEYS = ("api", "claude", "meet", "focus", "bt", "dl", "toast", "agenda")
KEEP = 600            # 通知、做完的事、問完的問題留幾秒
ALONE = 60            # 不限時間的問題：問的程式幾秒沒來拿答案，就當它已經關掉
FOREVER = 3650 * 86400
LOST = 12 * 3600      # 沒消息的工作留多久：晚上跑到一半停掉的，早上還看得到
MOST = 50             # 最多幾件
SIZE = {"src": 24, "title": 60, "text": 120}
ODD = re.compile("[\x00-\x1f\x7f-\x9f\u200b\u200e\u200f\u2028-\u202e\u2060-\u206f\ufeff\ud800-\udfff]")   # 控制字元、會把字倒過來排的、壞掉的半個字
DONE = re.compile(r"\s*[✓✔✅☑]")   # 跟網頁的 GDONE 一樣：Google 的行程標題這樣開頭就是做完了


def clean(s, n):
    """變成一行純文字，最多 n 個字。"""
    s = " ".join(ODD.sub(" ", str(s or "")).split())
    return s if len(s) <= n else s[:n - 1] + "…"


def _pub(x):
    return {k: v for k, v in x.items() if k[0] != "_"}


def _look(x):
    """網頁看得出差別的部分。做完的時間差不到 10 秒當作沒變，才不會每次更新進度都叫醒網頁。"""
    if not x or x.get("_off"):
        return None
    return {**{k: v for k, v in _pub(x).items() if k not in ("at2", "left")}, "to": x.get("left") and round((x["at2"] + x["left"]) / 10)}


def eta(hist):
    """照最近的進度（[(時間, 0～1), …]）估還要幾秒；資料太少，或前後兩半的速度差一倍以上，就不估。"""
    (t0, p0), (t1, p1) = hist[0], hist[-1]
    if t1 - t0 < 5 or p1 - p0 < .002:
        return None
    if len(hist) > 2 and hist[-2][0] < t1:   # 同一瞬間送兩次的不比
        tm, pm = min(hist[1:-1], key=lambda h: abs(h[0] * 2 - t0 - t1))
        a, b = (pm - p0) / (tm - t0), (p1 - pm) / (t1 - tm)
        if max(a, b) > 2 * min(a, b):
            return None
    return (1 - p1) * (t1 - t0) / (p1 - p0)


class Hub:
    """cfg：整份設定，save()：存起來。app：主程式給的 version、idle()、open(網址)、song()、events()、mine(行程)、act(代號)。"""

    def __init__(self, folder, cfg, save, app):
        self.cfg, self.app, self.idle, self._save, self._path = cfg, app, app.idle, save, os.path.join(folder, "link.json")
        self._kept = os.path.join(folder, "stay.json")   # 不按不收的通知
        self.key = ""                          # 接口的金鑰
        self._switch = threading.Lock()        # 一次只開關一項
        self._src, self._bad = {}, set()       # 載入過的來源；打不開的
        self._cv = threading.Condition()       # 下面這些都要先拿到它
        self._ver, self._turn = 0, 0           # 有變就加 1；現在輪到第幾個 wait()
        self._n = int(time.time() * 1000)      # say、add 的編號從現在的毫秒數往上加：重開後網頁手上的舊編號不會把新的擋掉
        self._items, self._says, self._asks, self._adds = {}, [], {}, {}
        self._spoke, self._quiet, self._calm = [], set(), (0.0, 0.0)   # _calm：最近一次開會、專注從什麼時候到什麼時候
        self._told, self._soft, self._swept = 0.0, 0.0, time.time()   # _soft：只有進度變了，等到這個時間才叫醒網頁
        self._line, self._mine = None, None    # 網頁說的：現在這句歌詞、島上自己打的行程

    # ---------- 開關 ----------
    def on(self):
        v = self.cfg.get("link")
        return [k for k in KEYS if v.get(k)] if isinstance(v, dict) else []

    def start(self):
        """程式打開時叫一次。全部關著就什麼都不做。"""
        def work():
            with self._switch:
                for k in self.on():
                    self._run(k)
        if "api" in self.on():
            self._stay_load()
        if self.on():
            threading.Thread(target=work, name="link", daemon=True).start()

    def close(self):
        """島要結束了：link.json 改成沒開，別的程式就不會一直試著連。"""
        if "api" in self._src:
            try:
                self._src["api"].stop(True)
            except Exception:  # noqa: BLE001
                log.exception("close failed")

    def _run(self, key):
        """打開一項。第一次才載入（寫成一般的 import，打包時才找得到）；載入不了、打不開都只影響這一項。"""
        try:
            if key == "agenda":
                return self._agenda()
            if key not in self._src:
                if key == "api":
                    from linkhttp import Server as Make
                elif key == "claude":
                    from claudewatch import Claude as Make
                elif key == "toast":
                    from toastwatch import Toasts as Make
                else:
                    import pcwatch
                    Make = getattr(pcwatch, {"meet": "Meet", "focus": "Focus", "bt": "Bluetooth", "dl": "Downloads"}[key])
                self._src[key] = Make(self)
            self._src[key].start()
            self._bad.discard(key)
        except Exception:  # noqa: BLE001
            log.exception("%s failed", key)
            self._bad.add(key)

    def _halt(self, key):
        try:
            if key == "agenda":
                self._agenda()
            elif key in self._src:
                self._src[key].stop()
        except Exception:  # noqa: BLE001
            log.exception("%s stop failed", key)
        self._bad.discard(key)
        self.drop_src(key)
        self.quiet(key, False)
        if not {"api", "agenda"} & set(self.on()):
            self._line = self._mine = None     # 網頁之後不會再說，不要留著舊的

    def _agenda(self):
        """島上自己打的行程、待辦要不要一起寫進 agenda.json（gcal.py），給這台電腦上的 Claude 看。"""
        self.app.mine({k: self._mine[k] for k in ("events", "todos")} if self._mine and "agenda" in self.on() else None)

    def set(self, key, on):
        if key in KEYS:
            with self._switch:
                self.cfg["link"] = {**{k: False for k in KEYS}, **{k: True for k in self.on()}, key: bool(on)}
                self._save()
                (self._run if on else self._halt)(key)
                self._bump()
        return self.state()

    def state(self):
        """給設定頁。關著的不載入、不問。"""
        out, on = {}, self.on()
        for k in KEYS:
            s = {}
            if k in on and k in self._src and k not in self._bad:
                try:
                    s = self._src[k].status()
                except Exception:  # noqa: BLE001
                    log.exception("%s status failed", k)
                    s = {"ok": False, "why": "error"}
            elif k in on and k in self._bad:
                s = {"ok": False, "why": "error"}
            out[k] = {"ok": True, "why": "", **s, "on": k in on}
        out["meet"]["skip"] = self.cfg.get("linkSkip") or []
        return out

    def skip(self, exe, on):
        """這個程式用麥克風、鏡頭時不算開會。"""
        exe = clean(exe, 100)
        have = [x for x in self.cfg.get("linkSkip") or [] if x.lower() != exe.lower()]
        self.cfg["linkSkip"] = have + [exe] if on and exe else have
        self._save()
        return self.state()

    def pick(self, app, on):
        """這個程式的 Windows 通知要不要放到島上。"""
        name = {a["id"]: a["name"] for a in self.state()["toast"].get("apps", ())}.get(app)
        have = [a for a in self.cfg.get("linkToast") or [] if a["id"] != app]
        self.cfg["linkToast"] = have + [{"id": app, "name": name}] if on and name else have
        self._save()
        return self.state()

    # ---------- 金鑰 ----------
    def remember(self, on, port=None, new=False):
        """link.json：這台電腦上的小程式自己讀這個檔，就知道埠和金鑰。不放在 config.json，那份會整個送給網頁。"""
        import secrets
        try:
            with open(self._path, encoding="utf-8") as f:
                d = json.load(f)
            key = d["key"] if re.fullmatch(r"[\w-]{40,}", d["key"]) else ""
        except (OSError, ValueError, KeyError, TypeError):
            d, key = {}, ""
        self.key = key if key and not new else secrets.token_urlsafe(32)
        with open(self._path + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"v": 1, "on": on, "port": port or d.get("port") or 47771, "key": self.key}, f)
        updater.move(self._path + ".tmp", self._path, 2)   # 別的程式剛好在讀的時候換不過去，等一下再試

    def new_key(self):
        if "api" in self.on():
            self.remember(True, new=True)
        return self.state()

    # ---------- 來源用的 ----------
    @staticmethod
    def _owner(item_id):
        k = str(item_id).split(":")[0]
        return "api" if k in ("job", "note", "ask") else k

    def put(self, item):
        """新增或更新一件進行中的事，用 id 認。關掉之後才送來的不收（來源的執行緒晚一點才停）。"""
        if self._owner(item["id"]) in self.on():
            self._put(item)

    def _put(self, item, soft=False):
        now = time.time()
        with self._cv:
            old = self._items.get(item["id"])
            x = {"src": "", "title": "", "text": "", "at": old["at"] if old and old["kind"] == item["kind"] else now, **item, "_t": now}
            x.update({k: clean(x[k], n) for k, n in SIZE.items()})
            if x["kind"] in ("note", "end") and now - self._since(x["at"], now) >= KEEP:
                return self.drop(x["id"])
            if old and old.get("_off") and (old["kind"], old["at"]) == (x["kind"], x["at"]):
                x["_off"] = True   # 使用者按過 ×：換了狀態才再出現
            self._items[x["id"]] = x
            if len(self._items) > MOST:   # 先丟通知和做完的，再丟別的程式送來的，最後才是自己看到的
                del self._items[min(self._items.values(), key=lambda i: ({"note": 0, "end": 0, "job": 1}.get(i["kind"], 2), i["_t"]))["id"]]
            if _look(old) == _look(x):
                return
            if soft and 0 <= now - self._told < 1:
                self._soft = self._told + 1
                self._cv.notify_all()   # 等著的重算要等多久
            else:
                self._bump()

    def drop(self, item_id):
        with self._cv:
            if self._items.pop(item_id, None):
                self._bump()

    def drop_src(self, key):
        with self._cv:
            for i in [i for i in self._items if self._owner(i) == key]:
                del self._items[i]
            if key == "api":
                for a in self._asks.values():
                    self._settle(a, "closed")
            self._bump()

    def say(self, what, **kw):
        """說一次。同一個來源 30 秒內最多 6 次，多的不說。"""
        now, src = time.time(), (self._owner(kw.get("id", "")), clean(kw.get("src"), SIZE["src"]))   # 別的程式也可以說自己叫 Claude，要分開算
        with self._cv:
            self._spoke = [x for x in self._spoke if 0 <= now - x[0] < 30]   # 負的：電腦的時鐘往回調了
            if [s for _, s in self._spoke].count(src) >= 6:
                return
            self._spoke.append((now, src))
            self._n += 1
            x = {"n": self._n, "what": what, "id": "", **kw, "_t": now}
            x.update({k: clean(x.get(k), n) for k, n in SIZE.items()})
            self._says = [s for s in self._says if now - s["_t"] < 20] + [x]
            self._bump()

    def quiet(self, key, on):
        """開會、專注中。"""
        with self._cv:
            now = self._quiet | {key} if on and key in self.on() else self._quiet - {key}
            if now != self._quiet:
                t = time.time()
                self._calm = (self._calm[0] if self._quiet or 0 <= t - self._calm[1] < KEEP else t, t)   # 剛結束又開始：上一段收著的還要留著
                self._quiet = now
                self._bump()

    def hush(self):
        return "meet" if "meet" in self._quiet else "focus" if self._quiet else ""

    # ---------- 網頁 ----------
    def _bump(self):
        with self._cv:
            self._ver, self._told, self._soft = self._ver + 1, time.time(), 0.0
            self._cv.notify_all()

    def wait(self, ver, seen):
        """有變就回，沒變最多等 10 秒（全部關著時 30 秒）。同時只留一個在等：新的來了，舊的馬上回去。"""
        with self._cv:
            self._turn += 1
            me, end = self._turn, time.monotonic() + (10 if self.on() else 30)
            self._cv.notify_all()
            while True:
                due, left = self._sweep(), end - time.monotonic()
                if self._ver != ver or self._turn != me or left <= 0:
                    break
                self._cv.wait(min(due, left))
            now = time.time()
            return {"ver": self._ver, "on": self.on(), "quiet": self.hush(),
                    "items": [_pub(x) for x in sorted(self._items.values(), key=lambda x: x["at"]) if not x.get("_off")],
                    "say": [_pub(x) for x in self._says if x["n"] > seen and 0 <= now - x["_t"] < (20 if seen else 5)],
                    "ask": [_pub(a) for a in self._asks.values() if a["_state"] == "waiting"],
                    "add": [_pub(a) for a in self._adds.values() if "_done" not in a]}

    def _sweep(self):
        """時間到了的事：過期的拿掉、工作太久沒消息、問題沒人回答。回傳最快再幾秒又有事。"""
        now, due = time.time(), 60.0
        gap, self._swept = now - self._swept, now
        if self._soft and now >= self._soft:
            self._bump()
        for x in list(self._items.values()):
            job = x["kind"] == "job"
            if job and gap > 60:
                x["_t"] = min(now, x["_t"] + gap)   # 電腦剛睡醒，這段時間誰都送不了：不算沒消息
            if job or x["kind"] in ("note", "end"):
                left = (x["_t"] + (LOST if x["bad"] else x["_stale"]) if job else self._since(x["at"], now) + KEEP) - now
                if left <= 0 and job and not x["bad"] and not x.get("_off"):
                    x["bad"], left = True, LOST
                    self.say("lost", id=x["id"], src=x["src"], title=x["title"])
                    self._bump()
                elif left <= 0:
                    self.drop(x["id"])
                    continue
                due = min(due, left)
        for i, a in list(self._asks.items()):
            if gap > 60 and a.get("_seen"):
                a["_seen"] = min(now, a["_seen"] + gap)   # 電腦剛睡醒，問的程式也還沒來得及
            left = (a["until"] if a["_state"] == "waiting" else a["_t"] + KEEP) - now
            if a["_state"] == "waiting" and a.get("_seen"):
                left = a["_seen"] + ALONE - now
            if left <= 0 and a["_state"] == "waiting":
                self._settle(a, "closed" if a.get("_seen") else "timeout")
            elif left <= 0:
                del self._asks[i]
            else:
                due = min(due, left)
        return max(.01, min(due, self._soft - now) if self._soft else due)

    def _since(self, at, now):
        """通知、做完的從什麼時候開始算 10 分鐘：開會、專注時來的，從結束後才算，不然開完會清單已經空了。"""
        a, b = self._calm
        return at if not a <= at <= (now if self._quiet else b) else now if self._quiet else b

    def act(self, item_id, what, arg=None):
        """使用者點了（open）、按 ×（drop）、選了第 arg 個答案（answer）。"""
        with self._cv:
            x, a = self._items.get(item_id), self._asks.get(str(item_id)[4:]) if str(item_id).startswith("ask:") else None
            if a and what in ("drop", "answer"):
                ok = a["_state"] == "waiting" and (what == "drop" or type(arg) is int and 0 <= arg < len(a["options"]))
                if ok:
                    self._settle(a, "closed" if what == "drop" else "answered", arg)
                if not (ok and what == "answer" and arg == 0 and a.get("_url")):
                    return ok
                x, what = a, "open"   # 不按不收的通知，按了「打開」
            if what == "drop" and x:
                x["_off"] = True
                self._bump()
                return True
        if what != "open":
            return False
        if x and x.get("_url"):
            return bool(self.app.open(x["_url"]))
        src = self._src.get(self._owner(item_id))
        try:
            return bool(hasattr(src, "open") and src.open(item_id))
        except Exception:  # noqa: BLE001
            log.exception("open failed")
            return False

    def tell(self, info):
        """網頁說的：現在這句、下一句歌詞；島上自己打的行程、待辦、計時。"""
        if "line" in info:
            self._line = ((self.app.song() or {}).get("id"), info.get("line") or "", info.get("nextLine") or "")
        if isinstance(info.get("mine"), dict):
            self._mine = {k: [e for e in info["mine"].get(k) or [] if isinstance(e, dict) and all(isinstance(e.get(m), t) for m, t in need.items())]
                          for k, need in (("events", {"date": str, "title": str}), ("todos", {"title": str}), ("timers", {"title": str, "end": (int, float)}))}
            if "agenda" in self.on():
                self._agenda()

    def done(self, n, result):
        """網頁做完第 n 件「加行程」。"""
        with self._cv:
            if n not in self._adds or not isinstance(result, dict):
                return False
            self._adds[n]["_done"] = result
            self._cv.notify_all()
            return True

    # ---------- 別的程式（linkhttp.py 檢查過內容才叫） ----------
    def note(self, title, text="", src="", url="", stay=False):
        """說一聲。stay：留在島上，按了才收；同一個程式、同一個標題再送一次就換掉舊的。"""
        if stay:
            return self._stay(title, text, src, url)
        with self._cv:
            self._n += 1
            i = f"note:{self._n}"
            self._put({"id": i, "kind": "note", "icon": "bell", "src": src, "title": title, "text": text, "go": bool(url), "_url": url})
            self.say("note", id=i, src=src, title=title, text=text)

    def job(self, name, state="running", **new):
        """有進度的工作。new 是這次有給的：title、text、src、url、progress、eta、stale；沒給的照上次。"""
        now, i = time.time(), "job:" + name
        with self._cv:
            old = self._items.get(i)
            was = old if old and (old["kind"] == "job" or state != "running") else None   # 做完了又送來進度：是新的一次
            at, d = was["_from"] if was else now, {"title": name, "text": "", "src": "", "url": "", "progress": None, "stale": 600, **(was["_d"] if was else {}), **new}
            x = {"id": i, "icon": "bars", **{k: d[k] for k in SIZE}, "go": bool(d["url"]), "_url": d["url"], "_from": at,
                 "_d": {k: v for k, v in d.items() if k != "eta"}}
            if state == "running":
                p, h, left = d["progress"], was["_hist"] if was else [], d.get("eta")
                if p is None or h and p < h[-1][1]:   # 倒退：換下一段了，從頭估
                    h = []
                if p is not None:
                    if left is None and h:
                        left = eta(h + [(now, p)])
                    if not h or now - h[-1][0] >= 1:   # 留最近 5 分鐘；很久才更新一次的，至少留 4 筆
                        h = [y for k, y in enumerate(h) if now - y[0] < 300 or k > len(h) - 4] + [(now, p)]
                return self._put({**x, "kind": "job", "at": at, "at2": now, "p": p if p is None else round(p, 3), "left": left if left is None else round(left),
                                  "bad": False, "_stale": d["stale"], "_hist": h}, soft=bool(was and not was["bad"]))
            again = was and was["kind"] == "end"
            self._put({**x, "kind": "end", "ok": state == "done", "at": was["at"] if again else now, "secs": was["secs"] if again else round(now - at)})
            if not again:
                self.say("done" if state == "done" else "fail", id=i, src=x["src"], title=x["title"], text=x["text"], secs=round(now - at))

    def job_drop(self, name):
        with self._cv:
            there = "job:" + name in self._items
            self.drop("job:" + name)
            return there

    def _stay(self, title, text, src, url, at=0):
        """不按不收的通知：當成一個沒有人在等答案的問題，網頁照問題的樣子放。最多留 10 則，再多就丟最舊的。"""
        tr = getattr(self.app, "tr", lambda zh, en: zh)
        with self._cv:
            old = [i for i, a in self._asks.items() if a["_state"] == "waiting" and a.get("_note")]
            same = [i for i in old if self._asks[i]["_note"] == (src, title)]
            for i in same or old[:-9]:
                del self._asks[i]
            self._ask(title, [tr("打開", "Open")] * bool(url) + [tr("知道了", "Got it")], text, src, FOREVER, note=True, _note=(src, title), _url=url, **({"at": at} if at else {}))
            self._stay_save()

    def _stay_save(self):
        """還沒按的存一份：島更新、重開之後還在。"""
        l = [{"title": a["_note"][1], "text": a["text"], "src": a["_note"][0], "url": a["_url"], "at": a["at"]} for a in self._asks.values() if a["_state"] == "waiting" and a.get("_note")]
        try:
            if l:
                with open(self._kept + ".tmp", "w", encoding="utf-8") as f:
                    json.dump(l, f, ensure_ascii=False)
                updater.move(self._kept + ".tmp", self._kept, 2)
            elif os.path.exists(self._kept):
                os.remove(self._kept)
        except OSError as e:
            log.warning("stay.json: %s", e)

    def _stay_load(self):
        try:
            with open(self._kept, encoding="utf-8") as f:
                l = [x for x in json.load(f) if all(isinstance(x[k], str) for k in ("title", "text", "src", "url")) and isinstance(x["at"], (int, float))]
        except FileNotFoundError:
            return
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.warning("stay.json: %s", e)
            return
        for x in l[-10:]:
            self._stay(**x)

    def ask(self, title, options, text="", src="", timeout=120):
        """問一句，回傳代號；已經有 10 個還沒回答就不收，回 None。timeout 是 0：留到有人按，或問的程式 60 秒沒來拿答案。"""
        with self._cv:
            if sum(a["_state"] == "waiting" and not a.get("_note") for a in self._asks.values()) >= 10:
                return None
            return self._ask(title, options, text, src, timeout or FOREVER, **({} if timeout else {"_seen": time.time()}))

    def _ask(self, title, options, text, src, timeout, **more):
        import secrets
        i, now = secrets.token_hex(4), time.time()
        self._asks[i] = {"id": "ask:" + i, "at": now, "src": src, "title": title, "text": text, "options": [clean(o, 20) for o in options],
                         "until": now + timeout, "_state": "waiting", "_options": options, "_t": now, **more}
        self._bump()
        return i

    def _settle(self, a, state, index=None):
        if a["_state"] == "waiting":
            a.update(_state=state, _t=time.time(), _index=index)
            if a.get("_note"):
                self._stay_save()
            self._bump()

    def ask_wait(self, i, seconds, gone=lambda: False):
        """等到有人按、時間到或 seconds 秒。gone()：問的人已經走了就不等。沒有這個問題回 None。"""
        end = time.monotonic() + seconds
        with self._cv:
            while True:
                a = self._asks.get(i)
                if a and a.get("_seen"):
                    a["_seen"] = time.time()
                due, a, left = self._sweep(), self._asks.get(i), end - time.monotonic()
                if a is None:
                    return None
                if a["_state"] != "waiting" or left <= 0 or gone():
                    return {"id": i, "state": a["_state"], **({"answer": a["_options"][a["_index"]], "index": a["_index"]} if a["_state"] == "answered" else {})}
                self._cv.wait(min(due, left, 2))   # 2 秒看一次問的人還在不在

    def ask_drop(self, i):
        with self._cv:
            a = self._asks.get(i)
            if a:
                self._settle(a, "closed")
            return bool(a)

    def add(self, what, seconds=5):
        """加行程、待辦、計時：存在網頁那邊，請網頁做。回傳網頁的結果；沒人做回 None。"""
        with self._cv:
            self._n += 1
            n = self._n
            self._adds[n] = {"n": n, **what}
            self._bump()
            self._cv.wait_for(lambda: "_done" in self._adds[n], seconds)
            return self._adds.pop(n).get("_done")

    def song(self):
        t = self.app.song()
        if not t:
            return None
        mine = self._line if self._line and self._line[0] == t["id"] else ("", "", "")   # 剛換歌，網頁還沒說新的那句
        return {"title": t["title"], "artist": t["artist"], "playing": t["playing"], "pos": round(t["pos"], 1), "dur": round(t["dur"], 1),
                "line": mine[1], "next": mine[2]}

    def timers(self):
        now = time.time()
        return [{"title": t["title"], "left": round(t["end"] - now)} for t in (self._mine or {}).get("timers", []) if t["end"] > now]

    def todos(self):
        return [{"title": t["title"]} for t in (self._mine or {}).get("todos", [])]

    def plans(self, days=14):
        """今天起 days 天的行程：日曆的，加上島上自己打的；兩邊都有的只留日曆那筆。"""
        a, out, seen = dt.date.today(), [], set()
        b = (a + dt.timedelta(days=days - 1)).isoformat()
        for where, events in (("google", self.app.events()), ("island", (self._mine or {}).get("events", []))):
            for e in events:
                sig = (e["date"], e.get("time") or "", re.sub(r"\s", "", e["title"]))
                if a.isoformat() <= e["date"] <= b and not (where == "island" and sig in seen):
                    seen.add(sig)
                    out.append({"date": e["date"], "time": e.get("time") or "", "end": e.get("end") or "", "title": e["title"], "note": e.get("note") or "",
                                "from": where, "done": bool(e.get("done") or where == "google" and DONE.match(e["title"])),
                                "_first": e.get("d0", e["date"]) == e["date"]})
        return sorted(out, key=lambda e: (e["date"], e["time"] or "99:99"))

    def next(self):
        """下一件還沒到、還沒做完的行程。連著好幾天的只算第一天。"""
        now = time.strftime("%Y-%m-%d %H:%M")
        e = next((e for e in self.plans(125) if not e["done"] and e["_first"] and f"{e['date']} {e['time'] or '99:99'}" >= now), None)
        return e and {k: e[k] for k in ("title", "date", "time", "end", "note")}

    # ---------- 設定頁的「複製」 ----------
    def example(self, what):
        """docs/api.md 的第一段範例，curl 那段填好埠和金鑰。"""
        with open(self._path, encoding="utf-8") as f:
            d = json.load(f)
        return EXAMPLES[what].replace("47771", str(d["port"])).replace("你的金鑰", d["key"])


# 跟 docs/api.md 一樣（有測試會檢查）。curl 的內容用單引號：cmd 和 PowerShell 會把雙引號吃掉，單引號在哪裡都貼得過去（見 linkhttp.py 的 _body）
EXAMPLES = {
    "key": "你的金鑰",
    "curl": """curl.exe http://127.0.0.1:47771/v1/notify -H "Authorization: Bearer 你的金鑰" -H "Content-Type: application/json" -d "{'title':'跑完了','text':'花了 12 分'}\"""",
    "ps": """$link = Get-Content "$env:APPDATA\\LyricIsland\\link.json" -Raw | ConvertFrom-Json
$body = @{ title = "跑完了"; text = "花了 12 分" } | ConvertTo-Json
Invoke-RestMethod "http://127.0.0.1:$($link.port)/v1/notify" -Method Post -Headers @{ Authorization = "Bearer $($link.key)" } -ContentType "application/json; charset=utf-8" -Body $body""",
    "py": """import http.client, json, os

with open(os.path.expandvars(r"%APPDATA%\\LyricIsland\\link.json"), encoding="utf-8") as f:
    link = json.load(f)
c = http.client.HTTPConnection("127.0.0.1", link["port"], timeout=3)
c.request("POST", "/v1/notify", json.dumps({"title": "跑完了", "text": "花了 12 分"}),
          {"Authorization": "Bearer " + link["key"], "Content-Type": "application/json"})
print(c.getresponse().read().decode())""",
}


def _downloads():
    """使用者的「下載」資料夾（可能搬到別的磁碟）。"""
    guid, p = (ctypes.c_byte * 16)(), ctypes.c_wchar_p()
    ctypes.windll.ole32.CLSIDFromString(ctypes.c_wchar_p("{374DE290-123F-4565-9164-39C4925E467B}"), guid)
    ctypes.windll.shell32.SHGetKnownFolderPath(guid, 0, None, ctypes.byref(p))
    path = p.value
    ctypes.windll.ole32.CoTaskMemFree(p)
    return path or os.path.join(os.path.expanduser("~"), "Downloads")


def save_script(src, folder=None, show=True):
    """把 island.py 存到「下載」，在檔案總管選起來。已經有同名、內容不同的就換名字（island_2.py），不蓋掉使用者改過的。"""
    folder = folder or _downloads()
    with open(src, "rb") as f:
        data = f.read()
    for i in range(1, 100):
        path = os.path.join(folder, f"island_{i}.py" if i > 1 else "island.py")
        try:
            with open(path, "xb") as f:
                f.write(data)
        except FileExistsError:
            with open(path, "rb") as f:
                if f.read() != data:
                    continue
        break
    if show:
        subprocess.Popen(f'"{os.environ["SystemRoot"]}\\explorer.exe" /select,"{path}"')   # 不寫完整路徑會先跑自己資料夾裡同名的
    return path
