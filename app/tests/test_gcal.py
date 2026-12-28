"""gcal.py：網址檢查、重複活動、時區、整天、跨日、抓失敗時的處理。不連網，行程都是假的。"""
import datetime as dt
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import gcal  # noqa: E402

TPE = dt.timezone(dt.timedelta(hours=8))
MON = dt.date(2026, 12, 14)
URL = "https://calendar.google.com/calendar/ical/me%40example.com/private-0123abcd/basic.ics"


def ics(*events):
    body = "".join("BEGIN:VEVENT\r\nUID:%d@x\r\n%s\r\nEND:VEVENT\r\n" % (i, "\r\n".join(e)) for i, e in enumerate(events))
    tz = ("BEGIN:VTIMEZONE\r\nTZID:Asia/Taipei\r\nBEGIN:STANDARD\r\nTZOFFSETFROM:+0800\r\nTZOFFSETTO:+0800\r\n"
          "TZNAME:CST\r\nDTSTART:19700101T000000\r\nEND:STANDARD\r\nEND:VTIMEZONE\r\n")
    return "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:test\r\n" + tz + body + "END:VCALENDAR\r\n"


def run(*events, today=MON, owner="me@example.com", tz=TPE, days=14):
    return [(e["date"][5:], e["time"], e["end"], e["title"]) for e in gcal.parse(ics(*events), today, owner, tz, days=days)]


MOODLE = "https://moodle.example.edu/calendar/export_execute.php?userid=12&authtoken=0a1b2c3d&preset_what=all&preset_time=recentupcoming"


class Urls(unittest.TestCase):
    def test_google_must_be_ical(self):
        text = f"# 說明\n\n {URL} \n{URL}\n{URL.replace('https', 'webcal')}\nhttps://calendar.google.com/calendar/embed?src=x\n"
        self.assertEqual(gcal.read_urls(text), ([URL], 1))

    def test_other_sites(self):
        good = [MOODLE, "https://canvas.example.edu/feeds/calendars/user_AbC123.ics", "https://outlook.live.com/owa/calendar/0-1/2-3/cid-4/calendar.ics"]
        bad = ["http://moodle.example.edu/calendar/export_execute.php?x=1", "https://localhost/a.ics", "https://127.0.0.1/a.ics", "https://me:pw@example.com/a.ics",
               "file:///C:/a.ics", "https://example.com/", "https://calendar.google.com.evil/x y.ics"]
        self.assertEqual(gcal.read_urls("\n".join(good + ["webcal://p1-caldav.example.com/published/2/MTIz"] + bad)),
                         (good + ["https://p1-caldav.example.com/published/2/MTIz"], len(bad)))

    def test_names_do_not_show_the_url(self):
        two = MOODLE.replace("0a1b", "ffff")
        self.assertEqual(gcal.who(URL), "me@example.com")
        self.assertRegex(gcal.who(MOODLE), r"^moodle\.example\.edu/[0-9a-f]{4}$")
        self.assertNotEqual(gcal.who(MOODLE), gcal.who(two))
        self.assertEqual(gcal._calname("BEGIN:VCALENDAR\r\nPRODID:-//Moodle Pty Ltd//NONSGML Moodle Version 2024//EN\r\n", gcal.who(MOODLE)), "Moodle moodle.example.edu")
        self.assertEqual(gcal._calname("BEGIN:VCALENDAR\r\nX-WR-CALNAME;VALUE=TEXT:王\\, 小明 Calendar (Canvas)\r\n", "x"), "王, 小明 Calendar (Canvas)")

    def test_template_has_no_url(self):
        self.assertEqual(gcal.read_urls(gcal.TEMPLATE), ([], 0))


class School(unittest.TestCase):
    """Moodle、Canvas 的作業期限：名稱改成看得懂的，課名放備註。"""

    def names(self, prod, *events):
        out = gcal.parse(ics(*events).replace("PRODID:test", "PRODID:" + prod), MON, "moodle.example.edu", TPE, days=14)
        return [(e["title"], e["note"], e["time"], e["end"]) for e in out]

    def test_moodle(self):
        def one(name, *more):
            at = "20261215T155900Z"
            return self.names("-//Moodle Pty Ltd//NONSGML Moodle Version 2024100700//EN", [f"DTSTART:{at}", f"DTEND:{at}", "CLASS:PUBLIC", f"SUMMARY:{name}", *more])[0]
        ee = "CATEGORIES:電子學"
        self.assertEqual(one("作業一已經過期", ee), ("作業一 截止", "電子學", "23:59", "23:59"))
        self.assertEqual(one("作業一已經過期無法計分", ee)[0], "作業一 評分截止")
        self.assertEqual(one("小考一 關閉", ee)[0], "小考一 截止")
        self.assertEqual(one("小考一 啟用", ee)[0], "小考一 開放")
        self.assertEqual(one("投票分組已關閉", ee)[0], "投票分組 截止")
        self.assertEqual(one("期末報告繳交已經過期", ee)[0], "期末報告繳交")   # 本來就看得出是期限
        self.assertEqual(one("Lab 3 is due", "CATEGORIES:EE101", "LOCATION:Online")[:2], ("Lab 3 due", "EE101・Online"))
        self.assertEqual(one("Quiz 1 closes", "CATEGORIES:EE101")[0], "Quiz 1 due")
        self.assertEqual(one("Quiz 1 opens", "CATEGORIES:EE101")[0], "Quiz 1 opens")
        self.assertEqual(one("這 SCORM 活動在'安全講習'關閉")[0], "安全講習 截止")

    def test_moodle_event_with_length_keeps_its_name(self):
        got = self.names("-//Moodle Pty Ltd//NONSGML Moodle Version 2024//EN", ["DTSTART:20261215T010000Z", "DTEND:20261215T020000Z", "SUMMARY:教室關閉", "CATEGORIES:電子學"])
        self.assertEqual(got, [("教室關閉", "電子學", "09:00", "10:00")])

    def test_canvas(self):
        text = ics(["DTSTART:20261215T155900Z", "DTEND:20261215T155900Z", "SUMMARY:Homework 2 [EE101]"], ["DTSTART;VALUE=DATE:20261216", "SUMMARY:期末報告 [電子學 (1151)]"],
                   ["DTSTART:20261217T010000Z", "DTEND:20261217T020000Z", "SUMMARY:Office hour [EE101]", "LOCATION:Room 3"])
        text = text.replace("UID:0@x", "UID:event-assignment-11").replace("UID:1@x", "UID:event-assignment-override-12").replace("UID:2@x", "UID:event-calendar-event-13")
        self.assertEqual([(e["title"], e["note"], e["time"], e["end"]) for e in gcal.parse(text, MON, "canvas.example.edu", TPE, days=14)],
                         [("Homework 2 due", "EE101", "23:59", "23:59"), ("期末報告 截止", "電子學 (1151)", "", ""), ("Office hour", "EE101・Room 3", "09:00", "10:00")])

    def test_brackets_elsewhere_are_left_alone(self):
        self.assertEqual(run(["DTSTART:20261215T010000Z", "DTEND:20261215T020000Z", "SUMMARY:讀書會 [線上]"])[0][3], "讀書會 [線上]")


class Parse(unittest.TestCase):
    def test_every_minute_does_not_explode(self):
        t0 = gcal.time.monotonic()
        got = run(["DTSTART:20261214T010000Z", "DTEND:20261214T010100Z", "RRULE:FREQ=SECONDLY", "SUMMARY:A"], ["DTSTART:20261215T010000Z", "DTEND:20261215T020000Z", "SUMMARY:B"])
        self.assertEqual([g[3] for g in got], ["A", "B"])
        self.assertLess(gcal.time.monotonic() - t0, 2)

    def test_rules_that_never_end(self):   # 間隔 0、每天的每一分鐘、活動裡面包活動：真的展開會吃光記憶體，所以只看規則有沒有拿掉
        n, t = lambda k: ",".join(map(str, range(k))), "DTSTART:20261214T010000Z"
        cal = gcal.icalendar.Calendar.from_ical(ics([t, "RRULE:FREQ=WEEKLY;INTERVAL=0"], [t, f"RRULE:FREQ=DAILY;BYHOUR={n(24)};BYMINUTE={n(60)}"], [t, "RRULE:FREQ=DAILY;BYHOUR=9,14"],
                                                [t, "RRULE:FREQ=WEEKLY;INTERVAL=2"], [t, "BEGIN:VEVENT", "BEGIN:VEVENT", "END:VEVENT", "END:VEVENT"]))
        gcal._tame(cal)
        self.assertEqual([bool(ev.get("RRULE")) for ev in cal.walk("VEVENT")], [False, False, True, True, False])

    def test_windows_time_zone_name(self):   # Outlook 匯出的時區是 Windows 的名字
        self.assertEqual(run(["DTSTART;TZID=Taipei Standard Time:20261215T090000", "DTEND;TZID=Taipei Standard Time:20261215T100000", "SUMMARY:A"]), [("12-15", "09:00", "10:00", "A")])

    def test_utc_to_local_crosses_midnight(self):
        self.assertEqual(run(["DTSTART:20261214T170000Z", "DTEND:20261214T180000Z", "SUMMARY:A"]), [("12-15", "01:00", "02:00", "A")])

    def test_first_day_early_morning_from_previous_utc_day(self):
        self.assertEqual(run(["DTSTART:20261213T170000Z", "DTEND:20261213T180000Z", "SUMMARY:A"]), [("12-14", "01:00", "02:00", "A")])

    def test_weekly_with_exception_and_moved_one(self):
        base = ["DTSTART;TZID=Asia/Taipei:20260907T091000", "DTEND;TZID=Asia/Taipei:20260907T120000", "RRULE:FREQ=WEEKLY;BYDAY=MO",
                "EXDATE;TZID=Asia/Taipei:20261221T091000", "SUMMARY:課"]
        self.assertEqual(run(base), [("12-14", "09:10", "12:00", "課")])
        text = ics(base).replace("END:VCALENDAR", "BEGIN:VEVENT\r\nUID:0@x\r\nRECURRENCE-ID;TZID=Asia/Taipei:20261214T091000\r\n"
                                 "DTSTART;TZID=Asia/Taipei:20261215T100000\r\nDTEND;TZID=Asia/Taipei:20261215T110000\r\nSUMMARY:補課\r\nEND:VEVENT\r\nEND:VCALENDAR")
        self.assertEqual([(e["date"], e["title"]) for e in gcal.parse(text, MON, tz=TPE, days=14)], [("2026-12-15", "補課")])

    def test_one_renamed_class_is_single(self):
        def one(name):
            base = ["DTSTART;TZID=Asia/Taipei:20260907T091000", "DTEND;TZID=Asia/Taipei:20260907T120000", "RRULE:FREQ=WEEKLY;BYDAY=MO", "SUMMARY:電子學"]
            text = ics(base).replace("END:VCALENDAR", "BEGIN:VEVENT\r\nUID:0@x\r\nRECURRENCE-ID;TZID=Asia/Taipei:20261221T091000\r\n"
                                     f"DTSTART;TZID=Asia/Taipei:20261221T091000\r\nDTEND;TZID=Asia/Taipei:20261221T120000\r\nSUMMARY:{name}\r\nEND:VEVENT\r\nEND:VCALENDAR")
            a, b = gcal.parse(text, MON, tz=TPE, days=14)
            return a["r"], b["r"], a["k"] == b["k"]
        self.assertEqual(one("電子學 期末考"), (True, False, False))
        self.assertEqual(one("電子學（停課）"), (True, True, True))
        self.assertEqual(one("電子學"), (True, True, True))

    def test_week_back_and_six_weeks_ahead(self):
        base = ["DTSTART;TZID=Asia/Taipei:20260907T091000", "DTEND;TZID=Asia/Taipei:20260907T120000", "RRULE:FREQ=WEEKLY;BYDAY=MO", "SUMMARY:課"]
        r = gcal.parse(ics(base), MON, tz=TPE, back=7)
        self.assertEqual([e["date"] for e in r], ["2026-12-07", "2026-12-14", "2026-12-21", "2026-12-28", "2027-01-04", "2027-01-11", "2027-01-18"])
        self.assertTrue(all(e["r"] for e in r))
        self.assertFalse(gcal.parse(ics(["DTSTART:20261215T010000Z", "SUMMARY:A"]), MON, tz=TPE)[0]["r"])

    def test_all_day_range_started_earlier(self):
        self.assertEqual(run(["DTSTART;VALUE=DATE:20261212", "DTEND;VALUE=DATE:20261216", "SUMMARY:展"]),
                         [("12-14", "", "", "展"), ("12-15", "", "", "展")])

    def test_overnight_and_until_midnight(self):
        self.assertEqual(run(["DTSTART;TZID=Asia/Taipei:20261214T220000", "DTEND;TZID=Asia/Taipei:20261215T020000", "SUMMARY:夜"]),
                         [("12-14", "22:00", "24:00", "夜"), ("12-15", "00:00", "02:00", "夜")])
        e = gcal.parse(ics(["DTSTART;TZID=Asia/Taipei:20261214T220000", "DTEND;TZID=Asia/Taipei:20261215T020000", "SUMMARY:夜"]), MON, tz=TPE)[0]
        self.assertEqual((e["et"], e["to"]), ("02:00", "2026-12-15"))
        # 好幾天、白天才結束的：中間和最後一天都算整天
        self.assertEqual(run(["DTSTART;TZID=Asia/Taipei:20261214T090000", "DTEND;TZID=Asia/Taipei:20261216T170000", "SUMMARY:會"]),
                         [("12-14", "09:00", "24:00", "會"), ("12-15", "", "", "會"), ("12-16", "", "", "會")])
        self.assertEqual(run(["DTSTART;TZID=Asia/Taipei:20261214T220000", "DTEND;TZID=Asia/Taipei:20261215T000000", "SUMMARY:夜"]),
                         [("12-14", "22:00", "24:00", "夜")])

    def test_skips_cancelled_declined_past_and_far(self):
        t = ["DTSTART:20261215T010000Z", "DTEND:20261215T020000Z"]
        self.assertEqual(run([*t, "STATUS:CANCELLED", "SUMMARY:A"], [*t, "ATTENDEE;PARTSTAT=DECLINED:mailto:me@example.com", "SUMMARY:B"],
                             [*t, "ATTENDEE;PARTSTAT=DECLINED:mailto:you@example.com", "SUMMARY:C"],
                             ["DTSTART:20261212T010000Z", "DTEND:20261212T020000Z", "SUMMARY:D"],
                             ["DTSTART:20270901T010000Z", "DTEND:20270901T020000Z", "SUMMARY:E"]), [("12-15", "09:00", "10:00", "C")])

    def test_remind_days_from_description(self):
        t = ["DTSTART:20261215T010000Z", "DTEND:20261215T020000Z", "SUMMARY:A"]
        ah = lambda d: gcal.parse(ics([*t, "DESCRIPTION:" + d]), MON, "", TPE)[0].get("ah")
        self.assertEqual([ah("來源：簡章第 3 頁\\n提前提醒：10 天"), ah("提前提醒:99天"), ah("3 天前說過")], [10, 60, None])
        self.assertNotIn("簡章", str(gcal.parse(ics([*t, "DESCRIPTION:簡章"]), MON, "", TPE)))

    def test_long_description_does_not_stop_everything(self):
        t0 = gcal.time.monotonic()
        for d in ("提前提醒" + " " * 20000 + "x", "https://www.google.com/url?" * 4000, "https://a.safelinks.protection.outlook.com/" * 2500):
            gcal.parse(ics(["DTSTART:20261215T010000Z", "DESCRIPTION:" + d]), MON, "", TPE)
        self.assertLess(gcal.time.monotonic() - t0, 1)

    def test_no_end_no_title(self):
        self.assertEqual(run(["DTSTART:20261215T010000Z"]), [("12-15", "09:00", "09:00", "")])


    def test_one_broken_rule_skips_only_itself(self):
        r = run(["DTSTART:20261215T010000Z", "RRULE:FREQ=WEEKLY;BYDAY=QQ", "SUMMARY:壞"], ["DTSTART:20261215T010000Z", "DTEND:20261215T020000Z", "SUMMARY:好"],
                ["DTSTART;TZID=Asia/Taipei:20261207T090000", "DTEND;TZID=Asia/Taipei:20261207T100000", "RRULE:FREQ=WEEKLY", "SUMMARY:課"])
        self.assertEqual([x for x in r if x[3] != "壞"], [("12-14", "09:00", "10:00", "課"), ("12-15", "09:00", "10:00", "好"), ("12-21", "09:00", "10:00", "課")])

    def test_yearly_without_month_stays_in_its_month(self):
        bday = ["DTSTART;VALUE=DATE:20220805", "DTEND;VALUE=DATE:20220807", "RRULE:FREQ=YEARLY;WKST=SU;INTERVAL=1;BYMONTHDAY=5", "SUMMARY:生日"]
        self.assertEqual(run(bday, today=dt.date(2026, 12, 30)), [])
        self.assertEqual(run(bday, today=dt.date(2027, 8, 1)), [("08-05", "", "", "生日"), ("08-06", "", "", "生日")])

    def test_deadline_end_is_sure_only_when_written(self):
        at = lambda a, b, desc="": ["DTSTART;TZID=Asia/Taipei:20261215T%s00" % a, "DTEND;TZID=Asia/Taipei:20261215T%s00" % b, "SUMMARY:報名截止"] + (["DESCRIPTION:" + desc] if desc else [])
        sure = lambda *a: gcal.parse(ics(at(*a)), MON, tz=TPE)[0].get("sure", 0)
        self.assertEqual([sure("1700", "1800"), sure("1600", "1700", "提前提醒：7 天"), sure("2300", "2359"), sure("1600", "1700", "期限 17:00"), sure("0800", "0900", "期限 19:00"), sure("0900", "1700"), sure("1700", "1800", "承辦時間 13:00-18:00")], [0, 0, 1, 1, 0, 1, 0])

    def test_deadline_crossing_midnight(self):
        def days(a, b):
            e = gcal.parse(ics(["DTSTART;TZID=Asia/Taipei:202612" + a, "DTEND;TZID=Asia/Taipei:202612" + b, "SUMMARY:報名截止"]), MON, tz=TPE)
            return [(x["date"][8:], x["time"], x["end"], x.get("to", "")[8:], x.get("et", "")) for x in e]
        self.assertEqual(days("15T235900", "16T005900"), [("15", "23:59", "24:00", "16", "00:59"), ("16", "00:00", "00:59", "", "")])
        self.assertEqual(days("15T090000", "18T000000")[-1], ("17", "", "", "17", "24:00"))

    def test_last_day_of_a_period_has_its_end(self):
        e = gcal.parse(ics(["DTSTART;TZID=Asia/Taipei:20261215T090000", "DTEND;TZID=Asia/Taipei:20261217T170000", "SUMMARY:繳費期間"]), MON, tz=TPE)
        self.assertEqual([(x["date"][8:], x["time"], x.get("to", "")[8:], x.get("et", "")) for x in e], [("15", "09:00", "17", "17:00"), ("16", "", "17", ""), ("17", "", "17", "17:00")])

    def test_meeting_link(self):
        G, Z = "https://meet.google.com/abc-defg-hij", "https://us02web.zoom.us/j/81234567890?pwd=AbC.1"
        T = "https://teams.microsoft.com/l/meetup-join/19%3ameeting_X%40thread.v2/0?context=%7b%22Tid%22%3a%221%22%7d"
        CASES = [
            ("Google 自己的欄位", dict(X_GOOGLE_CONFERENCE=G), G),
            ("說明裡的 Meet", dict(DESCRIPTION="加入 Google Meet：" + G + "\\n或撥打：(US) +1 222-333-4444 PIN: 123#"), G),
            ("地點是 Meet", dict(LOCATION=G), G),
            ("Meet 後面接句號", dict(DESCRIPTION="連結 " + G + "。請準時"), G),
            ("Zoom 帶密碼", dict(DESCRIPTION="Join Zoom Meeting\\n" + Z + "\\n\\nMeeting ID: 812 3456 7890\\nFind your local number: https://us02web.zoom.us/u/kabc"), Z),
            ("Zoom 電話頁在前面", dict(DESCRIPTION="https://us02web.zoom.us/u/kabc\\n" + Z), Z),
            ("Zoom 錄影", dict(DESCRIPTION="上次錄影 https://us02web.zoom.us/rec/share/abc"), ""),
            ("Zoom 下載頁", dict(DESCRIPTION="請先安裝 https://zoom.us/download"), ""),
            ("Zoom 測試頁", dict(DESCRIPTION="https://zoom.us/test"), ""),
            ("Teams", dict(DESCRIPTION="Join: <" + T + ">\\nMeeting options"), T),
            ("Teams HTML", dict(DESCRIPTION='<a href="' + T.replace("?", "?a=1&amp;") + '">加入</a>'), T.replace("?", "?a=1&")),
            ("Outlook 包過", dict(DESCRIPTION="https://apc01.safelinks.protection.outlook.com/?url=" + "https%3A%2F%2Fus02web.zoom.us%2Fj%2F812%3Fpwd%3Dx" + "&data=05"), "https://us02web.zoom.us/j/812?pwd=x"),
            ("Google 包過", dict(DESCRIPTION='<a href="https://www.google.com/url?q=https://meet.google.com/abc-defg-hij&amp;sa=D">x</a>'), G),
            ("Meet 說明頁", dict(DESCRIPTION="https://support.google.com/meet/answer/1 https://meet.google.com/"), ""),
            ("報名網址", dict(DESCRIPTION="期限 17:00 https://example.edu/apply"), ""),
            ("假的網域", dict(DESCRIPTION="https://zoom.us.example.com/j/1 https://evilzoom.us/j/1 http://meet.google.com/abc-defg-hij"), ""),
            ("Meet 欄位先、說明有 Zoom", dict(X_GOOGLE_CONFERENCE=G, DESCRIPTION=Z), G),
            ("教室", dict(LOCATION="電機館 203"), ""),
            ("Webex", dict(LOCATION="https://thu.webex.com/meet/prof"), "https://thu.webex.com/meet/prof"),
            ("Webex 說明頁", dict(DESCRIPTION="https://www.webex.com/meetings"), ""),
            ("密碼直接接在後面", dict(DESCRIPTION="線上會議：" + Z + "（密碼 1234）"), Z),
            ("半形括號接在後面", dict(DESCRIPTION=Z + "(密碼 1234)"), Z),
            ("全形逗號接在後面", dict(DESCRIPTION="https://us02web.zoom.us/j/812，密碼：1234"), "https://us02web.zoom.us/j/812"),
            ("Teams 新網址", dict(DESCRIPTION="https://teams.cloud.microsoft/meet/123?p=a"), "https://teams.cloud.microsoft/meet/123?p=a"),
            ("Zoom 網頁版", dict(DESCRIPTION="https://app.zoom.us/wc/join/812 "), "https://app.zoom.us/wc/join/812"),
            ("Zoom 網頁版首頁", dict(DESCRIPTION="https://app.zoom.us/wc/home"), ""),
        ]
        for name, props, want in CASES:
            with self.subTest(name):
                lines = "\r\n".join(f"{k.replace('_', '-')}:{v}" for k, v in props.items())
                cal = gcal.icalendar.Calendar.from_ical("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:1\r\nDTSTART:20261222T190000\r\n" + lines + "\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
                self.assertEqual(gcal.meet_url(next(iter(cal.walk("VEVENT")))), want)

    def test_few_repeats_are_not_a_weekly_class(self):
        with_rule = lambda rule: {e["r"] for e in gcal.parse(ics(["DTSTART;TZID=Asia/Taipei:20261215T090000", "DTEND;TZID=Asia/Taipei:20261215T100000", "RRULE:" + rule, "SUMMARY:口試"]), dt.date(2026, 12, 14), tz=TPE)}
        self.assertEqual([with_rule(x) for x in ("FREQ=DAILY;COUNT=2", "FREQ=DAILY;UNTIL=20261217T160000Z", "FREQ=WEEKLY;COUNT=18", "FREQ=WEEKLY", "FREQ=WEEKLY;UNTIL=20270131T000000Z")],
                         [{False}, {False}, {True}, {True}, {True}])

    def test_back_reaches_last_monday(self):
        self.assertEqual([(d := dt.date(2026, 12, 14 + i)) - dt.timedelta(days=gcal._back(d)) for i in range(7)], [dt.date(2026, 12, 7)] * 7)


class Refresh(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.cal = gcal.Calendar(self.dir.name)
        day = dt.date.today().strftime("%Y%m%d")
        self.text = ics([f"DTSTART;VALUE=DATE:{day}", "SUMMARY:今天"])

    def fail(self, exc):
        def f(url):
            raise exc
        return f

    def test_states(self):
        c = self.cal
        self.assertTrue(c.refresh(""))
        self.assertEqual(c.get()["state"], "none")
        self.assertTrue(c.refresh(URL, lambda u: self.text))
        snap = c.get()
        self.assertEqual((snap["state"], snap["cals"], len(snap["events"])), ("ok", 1, 1))
        self.assertNotIn("private-", str(snap))
        self.assertIsNone(c.get(snap["v"]))
        # 沒網路：留著上次的；重開程式也還在
        self.assertFalse(c.refresh(URL, self.fail(OSError())))
        self.assertEqual((c.get()["state"], len(c.get()["events"])), ("offline", 1))
        c2 = gcal.Calendar(self.dir.name)
        c2.refresh(URL, self.fail(OSError()))
        self.assertEqual(len(c2.get()["events"]), 1)
        # 網址被重設：舊的行程拿掉
        self.assertFalse(c.refresh(URL, self.fail(urllib.error.HTTPError(URL, 404, "x", {}, None))))
        self.assertEqual((c.get()["state"], c.get()["events"]), ("gone", []))

    def test_removed_url_clears_cache(self):
        self.cal.refresh(URL, lambda u: self.text)
        self.cal.refresh("")
        self.assertEqual(self.cal.get()["events"], [])
        with open(os.path.join(self.dir.name, "gcal_cache.json"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "{}")

    def test_wifi_login_page_keeps_events_and_says_which(self):
        two = URL + "\n" + URL.replace("me%40", "you%40")
        self.cal.refresh(two, lambda u: self.text)
        self.assertEqual(len(self.cal.get()["events"]), 1)   # 兩個日曆有同一件事只列一次
        self.assertFalse(self.cal.refresh(two, lambda u: self.text if "me%40" in u else self.fail(gcal.NotCalendar())(u)))
        s = self.cal.get()
        self.assertEqual((s["state"], len(s["events"]), [(c["name"], c["state"]) for c in s["list"]]), ("wifi", 1, [("me@example.com", "ok"), ("you@example.com", "wifi")]))

    def test_agenda_for_claude_has_no_url(self):
        self.cal.refresh(URL, lambda u: self.text)
        with open(os.path.join(self.dir.name, "agenda.json"), encoding="utf-8") as f:
            s = f.read()
        a = gcal.json.loads(s)
        self.assertEqual((a["cals"][0]["id"], a["cals"][0]["state"], a["events"][0]["title"], a["events"][0]["c"]), ("me@example.com", "ok", "今天", 0))
        self.assertNotIn("private-", s)
        self.assertNotIn("basic.ics", s)
        self.cal.clear()
        self.assertFalse(os.path.exists(os.path.join(self.dir.name, "agenda.json")))

    def test_bad_line(self):
        self.cal.refresh("https://calendar.google.com/calendar/u/0/r")
        self.assertEqual(self.cal.get()["state"], "bad")


class Far(unittest.TestCase):
    def test_one_off_far_listed_weekly_not(self):
        text = ics(["DTSTART;TZID=Asia/Taipei:20270115T090000", "DTEND;TZID=Asia/Taipei:20270115T120000", "SUMMARY:單次"],
                   ["DTSTART;TZID=Asia/Taipei:20261214T090000", "DTEND;TZID=Asia/Taipei:20261214T100000", "RRULE:FREQ=WEEKLY", "SUMMARY:每週"],
                   ["DTSTART;VALUE=DATE:20270303", "DTEND;VALUE=DATE:20270310", "SUMMARY:一週"],
                   ["DTSTART;VALUE=DATE:20271201", "DTEND;VALUE=DATE:20271202", "SUMMARY:太遠"])
        r = [(e["date"], e["time"], e.get("to"), e["title"]) for e in gcal.parse(text, MON, tz=TPE, days=14)]
        self.assertEqual(r, [("2026-12-14", "09:00", None, "每週"), ("2026-12-21", "09:00", None, "每週"),
                             ("2027-01-15", "09:00", None, "單次")] + [(f"2027-03-{d:02}", "", "2027-03-09", "一週") for d in range(3, 10)])
        # 遠的也要有結束時間和說明裡寫的提前天數
        e = gcal.parse(ics(["DTSTART;TZID=Asia/Taipei:20270115T090000", "DTEND;TZID=Asia/Taipei:20270115T120000", "SUMMARY:口試", "DESCRIPTION:提前提醒：30 天"]), MON, tz=TPE, days=14)[0]
        self.assertEqual((e["end"], e["ah"]), ("12:00", 30))

    def test_long_all_day_keeps_real_last_day(self):
        r = gcal.parse(ics(["DTSTART;VALUE=DATE:20261212", "DTEND;VALUE=DATE:20270601", "SUMMARY:寒假"]), MON, tz=TPE)
        self.assertEqual({e["to"] for e in r}, {"2027-05-31"})
        self.assertEqual(len(r), gcal.FAR)

    def test_key_survives_rescheduling(self):
        k = lambda d: gcal.parse(ics([f"DTSTART;VALUE=DATE:{d}", "SUMMARY:A"]), MON, tz=TPE)[0]["k"]
        self.assertEqual(k("20261220"), k("20270110"))


class TwoCalendars(unittest.TestCase):
    def test_one_gone_keeps_the_other_when_it_is_only_offline(self):
        """第一個網址失效（404）、第二個只是暫時連不到（500）：第二個上次抓到的行程要留著。"""
        a, b = URL, URL.replace("0123", "9999")
        ev = lambda t: ics([f"DTSTART;VALUE=DATE:{dt.date.today():%Y%m%d}", f"SUMMARY:{t}"])
        with tempfile.TemporaryDirectory() as d:
            c = gcal.Calendar(d)
            c.refresh(f"{a}\n{b}", lambda u: ev("甲" if u == a else "乙"))
            self.assertEqual(sorted(e["title"] for e in c.get()["events"]), ["乙", "甲"])

            def bad(u):
                raise urllib.error.HTTPError(u, 404 if u == a else 500, "x", {}, None)
            c.refresh(f"{a}\n{b}", bad)   # 偶爾一次 404：行程先留著
            self.assertEqual((len(c.get()["events"]), c.get()["state"]), (2, "offline"))
            c.refresh(f"{a}\n{b}", bad), c.refresh(f"{a}\n{b}", bad)
            self.assertEqual([e["title"] for e in c.get()["events"]], ["乙"])
            self.assertEqual(c.get()["state"], "gone")

    def test_old_data_says_how_old(self):
        with tempfile.TemporaryDirectory() as d:
            c = gcal.Calendar(d)
            c.refresh(URL, lambda u: ics([f"DTSTART;VALUE=DATE:{dt.date.today():%Y%m%d}", "SUMMARY:甲"]))
            self.assertEqual((len(c.get()["at"]), c.get()["stale"]), (5, False))
            c._good -= 3 * 86400
            c._save()
            c = gcal.Calendar(d)   # 重開程式也記得

            def off(u):
                raise OSError
            c.refresh(URL, off)
            self.assertEqual((len(c.get()["at"]), c.get()["stale"], len(c.get()["events"])), (11, False, 1))   # 剛開機可能只是 Wi-Fi 還沒連上
            c.refresh(URL, off), c.refresh(URL, off), c.refresh(URL, off)
            self.assertTrue(c.get()["stale"])


class OtherSites(unittest.TestCase):
    ICS = ics(["DTSTART:20261215T010000Z", "SUMMARY:A"])

    def test_add_only_when_it_is_a_calendar(self):
        def page(u, s=0):
            raise gcal.NotCalendar

        def gone(u, s=0):
            raise urllib.error.HTTPError("", 403, "", {}, None)

        def off(u, s=0):
            raise OSError
        with tempfile.TemporaryDirectory() as d:
            c = gcal.Calendar(d)
            self.assertEqual([c.add(MOODLE, fetch=f) for f in (page, gone, off)], ["bad", "bad", "net"])
            self.assertFalse(os.path.exists(c.path))
            self.assertEqual(c.add(MOODLE, fetch=lambda u, s=0: self.ICS), "ok")
            self.assertEqual(c.add(MOODLE, fetch=off), "same")
            two = MOODLE.replace("0a1b", "ffff")
            self.assertEqual(c.add(two, fetch=lambda u, s=0: self.ICS), "ok")   # 同一個網站的另一個日曆：兩個都留
            self.assertEqual(gcal.read_urls(c._read_file()), ([MOODLE, two], 0))
            self.assertTrue(c.remove(gcal.who(MOODLE)))
            self.assertEqual(gcal.read_urls(c._read_file()), ([two], 0))

    def test_watching_clipboard_never_visits_ordinary_pages(self):
        asked = []

        def fetch(u, s=0):
            asked.append(u)
            return self.ICS
        with tempfile.TemporaryDirectory() as d:
            c = gcal.Calendar(d)
            self.assertEqual(c.add("https://bank.example.com/account?id=3", auto=True, fetch=fetch), "bad")
            self.assertEqual(asked, [])
            self.assertEqual(c.add(MOODLE, auto=True, fetch=fetch), "ok")
            self.assertEqual(asked, [MOODLE])

    def test_school_site_is_asked_less_often(self):
        n = []

        def fetch(u):
            n.append(u)
            return self.ICS
        with tempfile.TemporaryDirectory() as d:
            c = gcal.Calendar(d)
            both = f"{URL}\n{MOODLE}"
            c.refresh(both, fetch, asked=False), c.refresh(both, fetch, asked=False)
            self.assertEqual((n.count(URL), n.count(MOODLE)), (2, 1))
            c.refresh(both, fetch)   # 按「現在重新讀取」就馬上抓
            self.assertEqual(n.count(MOODLE), 2)
            c._when = {k: v - gcal.SLOW for k, v in c._when.items()}
            c.refresh(both, fetch, asked=False)
            self.assertEqual(n.count(MOODLE), 3)
            self.assertEqual([x["state"] for x in c.get()["list"]], ["ok", "ok"])

    def test_site_that_never_finishes(self):   # 每次都給一點點，連線的時限就一直重算
        s = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(s.close)

        def drip():
            c, _ = s.accept()
            with c:
                c.recv(9999)
                try:
                    for part in [b"HTTP/1.0 200 OK\r\n\r\nBEGIN:VCALENDAR\r\n"] + [b"X"] * 60:
                        c.sendall(part)
                        time.sleep(.05)
                except OSError:
                    pass
        threading.Thread(target=drip, daemon=True).start()
        t0 = time.monotonic()
        with self.assertRaises(OSError):
            gcal._fetch(f"http://127.0.0.1:{s.getsockname()[1]}/", .3)
        self.assertLess(time.monotonic() - t0, 2)

    def test_no_plain_http_after_redirect(self):
        h = gcal._Https()
        req = gcal.urllib.request.Request(MOODLE)
        with self.assertRaises(gcal.NotCalendar):
            h.redirect_request(req, None, 302, "", {}, "http://moodle.example.edu/x.ics")
        self.assertEqual(h.redirect_request(req, None, 302, "", {}, "https://m2.example.edu/x.ics").full_url, "https://m2.example.edu/x.ics")


class Agenda(unittest.TestCase):
    def test_own_events_only_when_given(self):
        def read():
            with open(c._agenda_path, encoding="utf-8") as f:
                return gcal.json.load(f)
        day = dt.date.today().isoformat()
        with tempfile.TemporaryDirectory() as d:
            c = gcal.Calendar(d)
            mine = {"events": [{"date": day, "time": "09:00", "end": "", "title": "看牙醫", "note": "", "done": False}, {"date": day, "time": "", "title": "買書", "done": True},
                               {"date": "2020-01-01", "time": "", "title": "過去的"}], "todos": [{"title": "買牛奶"}]}
            c.mine(mine)   # 還沒讀完第一次：先記著
            c.refresh("", None)
            got = read()
            self.assertEqual([(e["title"], e["from"]) for e in got["events"]], [("看牙醫", "island"), ("✓ 買書", "island")])
            self.assertEqual(got["todos"], [{"title": "買牛奶"}])
            c.mine(None)   # 關掉開關：馬上拿掉
            self.assertEqual((read()["events"], "todos" in read()), ([], False))

    def test_one_writer(self):
        """日曆剛好在更新、網頁也送行程來：一個一個寫，最後那份是兩邊都有的。"""
        busy, most, last = [], [], []

        def write(path, data):
            busy.append(1)
            most.append(len(busy))
            time.sleep(.05)
            busy.pop()
            last[:] = [data]
        with tempfile.TemporaryDirectory() as d:
            c = gcal.Calendar(d)
            c.refresh("", None)
            with mock.patch.object(gcal.Calendar, "_write", staticmethod(write)):
                t = threading.Thread(target=c.refresh, args=("", None))
                t.start()
                c.mine({"events": [], "todos": [{"title": "買牛奶"}]})
                t.join()
        self.assertEqual((set(most), last[0]["todos"]), ({1}, [{"title": "買牛奶"}]))


class AddAndClear(unittest.TestCase):
    def test_remove_one(self):
        with tempfile.TemporaryDirectory() as d:
            c, two = gcal.Calendar(d), URL.replace("me%40", "you%40")
            c.add(URL), c.add(two)
            self.assertFalse(c.remove("nobody@example.com"))
            self.assertTrue(c.remove("me@example.com"))
            self.assertEqual(gcal.read_urls(c._read_file()), ([two], 0))

    def test_changed_while_checking(self):
        """學校的要先抓抓看（最多 10 秒），這時候移除、加了別的：不能把舊的寫回去。"""
        two = URL.replace("me%40", "you%40")
        with tempfile.TemporaryDirectory() as d:
            c = gcal.Calendar(d)
            c.add(URL)
            self.assertEqual(c.add(MOODLE, fetch=lambda *a: (c.remove("me@example.com"), c.add(two))), "ok")
            self.assertEqual(gcal.read_urls(c._read_file())[0], [two, MOODLE])

    def test_locked_file_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            c = gcal.Calendar(d)
            c.add(URL)

            def locked():
                raise PermissionError
            real, c._read_file = c._read_file, locked
            self.assertEqual(c.add(URL.replace("me%40", "you%40")), "bad")
            c._read_file = real
            self.assertEqual(gcal.read_urls(c._read_file()), ([URL], 0))

    def test_watch_clipboard_adds_when_copied(self):
        with tempfile.TemporaryDirectory() as d:
            c, clip = gcal.Calendar(d), iter(["", "密碼 hunter2", f" {URL}\n"])
            c.watch(lambda: next(clip), seconds=5, every=.01)
            for _ in range(300):
                if c.watching() != "wait":
                    break
                gcal.time.sleep(.01)
            self.assertEqual(c.watching(), "ok")
            self.assertNotIn("hunter2", c._read_file())
            self.assertEqual(len(gcal.read_urls(c._read_file())[0]), 1)
            c.watch(lambda: "", seconds=5, every=.01)
            self.assertEqual((c.watching(), c.watching(stop=True)), ("wait", "off"))
            c.remove("me@example.com")   # 剛移除、網址還在剪貼簿：不能自己加回來
            c.watch(lambda: URL, seconds=.1, every=.01)
            gcal.time.sleep(.3)
            self.assertEqual((c.watching(), gcal.read_urls(c._read_file())[0]), ("off", []))

    def test_add_same_bad_clear(self):
        with tempfile.TemporaryDirectory() as d:
            c = gcal.Calendar(d)
            self.assertEqual(c.add("隨便的文字 https://example.com"), "bad")
            self.assertFalse(os.path.exists(c.path))
            self.assertEqual(c.add(f"  {URL}\n"), "ok")
            self.assertEqual(c.add(URL), "same")
            self.assertEqual(c.add(URL.replace("0123", "9999")), "ok")
            self.assertEqual(gcal.read_urls(c._read_file())[0], [URL.replace("0123", "9999")])   # 重設過網址：換掉舊的
            self.assertEqual(c.add(URL.replace("me", "other", 1)), "ok")
            self.assertEqual(len(gcal.read_urls(c._read_file())[0]), 2)   # 別的日曆不受影響
            c.clear()
            self.assertEqual(gcal.read_urls(c._read_file()), ([], 0))


if __name__ == "__main__":
    unittest.main()
