"""行事曆（唯讀）：讀使用者存在 gcal.txt 的 iCal 網址（在設定裡按「貼上」加入，或自己打開檔案貼），整理成網頁要的行程。
Google 日曆，和給得出 .ics 網址的別家（Moodle、Canvas、Outlook、Todoist、iCloud…）都可以。

私人 iCal 網址等同密碼：只留在使用者電腦的 gcal.txt，不傳給網頁、不寫進 log。
"""
import datetime as dt
import hashlib
import html
import json
import logging
import math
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
SLOW = 900         # 別家的（學校網站）隔久一點
RETRY = 60         # 抓失敗時幾秒後再試
MAX_BYTES = 30 * 2 ** 20
NO_CLASS = re.compile(r"停課|取消|放假|不上課|no class|cancel", re.I)
AHEAD = re.compile(r"提前提醒\s*(?:[:：]\s*)?(\d{1,2})\s*天")   # 活動說明裡寫了就照這個天數提早提醒（說明只另外拿會議連結，其他內容不給網頁）
URL_OK = re.compile(r"https://calendar\.google\.com/calendar/ical/([^/\s?#]+)/(?:private-[\w-]+|public)/basic\.ics")
ICS = re.compile(r"https://(?!calendar\.google\.com/)(?:[\w-]+\.)+[a-z]{2,24}(?::\d{1,5})?/[^\s<>\"'\\]{4,2000}", re.I)   # 別家的：加之前先抓抓看是不是日曆
LOOKS = re.compile(r"\.ics(?:[?#]|$)|/calendar/export_execute\.php\?|/export/ical", re.I)   # 等使用者複製時，像這樣的才去抓
TOO_OFTEN = ("SECONDLY", "MINUTELY", "HOURLY")   # 展開會有幾百萬筆
TEMPLATE = """# 把 Google 行事曆的「iCal 格式的私人網址」貼在最下面，一行一個，存檔後幾秒內島就會讀到。
# 在哪裡找：電腦開 Google 日曆 → 右上角齒輪「設定」→ 左邊點你的日曆 → 最下面「整合日曆」→「iCal 格式的私人網址」→ 複製。
# 別家的也可以，只要給得出 .ics 網址：Moodle（行事曆 → 匯出 → 取得行事曆網址）、Canvas（行事曆 → 行事曆訂閱源）、Outlook、Todoist、iCloud。
# 這個網址等同密碼，拿到的人看得到你所有行程，不要傳給別人。不小心外流時，在同一個地方按「重設」，再貼新的。
# 開頭是 # 的行不會讀。不想連動了就把網址刪掉。

"""


# 只認「進會議室」的網址：電話撥入、錄影、說明頁、下載頁都不算
MEET = re.compile(r"""https://(?:
    meet\.google\.com/(?:[a-z]{3}-[a-z]{4}-[a-z]{3}|lookup/[\w-]+)
  | (?:[\w-]+\.)*zoom\.us/(?:j|w|s|my|wc/join|wc(?=/\d))/[^\s<>"'\\\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]+
  | teams\.(?:microsoft\.com|live\.com|cloud\.microsoft)/(?:l/meetup-join|meet)/[^\s<>"'\\\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]+
  | (?:[\w-]+\.)*webex\.com/(?:(?:meet|join)/|[\w-]+/j\.php)[^\s<>"'\\\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]*
)""", re.I | re.X)
SAFE = re.compile(r"https://[\w.-]+\.safelinks\.protection\.outlook\.com/[^\s<>\"']*?[?&]url=([^&\s<>\"']+)[^\s<>\"']*", re.I)
GOOGLE = re.compile(r"https://www\.google\.com/url\?(?:[^\s<>\"']*?&)?q=([^&\s<>\"']+)[^\s<>\"']*", re.I)


def meet_url(ev):
    """Google 自己的會議欄位 → 地點 → 說明。說明是 HTML，連結可能被 Outlook 或 Google 包過一層。"""
    for k in ("X-GOOGLE-CONFERENCE", "LOCATION", "DESCRIPTION"):
        s = html.unescape(str(ev.get(k) or "")[:20000])   # 太長的，比對時整個程式會停好幾秒
        for wrap in (SAFE, GOOGLE):
            s = wrap.sub(lambda m: urllib.parse.unquote(m[1]), s)
        m = MEET.search(s)
        if m:
            return m[0].rstrip(".,;:!?([{<)]}>、。，；：！？）】」』")[:600]
    return ""


def read_urls(text):
    """回傳 (網址清單, 看不懂的有幾行)。"""
    urls, bad = [], 0
    for line in text.splitlines():
        line = re.sub(r"^webcal://", "https://", line.strip().strip("\"'<>"))
        if not line or line.startswith("#"):
            continue
        if not (URL_OK.fullmatch(line) or ICS.fullmatch(line)):
            bad += 1
        elif line not in urls:
            urls.append(line)
    return urls, bad


def who(url):
    """日曆的代號，給設定頁看、移除時認。Google 是帳號；別家是網站名稱加幾個字（同一個網站可能有兩個），看不出網址。"""
    m = URL_OK.fullmatch(url)
    return urllib.parse.unquote(m[1]) if m else urllib.parse.urlsplit(url).hostname + "/" + hashlib.sha1(url.encode()).hexdigest()[:4]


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


def _fix_yearly(cal):
    """「每年、5 號」沒寫月份：Google 當成開始那個月，照 iCal 標準卻是每個月 5 號（8/5 的生日會跑到 1/5）。補上月份。"""
    for ev in cal.walk("VEVENT"):
        rule = ev.get("RRULE")
        if isinstance(rule, dict) and str((rule.get("FREQ") or [""])[0]).upper() == "YEARLY" and rule.get("BYMONTHDAY") \
                and not any(rule.get(k) for k in ("BYMONTH", "BYWEEKNO", "BYYEARDAY")) and ev.get("DTSTART"):
            rule["BYMONTH"] = [ev["DTSTART"].dt.month]


def _tame(cal):
    """別家的日曆：一天超過 24 次的、間隔寫 0 的算不完，不展開，只留第一次。活動裡面的提醒用不到，拿掉（一層包一層的會吃光記憶體）。"""
    often = lambda x: (str((x.get("FREQ") or [""])[0]).upper() in TOO_OFTEN or 0 in (x.get("INTERVAL") or [])
                       or math.prod(len(x.get(k) or "1") for k in ("BYHOUR", "BYMINUTE", "BYSECOND")) > 24)
    for ev in cal.walk("VEVENT"):
        ev.subcomponents = []
        rule = ev.get("RRULE")
        if any(often(x) for x in (rule if isinstance(rule, list) else [rule]) if isinstance(x, dict)):
            del ev["RRULE"]


# Moodle 的事件名稱是「作業一已經過期」「小考一 關閉」「小考一 啟用」（中文語言包就這樣寫），還沒到就寫過期會看錯
MOODLE = [(re.compile(p, re.I), t) for p, t in (
    (r"(.+?)\s*已經過期無法計分|(.+?) is due to be graded", ("評分截止", "grading due")),
    (r"這 ?SCORM ?活動在'(.+)'關閉|(.+?)\s*(?:已經過期|已?到期|已?關閉|應該要完成)|(.+?) (?:is due|closes|should be completed)", ("截止", "due")),
    (r"這 ?SCORM ?活動在'(.+)'啟用|(.+?)\s*(?:已?開啟|啟用)|(.+?) opens", ("開放", "opens")))]
CUT = re.compile(r"截止|繳|期限|deadline|due\b", re.I)


def _school(ev, name, moodle):
    """Moodle、Canvas 的活動：（名稱, 課名）。期限類寫清楚是「截止」，島才會提早提醒。不是學校的回 None。"""
    uid = str(ev.get("UID") or "")
    if moodle:
        course = " ".join(str(c) for c in getattr(ev.get("CATEGORIES"), "cats", []))
        for rule, (zh, en) in MOODLE:
            m = rule.fullmatch(name)
            if m and ev.start == ev.end:
                name = next(filter(None, m.groups()))
                name += "" if zh == "截止" and CUT.search(name) else f" {zh if re.search('[\u4e00-\u9fff]', name + course) else en}"
                break
        return name, course
    if uid.startswith("event-"):   # Canvas：「作業一 [EE101]」
        m = re.fullmatch(r"(.*\S)\s*\[([^\[\]]{1,60})\]", name)
        name, course = (m[1], m[2]) if m else (name, "")
        if "assignment" in uid and not CUT.search(name):
            name += " 截止" if re.search("[\u4e00-\u9fff]", name + course) else " due"
        return name, course
    return None


def _few(ev):
    """只重複幾次的（7 次以內，或兩週內就結束）。"""
    rule = ev.get("RRULE")
    if not rule:
        return False
    try:
        if rule.get("COUNT"):
            return int(rule["COUNT"][0]) <= 7
        until, start = (rule.get("UNTIL") or [None])[0], ev["DTSTART"].dt
        day = lambda x: x.date() if isinstance(x, dt.datetime) else x
        return bool(until) and (day(until) - day(start)).days < 14
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def parse(text, today, owner="", tz=None, days=DAYS, far=FAR, back=0):
    """把一份 .ics 展開成 today 起 days 天內的行程（重複的活動、跨日的活動都拆成一天一筆）；
    之後到第 far 天只留單次活動。跨日的每一筆都有 to（真正的最後一天，可能超過讀的範圍）。"""
    cal = icalendar.Calendar.from_ical(text)
    _fix_yearly(cal)
    _tame(cal)
    moodle = "Moodle" in str(cal.get("PRODID") or "")
    since = today - dt.timedelta(days=back)
    last, end_far = today + dt.timedelta(days=days - 1), today + dt.timedelta(days=max(far, days) - 1)
    repeats = {str(ev.get("UID")) for ev in cal.walk("VEVENT") if ev.get("RRULE") or ev.get("RDATE") or ev.get("RECURRENCE-ID")}
    repeats -= {str(ev.get("UID")) for ev in cal.walk("VEVENT") if _few(ev)}   # 「連兩天的口試」不是每週的課
    names = {str(ev.get("UID")): str(ev.get("SUMMARY") or "").strip() for ev in cal.walk("VEVENT") if not ev.get("RECURRENCE-ID")}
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
        uid, name = str(ev.get("UID")), str(ev.get("SUMMARY") or "").strip()
        # 每週的課只把其中一次改名（「電子學 期末考」）：那次當成單次的事，提醒也跟整串分開
        own = uid in repeats and ev.get("RECURRENCE-ID") and name != names.get(uid, name) and not NO_CLASS.search(name)
        tag = "|" + ev["RECURRENCE-ID"].dt.isoformat() if own else ""
        key = hashlib.sha1(f'{owner}|{ev.get("UID")}|{start.isoformat()}'.encode()).hexdigest()[:12]
        # k：同一個活動（改時間也一樣）用同一個，提早提醒的設定記在這上面
        k = "g" + hashlib.sha1(f'{owner}|{uid}{tag}'.encode()).hexdigest()[:12]
        title, course = _school(ev, " ".join(name.split()), moodle) or (name, "")
        note = "・".join(x for x in (course, " ".join(str(ev.get("LOCATION") or "").split())) if x)
        base = {"id": "g" + key, "k": k, "d0": d0.isoformat(), "r": uid in repeats and not own, "title": " ".join(title.split())[:80], "note": note[:80]}
        u = meet_url(ev)
        if u:
            base["u"] = u   # 只給網頁的「加入會議」；不放進 agenda（連結可能帶密碼）
        until = last if base["r"] else end_far   # 每週重複的只列前 6 週
        if d0 > until:
            continue
        m = AHEAD.search(str(ev.get("DESCRIPTION") or ""))
        if m:
            base["ah"] = min(int(m[1]), 60)
        # sure：「16:00～17:00 截止」真正的期限是結束時間。說明寫了「期限 17:00」「17:00 前」、xx:59、或長度是自己拉的才算；
        # 自己在 Google 加的 17:00 截止會被自動拉成 17:00～18:00，不能當成 18:00
        clock = rf"(?<!\d)(?:0?{end.hour}{'|24' if end.time() == dt.time(0) else ''})[:：]{end.minute:02d}(?!\d)" if timed else ""
        if timed and (end.minute == 59 or end - start not in (dt.timedelta(minutes=30), dt.timedelta(hours=1))
                      or re.search(rf"(?:期限|截止|due)[^\d\n]{{0,6}}{clock}|{clock}\s*(?:前|截止|止)", str(ev.get("DESCRIPTION") or ""), re.I)):
            base["sure"] = 1
        day = max(d0, since)
        # 跨日的有時間活動：第一天畫到 24:00，et／to 記真正在哪天幾點結束；最後一天清晨（6 點前）就結束的，
        # 當成 00:00 開始的一段（跨夜），其他中間的日子算整天
        late_end = timed and (d1 - d0).days == 1 and dt.time(0) < end.time() <= dt.time(6, 0)
        et = ("24:00" if end.time() == dt.time(0) else end.strftime("%H:%M")) if timed else ""
        while day <= min(d1, until):
            first = timed and day == d0
            e = {**base, "date": day.isoformat(), "time": start.strftime("%H:%M") if first else "",
                 "end": ("" if not first else "24:00" if d1 > d0 or end.date() > d0 else end.strftime("%H:%M"))}
            if first and d1 > d0:
                e.update(et=et, to=d1.isoformat())
            elif late_end and day == d1:
                e.update(time="00:00", end=end.strftime("%H:%M"))
            elif d1 > d0:
                e["to"] = d1.isoformat()
                if timed and day == d1:
                    e["et"] = et
            out.append(e)
            day += dt.timedelta(days=1)
    return sorted(out, key=lambda e: (e["date"], e["time"] or "99:99", e["title"]))


class _Https(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith("https://"):
            raise NotCalendar   # 網址等同密碼，不能轉到沒加密的
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch(url, seconds=20):
    req = urllib.request.Request(url, headers={"User-Agent": "LyricIsland", "Cache-Control": "no-cache"})
    data, end = bytearray(), time.monotonic() + 3 * seconds   # timeout 只管每一次等多久；一直給一點點的，總共也不能等太久
    with urllib.request.build_opener(_Https).open(req, timeout=seconds) as r:
        while len(data) <= MAX_BYTES and (part := r.read1(65536)):
            data += part
            if time.monotonic() > end:
                raise OSError("too slow")
    data = data.lstrip(b"\xef\xbb\xbf \t\r\n")
    if len(data) > MAX_BYTES or not data.startswith(b"BEGIN:VCALENDAR"):
        raise NotCalendar
    if b"END:VCALENDAR" not in data[-200:]:
        raise OSError("cut short")   # 下載到一半斷掉：當成沒連上，留著上次的行程
    return data.decode("utf-8", "replace")


def _calname(text, owner):
    """設定裡列出來的日曆名稱：檔案裡寫的名稱，沒有就用帳號或網站名稱。"""
    m = re.search(r"(?m)^X-WR-CALNAME(?:;[^:\r\n]*)?:(.*?)\r?$", text[:4000])
    return (re.sub(r"\\(.)", r"\1", m[1]).strip() if m else "")[:60] or ("Moodle " if "Moodle" in text[:600] else "") + owner.split("/")[0]


def _merge(lists):
    """好幾個日曆合在一起（c：第幾個日曆）；別的日曆已經有同一天、同時間、同名稱的就不重複列。"""
    out, seen = [], {}
    for i, events in enumerate(lists):
        for e in events:
            sig = (e["date"], e["time"], e["end"], e["title"].casefold())
            first = seen.setdefault(sig, (i, len(out)))
            if first[0] == i:
                out.append({**e, "c": i})
            elif e.get("ah") and not out[first[1]].get("ah"):
                out[first[1]] = {**out[first[1]], "ah": e["ah"], **({"sure": 1} if e.get("sure") else {})}
    return sorted(out, key=lambda e: (e["date"], e["time"] or "99:99", e["title"]))


class NotCalendar(ValueError):
    """抓到的不是日曆：多半是要先登入的 Wi-Fi 給的網頁。"""


class Calendar:
    def __init__(self, folder):
        self.path = os.path.join(folder, "gcal.txt")
        self._cache_path = os.path.join(folder, "gcal_cache.json")   # 上次抓到的內容，沒網路時照樣有行程
        self._agenda_path = os.path.join(folder, "agenda.json")      # 整理好的行程，給這台電腦上的 Claude Code 看（不含網址）
        self._poke_path = os.path.join(folder, "gcal_poke")          # 別的程式動過這個檔就馬上重讀（Claude Code 加完行程用）
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._watch, self._watch_id, self._gone = "off", 0, set()
        self._parsed = {}      # 網址 → (內容指紋＋日期, 行程)，內容沒變就不重算
        self._when = {}        # 別家的網址 → 上次抓到的時間
        self._mine, self._last = None, ([], [], None)   # _mine：島上自己打的行程（使用者有打開才給）
        self._snap = {"v": 0, "state": "", "events": [], "cals": 0, "at": "", "list": []}
        self._texts, self._bad, self._good, self._saved, self._fails = {}, {}, 0.0, 0.0, 0   # _bad：連續幾次說網址不能用；_good：上次抓到的時間
        try:
            with open(self._cache_path, encoding="utf-8") as f:
                self._texts = {str(k): str(v) for k, v in json.load(f).items()}
            self._good = float(self._texts.pop("_at", 0))
        except (OSError, ValueError, AttributeError):
            pass

    def start(self):
        threading.Thread(target=self._run, name="gcal", daemon=True).start()

    def get(self, have=None):
        """have：網頁手上的版本，沒變（或還沒讀完第一次）就回 None。"""
        with self._lock:
            return None if self._snap["v"] in (have, 0) else dict(self._snap)

    def reload(self):
        self._wake.set()

    def add(self, text, auto=False, fetch=_fetch):
        """加一個網址（使用者複製的）。ok＝加好了，same＝本來就有，bad＝不是日曆的網址，net＝連不上那個網站。
        別家的先抓抓看：隨便一個網頁的網址也是 https 開頭。auto：在看剪貼簿，不像日曆的連抓都不要抓。"""
        new, _ = read_urls(str(text or "")[:5000])
        if auto:
            new = [u for u in new if URL_OK.fullmatch(u) or LOOKS.search(u)]
        if not new:
            return "bad"
        try:
            old = self._read_file() or TEMPLATE
        except OSError:
            return "bad"   # 檔案正被鎖著：不能當成空的，不然會蓋掉原本的網址
        have, _ = read_urls(old)
        new = [u for u in new if u not in have]
        if not new:
            return "same"
        for u in new:
            if not URL_OK.fullmatch(u):
                try:
                    fetch(u, 10)
                except (NotCalendar, urllib.error.HTTPError):
                    return "bad"
                except Exception as e:  # noqa: BLE001
                    log.warning("add: %s", type(e).__name__)
                    return "net"
        # 同一個日曆重設過網址：舊的換掉，不然會一直說讀不到
        ids, keep = {who(u) for u in new}, []
        for line in (self._read_file() or TEMPLATE).splitlines():   # 重讀：剛才在抓的時候，使用者可能移除、加了別的
            urls, _ = read_urls(line)
            if urls and who(urls[0]) in ids:
                self._gone.add(urls[0])
            else:
                keep.append(line)
        self._write_file("\n".join(keep).rstrip("\n") + "\n" + "\n".join(new) + "\n")
        self.reload()
        return "ok"

    def remove(self, cal_id):
        """只拿掉一個日曆（cal_id 是日曆 ID，不是網址）。回傳有沒有拿掉。"""
        old = self._read_file()
        keep = []
        for line in old.splitlines():
            urls, _ = read_urls(line)
            if not (urls and who(urls[0]) == cal_id):
                keep.append(line)
            else:
                self._gone.add(urls[0])
        if len(keep) == len(old.splitlines()):
            return False
        self._write_file("\n".join(keep) + "\n")
        self.reload()
        return True

    def watch(self, read, seconds=240, every=1.0):
        """使用者按了「連上」之後的幾分鐘，複製到日曆的網址就自動加進來。
        read：讀剪貼簿的函式。只認得日曆的網址，其他內容看過就丟，不存也不記。"""
        with self._lock:
            self._watch_id += 1
            me, self._watch = self._watch_id, "wait"

        def run():
            end, first, tried = time.time() + seconds, None, None
            while time.time() < end and self._watch_id == me:
                got = "bad"
                try:
                    text = read()
                    first = hash(text) if first is None else first
                    old = hash(text) == first and self._gone.intersection(read_urls(str(text or "")[:5000])[0])
                    got = "bad" if old or hash(text) == tried else self.add(text, auto=True)   # 剛移除的還留在剪貼簿，不要又加回來
                    if got == "same" and hash(text) == first:
                        got = "bad"   # 剪貼簿裡本來就放著上一個日曆的網址，繼續等新的
                    if got == "bad":
                        tried = hash(text)   # 同一個網址不要每秒去抓一次
                except Exception as e:  # noqa: BLE001
                    log.warning("watch: %s", type(e).__name__)
                if got != "bad":
                    break
                time.sleep(every)
            else:
                got = "off"
            with self._lock:
                if self._watch_id == me:
                    self._watch = got
        threading.Thread(target=run, name="gcal-watch", daemon=True).start()

    def watching(self, stop=False):
        """wait＝還在等、ok＝加好了、same＝本來就有、off＝沒有在等。"""
        with self._lock:
            if stop:
                self._watch_id += 1
                self._watch = "off"
            return self._watch

    def open_file(self):
        """用記事本打開設定檔自己貼，沒有就先放一份寫好說明的。存檔後幾秒內會讀到。"""
        if not os.path.exists(self.path):
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(TEMPLATE)
        os.startfile(self.path)

    def clear(self):
        """中斷連動：網址和上次抓到的內容都刪掉。"""
        for p in (self.path, self._cache_path, self._agenda_path):
            try:
                os.remove(p)
            except OSError:
                pass
        self.reload()

    def _write_file(self, text):
        with open(self.path + ".tmp", "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(self.path + ".tmp", self.path)

    def _read_file(self):
        try:
            with open(self.path, encoding="utf-8-sig", errors="replace") as f:
                return f.read()
        except FileNotFoundError:
            return ""

    def _poked(self):
        try:
            return os.stat(self._poke_path).st_mtime_ns
        except OSError:
            return 0

    def _run(self):
        text, due, poke = None, 0.0, self._poked()
        while True:
            try:
                now, pk = self._read_file(), self._poked()
                if now != text or pk != poke or time.monotonic() >= due or self._wake.is_set():
                    asked = now != text or pk != poke or self._wake.is_set()
                    self._wake.clear()
                    text, poke = now, pk
                    ok = self.refresh(text, asked=asked)
                    # 剛開機 Wi-Fi 常常還沒連上：前幾次快點再試
                    due = time.monotonic() + (EVERY if ok else 10 if self._fails < 4 and not any(self._bad.values()) else RETRY)
            except Exception as e:  # noqa: BLE001
                # 錯誤訊息裡可能有網址，只記種類
                log.warning("refresh failed: %s", type(e).__name__)
                due = time.monotonic() + RETRY
            self._wake.wait(3)

    def refresh(self, text, fetch=_fetch, asked=True):
        """抓一次、更新給網頁的內容。全部成功回 True。asked：有人在等，別家的也馬上抓。"""
        urls, bad = read_urls(text)
        today, per, info, error, dirty, got = dt.date.today(), [], [], "", False, 0
        keep = {self._key(u) for u in urls}
        for k in [k for k in self._texts if k not in keep]:
            del self._texts[k]
            dirty = True
        for url in urls:
            k, owner, st, google = self._key(url), who(url), "ok", URL_OK.fullmatch(url)
            try:
                rest = not google and not asked and k in self._texts and time.monotonic() - self._when.get(k, -SLOW) < SLOW
                new = self._texts[k] if rest else fetch(url)
                got += 1
                if not rest:
                    self._when[k] = time.monotonic()
                self._bad.pop(k, None)
                # DTSTAMP 每次抓都不一樣，不算有改
                new = re.sub(r"(?m)^DTSTAMP.*\r?\n", "", new)
                if new != self._texts.get(k):
                    self._texts[k] = new
                    dirty = True
            except urllib.error.HTTPError as e:
                log.warning("calendar %s: http %s", k, e.code)
                gone = e.code in (401, 403, 404, 410)   # 只看這一個網址，不能用累積的 error，不然會誤刪別的日曆
                self._bad[k] = self._bad.get(k, 0) + 1 if gone else 0
                gone = gone and (k not in self._texts or self._bad[k] >= 3)   # 原本讀得到的，連續 3 次才算真的不能用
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
                    mine = self._events(k, self._texts[k], today, (owner if google else owner.split("/")[0]).lower())
                except Exception as e:  # noqa: BLE001
                    log.warning("calendar %s: parse %s", k, type(e).__name__)
                    st = "parse" if st == "ok" else st
            per.append(mine)
            info.append({"id": owner, "name": _calname(self._texts.get(k, ""), owner), "state": st, "n": len({e["k"] for e in mine}), "site": "" if google else owner.split("/")[0]})
            if st != "ok" and error != "gone":
                error = st if st == "gone" else error or st
        self._fails = self._fails + 1 if error else 0
        if got == len(urls) > 0:
            self._good = time.time()
        if dirty or (got and time.time() - self._saved > 1800):
            self._save()
        state = error or ("bad" if bad else "ok" if urls else "none")
        events = _merge(per)[:1500]
        with self._lock:
            s = self._snap
            good = time.localtime(self._good)
            at = "" if not (urls and self._good) else time.strftime("%H:%M" if good[:3] == time.localtime()[:3] else "%m/%d %H:%M", good)
            # stale：超過一天沒抓到，而且剛剛連試幾次都不行，網頁會主動說一次
            new = {"state": state, "events": events, "cals": len(urls), "at": at, "list": info, "stale": bool(urls and self._fails >= 4 and self._good and time.time() - self._good > 86400)}
            if any(s.get(k) != v for k, v in new.items()):
                self._snap = {"v": s["v"] + 1, **new}
        self._last = (info, events, today)
        with self._lock:   # mine() 是別條執行緒，兩邊寫同一個暫存檔會混在一起
            self._save_agenda()
        return not error

    def mine(self, data):
        """島上自己打的行程、待辦（{"events":…, "todos":…}），一起寫進 agenda.json；None＝不要寫。"""
        if data != self._mine:
            self._mine = data
            if self._last[2]:
                with self._lock:
                    self._save_agenda()

    def _save_agenda(self):
        info, events, today = self._last
        keep = ("date", "time", "end", "et", "to", "d0", "title", "note", "ah", "sure", "r", "c", "from")
        day, own = today.isoformat(), self._mine or {}
        typed = [{**e, "from": "island", "title": ("✓ " if e.get("done") else "") + str(e.get("title") or "")} for e in own.get("events") or []]
        events = sorted(events + typed, key=lambda e: (e["date"], e.get("time") or "99:99"))
        data = {"at": dt.datetime.now().isoformat(timespec="seconds"), "cals": info,
                "events": [{k: e[k] for k in keep if e.get(k) not in (None, "")} for e in events if e["date"] >= day]}
        if self._mine is not None:
            data["todos"] = [{"title": str(t.get("title") or "")} for t in own.get("todos") or []]
        self._write(self._agenda_path, data)

    @staticmethod
    def _key(url):
        return hashlib.sha1(url.encode()).hexdigest()[:12]

    def _events(self, k, text, today, owner):
        mark = (hash(text), today)
        if self._parsed.get(k, (None,))[0] != mark:
            self._parsed[k] = (mark, parse(text, today, owner, back=_back(today)))
        return self._parsed[k][1]

    def _save(self):
        self._saved = time.time()
        self._write(self._cache_path, {**self._texts, "_at": str(self._good)})

    @staticmethod
    def _write(path, data):
        try:
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(path + ".tmp", path)
        except OSError:
            pass
