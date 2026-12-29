"""把 app/tests/test_gcal.py 裡「整理行程」的測試，拿 mac/gcal.js 的結果再跑一次；再用亂數做的日曆跟 gcal.py 對答案。
要 node，和 app/requirements.txt 的 icalendar、recurring-ical-events。用法：python mac/tests/run.py"""
import datetime as dt
import json
import os
import random
import subprocess
import sys
import unittest

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, "../../app"))
os.environ["TZ"] = "Asia/Taipei"
import gcal  # noqa: E402
from tests import test_gcal as T  # noqa: E402

node = subprocess.Popen(["node", os.path.join(here, "bridge.js")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8")
real = gcal.parse


def js(f, *a):
    node.stdin.write(json.dumps([f, a]) + "\n")
    node.stdin.flush()
    r = json.loads(node.stdout.readline())
    if "err" in r:
        raise RuntimeError(r["err"])
    return r["ok"]


def parse(text, today, owner="", tz=None, days=gcal.DAYS, far=gcal.FAR, back=0):
    return js("parse", text, today.isoformat(), owner, days, far, back)["events"]


class Same(unittest.TestCase):
    def test_random(self):
        R, bad = random.Random(7), 0
        zones = ["Asia/Taipei", "America/New_York", "Europe/London", "Tokyo Standard Time", "", "Z", "DATE"]
        for n in range(1500):
            z, day = R.choice(zones), dt.date(2026, 12, 14) - dt.timedelta(days=R.choice([-60, -20, -3, 0, 2, 30, 200, 700]))
            t = f"{R.randrange(24):02}{R.choice(['00', '30', '59'])}00"
            tag = lambda k, d, t: f"{k};VALUE=DATE:{d:%Y%m%d}" if z == "DATE" else f"{k}:{d:%Y%m%d}T{t}{z}" if z in ("", "Z") else f"{k};TZID={z}:{d:%Y%m%d}T{t}"
            ev = [tag("DTSTART", day, t), f"SUMMARY:課{n}", R.choice(["LOCATION:電機館 203", "DESCRIPTION:期限 17:00\\n提前提醒：5 天", "STATUS:CONFIRMED"])]
            ev.append(f"DURATION:P{R.randrange(1, 4)}D" if z == "DATE" else R.choice(["DURATION:PT50M", "DURATION:PT1H", "DURATION:PT9H", "DURATION:P1DT3H", "X-A:1"]))
            days = ",".join(R.sample(["MO", "TU", "WE", "TH", "FR", "SA", "SU"], R.randrange(1, 4)))
            rr = R.choice(["", "FREQ=DAILY", "FREQ=DAILY;INTERVAL=3", f"FREQ=WEEKLY;BYDAY={days}", f"FREQ=WEEKLY;INTERVAL=2;WKST=SU;BYDAY={days}", "FREQ=MONTHLY", "FREQ=MONTHLY;BYMONTHDAY=-1", "FREQ=MONTHLY;BYDAY=2TU",
                           "FREQ=MONTHLY;BYDAY=-1FR", "FREQ=MONTHLY;BYDAY=MO,TU,WE,TH,FR;BYSETPOS=-1", "FREQ=YEARLY", "FREQ=YEARLY;BYMONTH=12;BYDAY=3WE", "FREQ=YEARLY;BYMONTHDAY=20"])
            if rr:
                rr += R.choice(["", "", ";COUNT=5", ";COUNT=40", ";UNTIL=20261225" + ("" if z == "DATE" else "T120000" + ("Z" if z else ""))])
                ev.append("RRULE:" + rr)
                if R.random() < .4:
                    ev.append(tag("EXDATE", day + dt.timedelta(days=R.choice([0, 1, 7, 14, 21])), t))
            text, a = T.ics(ev), dict(today=dt.date(2026, 12, 14), owner="me@example.com", back=7)
            want, got = real(text, tz=None, **a), parse(text, **a)
            if want != got:
                bad += 1
                if bad < 6:
                    print("\n".join(ev), "\n 要", [(e["date"], e["time"], e["end"]) for e in want][:6], len(want), "\n 得", [(e["date"], e["time"], e["end"]) for e in got][:6], len(got), "\n")
        self.assertEqual(bad, 0)


gcal.parse = parse
gcal.read_urls = lambda t: (lambda r: (r[0], r[1]))(js("readUrls", t))
gcal.who, gcal._calname, gcal._merge = lambda u: js("who", u), lambda t, o: js("calname", t, o), lambda ls: js("merge", ls)
T.Parse.test_meeting_link.__globals__["gcal"].meet_url = lambda ev: js("meet", "BEGIN:VCALENDAR\r\n" + ev.to_ical().decode() + "END:VCALENDAR\r\n")
suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(c) for c in (T.Urls, T.School, T.Parse, T.Refresh, T.Far, T.TwoCalendars, Same))
sys.exit(not unittest.TextTestRunner().run(suite).wasSuccessful())
