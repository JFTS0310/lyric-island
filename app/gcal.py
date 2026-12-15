"""Google 行事曆（唯讀）：讀使用者存在 gcal.txt 的 iCal 網址（在設定裡按「貼上」加入，或自己打開檔案貼），整理成網頁要的行程。

私人 iCal 網址等同密碼：只留在使用者電腦的 gcal.txt，不傳給網頁、不寫進 log。
"""
import datetime as dt
import hashlib
import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import icalendar
import recurring_ical_events

log = logging.getLogger("gcal")

DAYS = 42          # 往後看幾天，全部列出來（一週課表可以看到第 6 週）
FAR = 125          # 再往後到第幾天只列單次活動（口試、放榜這種），每週重複的課不列
EVERY = 300        # 幾秒重抓一次
RETRY = 60         # 抓失敗時幾秒後再試
MAX_BYTES = 30 * 2 ** 20
AHEAD = re.compile(r"提前提醒\s*[:：]?\s*(\d{1,2})\s*天")   # 活動說明裡寫了就照這個天數提早提醒（說明的其他內容不給網頁）
URL_OK = re.compile(r"https://calendar\.google\.com/calendar/ical/([^/\s?#]+)/(?:private-[\w-]+|public)/basic\.ics")
TEMPLATE = """# 把 Google 行事曆的「iCal 格式的私人網址」貼在最下面，一行一個，存檔後幾秒內島就會讀到。
# 在哪裡找：電腦開 Google 日曆 → 右上角齒輪「設定」→ 左邊點你的日曆 → 最下面「整合日曆」→「iCal 格式的私人網址」→ 複製。
# 這個網址等同密碼，拿到的人看得到你所有行程，不要傳給別人。不小心外流時，在同一個地方按「重設」，再貼新的。
# 開頭是 # 的行不會讀。不想連動了就把網址刪掉。

"""


def read_urls(text):
    """回傳 (網址清單, 看不懂的有幾行)。"""
    urls, bad = [], 0
    for line in text.splitlines():
        line = re.sub(r"^webcal://", "https://", line.strip().strip("\"'<>"))
        if not line or line.startswith("#"):
            continue
        if not URL_OK.fullmatch(line):
            bad += 1
        elif line not in urls:
            urls.append(line)
    return urls, bad


def _local(v, tz):
    """iCal 的時間轉成這台電腦的時區；沒寫時區的當作本地時間。"""
    if v.tzinfo is None:
        return v
    return v.astimezone(tz).replace(tzinfo=None)


def _declined(ev, owner):
    who = ev.get("ATTENDEE") or []
    for a in who if isinstance(who, list) else [who]:
        if str(a).lower() == "mailto:" + owner and str(a.params.get("PARTSTAT", "")).upper() == "DECLINED":
            return True
    return False


def _back(today):
    """課表可以看上一週：往前讀到上週一。"""
    return today.weekday() + 7


def _occurrences(cal, a, b):
    """展開 a 到 b 的活動。有一筆的重複規則壞掉時只跳過那一筆，其他照常。"""
    try:
        return recurring_ical_events.of(cal).between(a, b)
    except Exception:  # noqa: BLE001
        groups = {}
        for ev in cal.walk("VEVENT"):
            groups.setdefault(str(ev.get("UID")), []).append(ev)
        zones, out, bad = cal.walk("VTIMEZONE"), [], 0
        for evs in groups.values():
            one = icalendar.Calendar()
            for c in zones + evs:
                one.add_component(c)
            try:
                out += recurring_ical_events.of(one).between(a, b)
            except Exception:  # noqa: BLE001
                bad += 1
        log.warning("skipped %d unreadable events", bad)
        return out


def parse(text, today, owner="", tz=None, days=DAYS, far=FAR, back=0):
    """把一份 .ics 展開成 today 起 days 天內的行程（重複的活動、跨日的活動都拆成一天一筆）；
    之後到第 far 天只留單次活動。跨日的每一筆都有 to（真正的最後一天，可能超過讀的範圍）。"""
    cal = icalendar.Calendar.from_ical(text)
    since = today - dt.timedelta(days=back)
    last, end_far = today + dt.timedelta(days=days - 1), today + dt.timedelta(days=max(far, days) - 1)
    repeats = {str(ev.get("UID")) for ev in cal.walk("VEVENT") if ev.get("RRULE") or ev.get("RDATE") or ev.get("RECURRENCE-ID")}
    out = []
    # 前後多抓一天：活動的時區跟這台電腦不同時，換算後可能落在隔壁那天
    for ev in _occurrences(cal, since - dt.timedelta(days=1), end_far + dt.timedelta(days=2)):
        if str(ev.get("STATUS", "")).upper() == "CANCELLED" or _declined(ev, owner):
            continue
        start, end = ev.start, ev.end
        timed = isinstance(start, dt.datetime)
        if timed:
            start, end = _local(start, tz), _local(end, tz)
            d0 = start.date()
            d1 = (end - dt.timedelta(microseconds=1)).date() if end > start else d0
        else:
            d0, d1 = start, end - dt.timedelta(days=1) if end > start else start
        key = hashlib.sha1(f'{owner}|{ev.get("UID")}|{start.isoformat()}'.encode()).hexdigest()[:12]
        # k：同一個活動（改時間也一樣）用同一個，提早提醒的設定記在這上面
        k = "g" + hashlib.sha1(f'{owner}|{ev.get("UID")}'.encode()).hexdigest()[:12]
        base = {"id": "g" + key, "k": k, "d0": d0.isoformat(), "r": str(ev.get("UID")) in repeats, "title": " ".join(str(ev.get("SUMMARY") or "").split())[:80],
                "note": " ".join(str(ev.get("LOCATION") or "").split())[:80]}
        until = last if base["r"] else end_far   # 每週重複的只列前 6 週
        if d0 > until:
            continue
        m = AHEAD.search(str(ev.get("DESCRIPTION") or ""))
        if m:
            base["ah"] = min(int(m[1]), 60)
        day = max(d0, since)
        # 跨日的有時間活動：第一天畫到 24:00，et／to 記真正在哪天幾點結束；最後一天清晨（6 點前）就結束的，
        # 當成 00:00 開始的一段（跨夜），其他中間的日子算整天
        late_end = timed and d1 > d0 and end.time() <= dt.time(6, 0)
        while day <= min(d1, until):
            first = timed and day == d0
            e = {**base, "date": day.isoformat(), "time": start.strftime("%H:%M") if first else "",
                 "end": ("" if not first else "24:00" if d1 > d0 or end.date() > d0 else end.strftime("%H:%M"))}
            if first and d1 > d0:
                e.update(et=end.strftime("%H:%M"), to=d1.isoformat())
            elif late_end and day == d1:
                e.update(time="00:00", end=end.strftime("%H:%M"))
            elif d1 > d0:
                e["to"] = d1.isoformat()
            out.append(e)
            day += dt.timedelta(days=1)
    return sorted(out, key=lambda e: (e["date"], e["time"] or "99:99", e["title"]))


def _fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "LyricIsland", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = r.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES or not data.lstrip().startswith(b"BEGIN:VCALENDAR"):
        raise NotCalendar
    return data.decode("utf-8", "replace")


def _calname(text, owner):
    """設定裡列出來的日曆名稱：Google 匯出的名稱，沒有就用帳號。"""
    m = re.search(r"(?m)^X-WR-CALNAME:(.*?)\r?$", text[:4000])
    return (m[1].strip() if m else "")[:60] or owner


def _merge(lists):
    """好幾個日曆合在一起；別的日曆已經有同一天、同時間、同名稱的就不重複列。"""
    out, seen = [], {}
    for i, events in enumerate(lists):
        for e in events:
            sig = (e["date"], e["time"], e["end"], e["title"].casefold())
            first = seen.setdefault(sig, (i, len(out)))
            if first[0] == i:
                out.append(e)
            elif e.get("ah") and not out[first[1]].get("ah"):
                out[first[1]] = {**out[first[1]], "ah": e["ah"]}
    return sorted(out, key=lambda e: (e["date"], e["time"] or "99:99", e["title"]))


class NotCalendar(ValueError):
    """抓到的不是日曆：多半是要先登入的 Wi-Fi 給的網頁。"""


class Calendar:
    def __init__(self, folder):
        self.path = os.path.join(folder, "gcal.txt")
        self._cache_path = os.path.join(folder, "gcal_cache.json")   # 上次抓到的內容，沒網路時照樣有行程
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._parsed = {}      # 網址 → (內容指紋＋日期, 行程)，內容沒變就不重算
        self._snap = {"v": 0, "state": "none", "events": [], "cals": 0, "at": "", "list": []}
        self._texts = {}
        try:
            with open(self._cache_path, encoding="utf-8") as f:
                self._texts = {str(k): str(v) for k, v in json.load(f).items()}
        except (OSError, ValueError, AttributeError):
            pass

    def start(self):
        threading.Thread(target=self._run, name="gcal", daemon=True).start()

    def get(self, have=None):
        """have：網頁手上的版本，沒變就回 None。"""
        with self._lock:
            return None if have == self._snap["v"] else dict(self._snap)

    def reload(self):
        self._wake.set()

    def add(self, text):
        """加一個網址（使用者從 Google 日曆複製的）。ok＝加好了，same＝本來就有，bad＝不是 iCal 私人網址。"""
        new, _ = read_urls(str(text or "")[:5000])
        if not new:
            return "bad"
        old = self._read_file() or TEMPLATE
        have, _ = read_urls(old)
        new = [u for u in new if u not in have]
        if not new:
            return "same"
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(old.rstrip("\n") + "\n" + "\n".join(new) + "\n")
        self.reload()
        return "ok"

    def open_file(self):
        """用記事本打開設定檔自己貼，沒有就先放一份寫好說明的。存檔後幾秒內會讀到。"""
        if not os.path.exists(self.path):
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(TEMPLATE)
        os.startfile(self.path)

    def clear(self):
        """中斷連動：網址和上次抓到的內容都刪掉。"""
        for p in (self.path, self._cache_path):
            try:
                os.remove(p)
            except OSError:
                pass
        self.reload()

    def _read_file(self):
        try:
            with open(self.path, encoding="utf-8-sig", errors="replace") as f:
                return f.read()
        except OSError:
            return ""

    def _run(self):
        text, due = None, 0.0
        while True:
            try:
                now = self._read_file()
                if now != text or time.time() >= due or self._wake.is_set():
                    self._wake.clear()
                    text = now
                    due = time.time() + (EVERY if self.refresh(text) else RETRY)
            except Exception as e:  # noqa: BLE001
                # 錯誤訊息裡可能有網址，只記種類
                log.warning("refresh failed: %s", type(e).__name__)
                due = time.time() + RETRY
            self._wake.wait(3)

    def refresh(self, text, fetch=_fetch):
        """抓一次、更新給網頁的內容。全部成功回 True。"""
        urls, bad = read_urls(text)
        today, per, info, error, dirty, got = dt.date.today(), [], [], "", False, 0
        keep = {self._key(u) for u in urls}
        for k in [k for k in self._texts if k not in keep]:
            del self._texts[k]
            dirty = True
        for url in urls:
            k, owner, st = self._key(url), urllib.parse.unquote(URL_OK.fullmatch(url)[1]), "ok"
            try:
                new = fetch(url)
                got += 1
                # DTSTAMP 每次抓都不一樣，不算有改
                new = re.sub(r"(?m)^DTSTAMP.*\r?\n", "", new)
                if new != self._texts.get(k):
                    self._texts[k] = new
                    dirty = True
            except urllib.error.HTTPError as e:
                log.warning("calendar %s: http %s", k, e.code)
                gone = e.code in (401, 403, 404, 410)   # 只看這一個網址，不能用累積的 error，不然會誤刪別的日曆
                st = "gone" if gone else "offline"
                if gone and self._texts.pop(k, None) is not None:
                    dirty = True   # 網址已經重設或不能看了，舊的行程也不要留著
            except NotCalendar:
                log.warning("calendar %s: not a calendar", k)
                st = "wifi"
            except Exception as e:  # noqa: BLE001
                log.warning("calendar %s: %s", k, type(e).__name__)
                st = "offline"
            mine = []
            if k in self._texts:
                try:
                    mine = self._events(k, self._texts[k], today, owner.lower())
                except Exception as e:  # noqa: BLE001
                    log.warning("calendar %s: parse %s", k, type(e).__name__)
                    st = "parse" if st == "ok" else st
            per.append(mine)
            info.append({"name": _calname(self._texts.get(k, ""), owner), "state": st, "n": len({e["k"] for e in mine})})
            if st != "ok" and error != "gone":
                error = st if st == "gone" else error or st
        if dirty:
            self._save()
        state = error or ("bad" if bad else "ok" if urls else "none")
        events = _merge(per)[:1500]
        with self._lock:
            s = self._snap
            at = time.strftime("%H:%M") if got else s["at"] if urls else ""
            new = {"state": state, "events": events, "cals": len(urls), "at": at, "list": info}
            if any(s[k] != v for k, v in new.items()):
                self._snap = {"v": s["v"] + 1, **new}
        return not error

    @staticmethod
    def _key(url):
        return hashlib.sha1(url.encode()).hexdigest()[:12]

    def _events(self, k, text, today, owner):
        mark = (hash(text), today)
        if self._parsed.get(k, (None,))[0] != mark:
            self._parsed[k] = (mark, parse(text, today, owner, back=_back(today)))
        return self._parsed[k][1]

    def _save(self):
        try:
            with open(self._cache_path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(self._texts, f, ensure_ascii=False)
            os.replace(self._cache_path + ".tmp", self._cache_path)
        except OSError:
            pass
