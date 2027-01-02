"""link.py（收集、給網頁）和 linkhttp.py（本機的 HTTP 接口）。HTTP 的測試真的開在 127.0.0.1 的隨機埠上送請求。"""
import ast
import ctypes
import functools
import http.client
import json
import logging
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP)
import link  # noqa: E402
import linkhttp  # noqa: E402

SONG = {"id": "a", "title": "測試歌", "artist": "測試歌手", "playing": True, "pos": 12.345, "dur": 200.0, "thumb": "data:很長"}


class Clock:
    """假的時鐘：等待的時候時間直接往前跳。"""

    def __init__(self, hub):
        self.now, hub._cv.wait, hub._swept = 1_800_000_000.0, self.wait, 1_800_000_000.0
        self.waits = []

    def wait(self, seconds):
        self.waits.append(seconds)
        self.now += seconds

    def time(self):
        return self.now
    monotonic = time

    def strftime(self, f):
        return time.strftime(f, time.localtime(self.now))


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.dir.cleanup)

    def hub(self, *on):
        """假的主程式；on：打開的項目（不會真的去開）。"""
        self.opened, self.acts, self.mine, self.events, self.track = [], [], [], [], SONG
        self.cfg = {"glass": True, "link": {k: True for k in on}}
        self.saved = 0

        def save():
            self.saved += 1
        app = types.SimpleNamespace(version=15, idle=lambda: 0, open=lambda u: self.opened.append(u) or True, song=lambda: self.track,
                                    events=lambda: self.events, mine=self.mine.append, act=lambda w: self.acts.append(w) or True)
        return link.Hub(self.dir.name, self.cfg, save, app)

    def clock(self, h):
        c = Clock(h)
        p = mock.patch.object(link, "time", c)
        p.start()
        self.addCleanup(p.stop)
        return c

    def file(self):
        with open(os.path.join(self.dir.name, "link.json"), encoding="utf-8") as f:
            return json.load(f)


class Off(Base):
    def test_costs_nothing(self):
        """全部關著：不載入別的模組、不開執行緒、不寫檔。"""
        code = """if 1:
            import os, sys, threading, types, link
            threading.Thread.start = lambda *a: print("開了執行緒")
            app = types.SimpleNamespace(version=15, idle=lambda: 0, song=lambda: None, events=list, mine=print, act=print, open=print)
            h = link.Hub(sys.argv[1], {}, print, app)
            h.start(); h.state(); h.wait(-1, 0); h.close()
            print(sorted({"linkhttp", "http.server", "claudewatch", "pcwatch", "secrets"} & set(sys.modules)), os.listdir(sys.argv[1]))"""
        out = subprocess.run([sys.executable, "-c", code, self.dir.name], cwd=APP, capture_output=True, text=True, timeout=30)
        self.assertEqual(out.stdout.strip(), "[] []", out.stderr)

    def test_wait_is_longer(self):
        for on, sec in (((), 30), (("claude",), 10)):
            h = self.hub(*on)
            c = self.clock(h)
            self.assertEqual(h.wait(0, 0)["on"], list(on))
            self.assertAlmostEqual(sum(c.waits), sec, delta=.1)

    def test_strange_settings(self):
        h = self.hub()
        for v in ([], None, "x", {"api": 0}):
            self.cfg["link"] = v
            self.assertEqual(h.on(), [])
        self.assertEqual(h.set("別的", True)["api"], {"on": False, "ok": True, "why": ""})


class Wait(Base):
    def test_change_wakes_and_only_one_waits(self):
        h, out = self.hub("claude"), []
        ver = h.wait(-1, 0)["ver"]

        def wait(name):
            r = h.wait(ver, 0)
            out.append((name, time.monotonic(), len(r["items"])))
        a = threading.Thread(target=wait, args=("舊",))
        a.start()
        time.sleep(.1)
        t0 = time.monotonic()
        b = threading.Thread(target=wait, args=("新",))
        b.start()
        a.join(2)
        self.assertEqual([x[0] for x in out], ["舊"])   # 新的來了，舊的馬上回去
        self.assertLess(out[0][1] - t0, .5)
        h.put({"id": "claude:1", "kind": "run", "icon": "chat", "title": "專題"})
        b.join(2)
        self.assertEqual(out[1][0::2], ("新", 1))

    def test_same_thing_does_not_wake(self):
        h = self.hub("claude")
        x = {"id": "claude:1", "kind": "run", "icon": "chat", "title": "專題", "at": time.time()}
        h.put(x)
        v = h._ver
        h.put(dict(x))
        self.assertEqual(h._ver, v)
        h.put({**x, "kind": "wait", "why": "permission"})
        self.assertGreater(h._ver, v)

    def test_plain_text(self):
        h = self.hub("claude")
        h.put({"id": "claude:1", "kind": "run", "title": "a\x00b\u202ec\n\ud800d" + "字" * 80, "text": None, "src": "Claude"})
        x = h.wait(-1, 0)["items"][0]
        self.assertEqual((x["title"][:7], len(x["title"]), x["title"][-1], x["text"]), ("a b c d", 60, "…", ""))
        json.dumps(x).encode()

    def test_x_hides_until_something_new(self):
        h = self.hub("claude")
        x = {"id": "claude:1", "kind": "run", "title": "專題", "at": 5}
        h.put(x)
        self.assertTrue(h.act("claude:1", "drop"))
        h.put(dict(x))
        self.assertEqual(h.wait(-1, 0)["items"], [])
        h.put({**x, "kind": "wait", "at": 9})
        self.assertEqual(len(h.wait(-1, 0)["items"]), 1)
        self.assertFalse(h.act("claude:沒有", "drop"))

    def test_say(self):
        h = self.hub("api")
        c = self.clock(h)
        self.assertGreater(h._n, 1_600_000_000_000)   # 島重開後，網頁手上的舊編號不會把新的擋掉
        for i in range(9):
            h.say("note", src="訓練", title=str(i))
        h.say("note", src="別的", title="x")
        got = h.wait(-1, 1)["say"]
        self.assertEqual([s["title"] for s in got], ["0", "1", "2", "3", "4", "5", "x"])
        self.assertEqual([s["title"] for s in h.wait(-1, got[4]["n"])["say"]], ["5", "x"])
        c.now += 6
        self.assertEqual(h.wait(-1, 0)["say"], [])            # 網頁剛載入：只說 5 秒內的
        self.assertEqual(len(h.wait(-1, 1)["say"]), 7)
        c.now += 25
        self.assertEqual(h.wait(-1, 1)["say"], [])
        h.say("note", src="訓練", title="又可以說了")
        self.assertEqual(len(h.wait(-1, 1)["say"]), 1)

    def test_someone_else_called_claude(self):
        h = self.hub("api")
        for i in range(9):
            h.say("note", id=f"note:{i}", src="Claude", title="x")
        h.say("wait", id="claude:1", src="Claude", title="真的")
        self.assertEqual([s["title"] for s in h.wait(-1, 1)["say"]], ["x"] * 6 + ["真的"])

    def test_most_50(self):
        h = self.hub("api", "claude")
        c = self.clock(h)
        h.put({"id": "claude:1", "kind": "run", "title": "專題"})
        h.job("訓練", progress=.1)
        for i in range(70):
            c.now += .01
            h.note(str(i))
        l = h.wait(-1, 0)["items"]
        self.assertEqual((len(l), l[0]["title"], l[1]["title"], l[-1]["title"]), (50, "專題", "訓練", "69"))

    def test_note_leaves_after_10_minutes(self):
        h = self.hub("api")
        c = self.clock(h)
        h.note("跑完了", url="https://example.com/a")
        x = h.wait(-1, 0)["items"][0]
        self.assertEqual((x["kind"], x["go"], "_url" in x), ("note", True, False))   # 網址不用給網頁
        self.assertTrue(h.act(x["id"], "open"))
        self.assertEqual(self.opened, ["https://example.com/a"])
        c.now += 599
        self.assertEqual(len(h.wait(-1, 0)["items"]), 1)
        c.now += 2
        self.assertEqual(h.wait(-1, 0)["items"], [])


class Job(Base):
    def setUp(self):
        super().setUp()
        self.h = self.hub("api")
        self.c = self.clock(self.h)

    def item(self):
        return self.h.wait(-1, 1)["items"][0]

    def said(self):
        return [s["what"] for s in self.h.wait(-1, 1)["say"]]

    def test_eta(self):
        for i in range(31):
            self.h.job("a", title="訓練", progress=i / 100)
            self.c.now += 10
        x = self.item()
        self.assertEqual((x["kind"], x["p"], x["title"], x["left"]), ("job", .3, "訓練", 700))
        self.h.job("a", progress=.31, eta=60)
        self.assertEqual(self.item()["left"], 60)              # 程式自己有給就用它的
        self.h.job("a", progress=None)
        self.assertEqual((self.item()["p"], self.item()["left"]), (None, None))

    def test_two_at_once(self):
        """同一瞬間送兩次（Windows 的時鐘平常 15 ms 才跳一格）。"""
        self.h.job("a", progress=0)
        self.c.now += 10
        self.h.job("a", progress=.5)
        self.h.job("a", text="第 2 步")
        self.assertEqual((self.item()["text"], self.item()["left"]), ("第 2 步", 10))

    def test_eta_unsure(self):
        self.h.job("a", progress=0)
        self.assertIsNone(self.item()["left"])                 # 只有一筆
        p = 0
        for step in [.001] * 10 + [.01] * 10:                  # 忽快忽慢
            p += step
            self.c.now += 10
            self.h.job("a", progress=p)
        self.assertIsNone(self.item()["left"])
        self.h.job("a", progress=.02)                          # 倒退：從頭估
        self.assertIsNone(self.item()["left"])

    def test_keeps_what_was_given(self):
        self.h.job("a", title="訓練", text="第 1 輪", src="train.py", url="https://example.com/", progress=.1)
        self.h.job("a", progress=.2)
        x = self.item()
        self.assertEqual((x["title"], x["text"], x["src"], x["go"], x["p"]), ("訓練", "第 1 輪", "train.py", True, .2))

    def test_progress_wakes_at_most_once_a_second(self):
        self.h.job("a", progress=0)
        v = self.h._ver
        for i in range(1, 40):                                 # 4 秒裡更新 39 次
            self.c.now += .1
            self.h.job("a", progress=i / 100)
            self.h._sweep()
        self.assertLessEqual(self.h._ver - v, 5)
        r = self.h.wait(self.h._ver, 1)
        self.assertEqual((r["items"][0]["p"], sum(self.c.waits) <= 1.1), (.39, True))   # 最後一筆一秒內還是會到

    def test_lost_and_back(self):
        self.h.job("a", title="訓練", progress=.1, stale=60)
        for _ in range(5):
            self.c.now += 10
            self.h.wait(-1, 0)
        self.assertFalse(self.item()["bad"])
        r = self.h.wait(self.h._ver, 1)                        # 正在等的時候剛好滿 60 秒：馬上回
        self.assertEqual(([s["what"] for s in r["say"]], r["items"][0]["bad"]), (["lost"], True))
        self.assertAlmostEqual(sum(self.c.waits), 10, delta=.2)
        self.c.now += 5
        self.assertEqual(self.said(), ["lost"])                # 只說一次
        self.h.job("a", progress=.2)
        self.assertFalse(self.item()["bad"])
        self.h.job("b", progress=.2, stale=60)
        for h in (11, 2):                                      # 12 小時都沒消息就拿掉，不再說一次
            for _ in range(h * 72):
                self.c.now += 50
                self.h._sweep()
            self.assertEqual((len(self.h.wait(-1, 1)["items"]), self.said()), (2, []) if h == 11 else (0, []))

    def test_sleep_is_not_lost(self):
        self.h.job("a", progress=.1, stale=600)
        self.h.wait(-1, 0)
        self.c.now += 3 * 3600                                 # 電腦睡了三小時
        self.assertEqual((self.item()["bad"], self.said()), (False, []))
        for _ in range(60):
            self.c.now += 10
            self.h.wait(-1, 0)
        self.assertTrue(self.item()["bad"])                    # 醒來後真的沒消息還是會說

    def test_done(self):
        self.h.job("a", title="訓練", progress=.1)
        self.c.now += 125
        self.h.job("a", state="done", text="準確率 0.93")
        x = self.item()
        self.assertEqual((x["kind"], x["ok"], x["secs"], x["text"], self.said()), ("end", True, 125, "準確率 0.93", ["done"]))
        self.c.now += 3
        self.h.job("a", state="done")
        self.assertEqual(self.said(), ["done"])                # 送兩次只說一次
        self.h.job("a", progress=0)                            # 同一個名字又跑一次
        self.assertEqual((self.item()["kind"], self.item()["at"]), ("job", self.c.now))
        self.h.job("a", state="failed")
        self.assertEqual((self.item()["ok"], self.said()), (False, ["done", "fail"]))
        self.c.now += 601
        self.assertEqual(self.h.wait(-1, 1)["items"], [])

    def test_x_then_done(self):
        self.h.job("a", progress=.1)
        self.h.act("job:a", "drop")
        self.c.now += 2
        self.h.job("a", progress=.2)
        self.assertEqual(self.h.wait(-1, 1)["items"], [])      # 按過 × 的進度不再出現
        self.h.job("a", state="done")
        self.assertEqual(self.item()["kind"], "end")           # 做完還是說一聲
        self.assertTrue(self.h.job_drop("a"))
        self.assertFalse(self.h.job_drop("a"))


    def test_clock_set_back(self):
        """電腦的時鐘往回調一小時：照樣說、進度照樣一秒更新。"""
        for _ in range(9):
            self.h.note("甲", src="bot")
        self.h.job("a", progress=0)
        self.c.now -= 3600
        self.assertEqual(self.h.wait(-1, 0)["say"], [])          # 剛重新載入的網頁：舊的不再說
        self.h.note("乙", src="bot")
        self.assertEqual([s["title"] for s in self.h.wait(-1, 0)["say"]], ["乙"])
        v = self.h._ver
        self.c.now += 2
        self.h.job("a", progress=.1)
        self.assertGreater(self.h._ver, v)


    def test_kept_until_the_meeting_is_over(self):
        """開會時來的通知：開多久都留著，結束後 10 分鐘才拿掉；開會前來的照樣 10 分鐘。"""
        h = self.hub("api", "meet")
        c = self.clock(h)
        names = lambda: [x["title"] for x in h.wait(-1, 0)["items"]]
        h.note("之前的")
        c.now += 60
        h.quiet("meet", True)
        c.now += 5
        h.note("開會時")
        c.now += 3600
        self.assertEqual(names(), ["開會時"])
        h.quiet("meet", False)
        c.now += 599
        self.assertEqual(names(), ["開會時"])
        h.note("之後的")
        c.now += 2
        self.assertEqual(names(), ["之後的"])
        c.now += 600
        self.assertEqual(names(), [])

    def test_two_meetings_in_a_row(self):
        """第一場剛結束又開始：第一場收著的還沒看，不能不見。隔 10 分鐘以上的就是另一回事。"""
        h = self.hub("api", "meet")
        c = self.clock(h)
        names = lambda: [x["title"] for x in h.wait(-1, 0)["items"]]
        h.quiet("meet", True)
        c.now += 60
        h.note("第一場")
        c.now += 3600
        h.quiet("meet", False)
        c.now += 30
        h.quiet("meet", True)
        c.now += 3600
        self.assertEqual(names(), ["第一場"])
        h.quiet("meet", False)
        c.now += 599
        self.assertEqual(names(), ["第一場"])
        c.now += 2
        self.assertEqual(names(), [])
        h.quiet("meet", True)
        self.assertEqual(h._calm[0], c.now)


class Ask(Base):
    def test_answer(self):
        h = self.hub("api")
        i = h.ask("要重開 bot 嗎？", ["重開", "先\x07不要"], src="部署")
        a = h.wait(-1, 0)["ask"]
        self.assertEqual((a[0]["id"], a[0]["options"], [k for k in a[0] if k[0] == "_"]), ("ask:" + i, ["重開", "先 不要"], []))
        self.assertEqual(h.ask_wait(i, 0), {"id": i, "state": "waiting"})
        for bad in (2, -1, "0", None, True, 1.0):
            self.assertFalse(h.act("ask:" + i, "answer", bad), bad)
        self.assertTrue(h.act("ask:" + i, "answer", 1))
        self.assertEqual(h.ask_wait(i, 9), {"id": i, "state": "answered", "answer": "先\x07不要", "index": 1})   # 回給程式的是它自己送來的字
        self.assertFalse(h.act("ask:" + i, "answer", 0))      # 已經答過
        self.assertEqual(h.wait(-1, 0)["ask"], [])
        self.assertIsNone(h.ask_wait("沒有", 0))

    def test_timeout_and_close(self):
        h = self.hub("api")
        c = self.clock(h)
        i, j = h.ask("a", ["好"], timeout=30), h.ask("b", ["好"])
        self.assertEqual([x["title"] for x in h.wait(-1, 0)["ask"]], ["a", "b"])   # 最舊的在前面
        self.assertEqual(h.ask_wait(i, 120)["state"], "timeout")
        self.assertAlmostEqual(sum(c.waits), 30, delta=.1)
        self.assertTrue(h.act("ask:" + j, "drop"))
        self.assertEqual(h.ask_wait(j, 120)["state"], "closed")
        c.now += 601
        h.wait(-1, 0)
        self.assertIsNone(h.ask_wait(i, 0))

    def test_not_too_many(self):
        h = self.hub("api")
        ids = [h.ask(str(i), ["好"]) for i in range(11)]
        self.assertEqual((ids.count(None), ids[-1]), (1, None))
        h.note("做完了", stay=True)
        self.assertEqual(len(h.wait(-1, 0)["ask"]), 11)   # 不按不收的通知不佔問題的名額

    def test_until_answered(self):
        """timeout 0：問的程式一直來問就一直留著；60 秒沒來，當它關掉了。"""
        h = self.hub("api")
        c = self.clock(h)
        i = h.ask("a", ["好"], timeout=0)
        for _ in range(200):
            c.now += 30
            self.assertEqual(h.ask_wait(i, 1)["state"], "waiting")
        self.assertGreater(h.wait(-1, 0)["ask"][0]["until"], c.now + 86400)
        self.assertEqual(h.ask_wait(i, 120)["state"], "waiting")   # 一次等很久的也算有來
        c.now += 8 * 3600
        h._sweep()                                                 # 電腦睡了一晚，剛醒：再等一下
        self.assertEqual(len(h.wait(-1, 0)["ask"]), 1)
        for _ in range(4):
            c.now += 20
            h._sweep()
        self.assertEqual((h.wait(-1, 0)["ask"], h.ask_wait(i, 0)["state"]), ([], "closed"))
        i = h.ask("b", ["好"], timeout=0)
        self.assertTrue(h.act("ask:" + i, "answer", 0))
        self.assertEqual(h.ask_wait(i, 0)["answer"], "好")

    def test_stay(self):
        """不按不收的通知：沒有人在等也一直留著，按了才收。"""
        h = self.hub("api")
        c = self.clock(h)
        h.note("做完了", "準確率 0.93", "訓練", stay=True)
        h.note("報告好了", src="Claude", url="https://example.com/a", stay=True)
        for _ in range(100):
            c.now += 900
            h._sweep()
        a, b = h.wait(-1, 0)["ask"]
        self.assertEqual((a["title"], a["text"], a["src"], a["options"], b["options"]), ("做完了", "準確率 0.93", "訓練", ["知道了"], ["打開", "知道了"]))
        self.assertEqual([k for k in a if k[0] == "_"], [])
        self.assertTrue(h.act(a["id"], "answer", 0))
        self.assertEqual((self.opened, len(h.wait(-1, 0)["ask"])), ([], 1))
        h.note("報告好了", "第二版", "Claude", "https://example.com/b", stay=True)   # 同一件事：換掉舊的
        b, = h.wait(-1, 0)["ask"]
        self.assertEqual(b["text"], "第二版")
        self.assertTrue(h.act(b["id"], "answer", 0))
        self.assertEqual((self.opened, h.wait(-1, 0)["ask"]), (["https://example.com/b"], []))
        h.note("x", url="https://example.com/c", stay=True)
        b, = h.wait(-1, 0)["ask"]
        self.assertTrue(h.act(b["id"], "answer", 1))   # 知道了：不打開
        h.note("x", url="https://example.com/c", stay=True)
        self.assertTrue(h.act(h.wait(-1, 0)["ask"][0]["id"], "drop"))
        self.assertEqual(len(self.opened), 1)
        for i in range(13):
            h.note(str(i), stay=True)
        self.assertEqual([x["title"] for x in h.wait(-1, 0)["ask"]], [str(i) for i in range(3, 13)])
        self.assertTrue(h.ask("問題", ["好"]))

    def test_stay_after_restart(self):
        """島更新、重開：還沒按的還在，時間照原本的；按過的不會再出來。檔案壞了就當沒有。"""
        h = self.hub("api")
        c = self.clock(h)
        h.note("做完了", "準確率 0.93", "訓練", stay=True)
        h.note("報告好了", url="https://example.com/a", stay=True)
        h.ask("問題不留", ["好"])
        at = h.wait(-1, 0)["ask"][0]["at"]
        c.now += 7200
        new = lambda: link.Hub(self.dir.name, h.cfg, lambda: None, h.app)
        g = new()
        self.clock(g).now = c.now
        g._run = lambda key: None
        g.start()
        a, b = g.wait(-1, 0)["ask"]
        self.assertEqual((a["title"], a["text"], a["src"], a["at"], b["title"], b["options"]), ("做完了", "準確率 0.93", "訓練", at, "報告好了", ["打開", "知道了"]))
        self.assertTrue(g.act(a["id"], "answer", 0) and g.act(b["id"], "answer", 0))
        self.assertEqual((self.opened, os.path.exists(os.path.join(self.dir.name, "stay.json"))), (["https://example.com/a"], False))
        for bad in ("", "[1]", '[{"title": 5}]', '{"a": 1}', "[null]"):
            with open(os.path.join(self.dir.name, "stay.json"), "w", encoding="utf-8") as f:
                f.write(bad)
            g = new()
            g._run = lambda key: None
            g.start()
            self.assertEqual(g.wait(-1, 0)["ask"], [], bad)


class Add(Base):
    def test_done_by_the_page(self):
        h = self.hub("api")
        ver = h.wait(-1, 0)["ver"]

        def page():
            r = h.wait(ver, 0)
            self.assertEqual({k: v for k, v in r["add"][0].items() if k != "n"}, {"do": "text", "text": "明天 14:00 考試"})
            self.assertTrue(h.done(r["add"][0]["n"], {"ok": True, "kind": "event"}))
        t = threading.Thread(target=page)
        t.start()
        self.assertEqual(h.add({"do": "text", "text": "明天 14:00 考試"}), {"ok": True, "kind": "event"})
        t.join(2)
        self.assertEqual(h.wait(-1, 0)["add"], [])
        self.assertFalse(h.done(1, {"ok": True}))

    def test_nobody(self):
        h = self.hub("api")
        self.assertIsNone(h.add({"do": "todo", "title": "買牛奶"}, .05))
        self.assertEqual(h.wait(-1, 0)["add"], [])             # 沒人做就收回，之後不會又冒出來


class Sources(Base):
    def use(self, **modules):
        p = mock.patch.dict(sys.modules, modules)
        p.start()
        self.addCleanup(p.stop)

    def test_broken_one_does_not_matter(self):
        class Good:
            def __init__(self, hub):
                self.hub, self.log = hub, []

            def start(self):
                self.log.append("start")
                self.hub.put({"id": "meet", "kind": "meet", "title": "Zoom"})
                self.hub.quiet("meet", True)

            def stop(self):
                self.log.append("stop")

            def status(self):
                return {"ok": True, "why": "", "now": None}

            def open(self, item_id):
                return item_id == "meet"

        class Bad(Good):
            def start(self):
                raise OSError("打不開")
        self.use(claudewatch=None, pcwatch=types.SimpleNamespace(Meet=Good, Focus=Bad))   # None：載入就失敗
        h = self.hub()
        with self.assertLogs("link", "ERROR"):
            h.set("claude", True)
            h.set("focus", True)
            h.set("bt", True)                                  # 還沒有這個類別
            s = h.set("meet", True)
        self.assertEqual([(k, s[k]["on"], s[k]["ok"], s[k]["why"]) for k in ("claude", "focus", "bt", "meet", "dl")],
                         [("claude", True, False, "error"), ("focus", True, False, "error"), ("bt", True, False, "error"), ("meet", True, True, ""), ("dl", False, True, "")])
        r = h.wait(-1, 0)
        self.assertEqual((r["on"], r["quiet"], [x["id"] for x in r["items"]]), (["claude", "meet", "focus", "bt"], "meet", ["meet"]))
        self.assertTrue(h.act("meet", "open"))
        self.assertFalse(h.act("claude:1", "open"))
        meet = h._src["meet"]
        h.set("meet", False)
        meet.start()                                           # 執行緒晚一點才停：關掉之後送來的不收
        r = h.wait(-1, 0)
        self.assertEqual((r["quiet"], r["items"], meet.log), ("", [], ["start", "stop", "start"]))
        self.assertEqual(self.saved, 5)

    def test_skip(self):
        h = self.hub()
        h.skip("obs64.exe", True)
        self.assertEqual(h.skip("Zoom.exe", True)["meet"]["skip"], ["obs64.exe", "Zoom.exe"])
        self.assertEqual(h.skip("OBS64.EXE", False)["meet"]["skip"], ["Zoom.exe"])

    def test_pick(self):
        """選哪個程式的通知：只收設定頁列出來的，名稱照列出來的存。"""
        h = self.hub("toast")
        h._src["toast"] = types.SimpleNamespace(status=lambda: {"apps": [{"id": "Line!App", "name": "LINE", "on": False}]})
        h.pick("Line!App", True)
        h.pick("別的", True)
        self.assertEqual(self.cfg["linkToast"], [{"id": "Line!App", "name": "LINE"}])
        h.pick("Line!App", False)
        self.assertEqual((self.cfg["linkToast"], self.saved), ([], 3))

    def test_agenda(self):
        """島上打的行程只有打開時才交給 gcal.py 寫進檔案，關掉就說不要寫。"""
        h, mine = self.hub("api"), {"events": [{"date": "2026-12-30", "title": "口試", "time": "14:00"}, {"date": None, "title": "壞的"}], "todos": [{"title": "買牛奶"}], "timers": []}
        h.tell({"mine": mine})
        self.assertEqual(self.mine, [])
        h.set("agenda", True)
        h.set("agenda", False)
        self.assertEqual(self.mine, [{"events": mine["events"][:1], "todos": mine["todos"]}, None])


class Look(Base):
    def test_song(self):
        h = self.hub("api")
        h.tell({"line": "這一句", "nextLine": "下一句"})
        self.assertEqual(h.song(), {"title": "測試歌", "artist": "測試歌手", "playing": True, "pos": 12.3, "dur": 200.0, "line": "這一句", "next": "下一句"})
        self.track = {**SONG, "id": "b"}
        self.assertEqual((h.song()["line"], h.song()["next"]), ("", ""))   # 換歌了，舊的那句不算
        self.track = None
        self.assertIsNone(h.song())

    def test_next_and_plans(self):
        h = self.hub("api")
        c = self.clock(h)
        c.now = time.mktime((2026, 12, 28, 10, 0, 0, 0, 0, -1))
        day = lambda d, t="", title="x", **k: {"date": f"2026-12-{d}", "time": t, "title": title, **k}
        fake = mock.Mock(wraps=link.dt)
        fake.date.today.return_value = link.dt.date(2026, 12, 28)
        self.events = [day(28, "", "寒假", d0="2026-12-20"), day(28, "09:00", "上過的課"), day(28, "11:00", "✓ 做完的"), day(28, "", "繳費截止"), day(29, "08:00", "明天的課", note="A101"), day(29, "14:00", "口 試")]
        h.tell({"mine": {"events": [day(29, "14:00", "口試"), day(28, "18:00", "吃飯", done=True), day(28, "20:00", "開會", end="21:00")],
                         "todos": [{"title": "買牛奶"}], "timers": [{"title": "煮麵", "end": c.now + 90}, {"title": "過了", "end": c.now - 5}]}})
        with mock.patch.object(link, "dt", fake):
            self.assertEqual(h.next(), {"title": "開會", "date": "2026-12-28", "time": "20:00", "end": "21:00", "note": ""})
            self.assertEqual([(e["title"], e["from"]) for e in h.plans(2) if e["time"] == "14:00"], [("口 試", "google")])   # 兩邊都有的只留日曆那筆
            self.events = self.events[:5]
            l = h.plans(2)
            self.assertEqual([(e["title"], e["from"], e["done"]) for e in l],
                             [("上過的課", "google", False), ("✓ 做完的", "google", True), ("吃飯", "island", True), ("開會", "island", False), ("寒假", "google", False), ("繳費截止", "google", False),
                              ("明天的課", "google", False), ("口試", "island", False)])
            self.assertEqual(len(h.plans(1)), 6)
            h.tell({"mine": {}})
            self.assertEqual(h.next()["title"], "繳費截止")      # 連著好幾天的寒假不算「下一件」
        h.tell({"mine": {"timers": [{"title": "煮麵", "end": c.now + 90}, {"title": "過了", "end": c.now - 5}]}})
        self.assertEqual(h.timers(), [{"title": "煮麵", "left": 90}])


class Files(Base):
    def test_examples_match_the_doc(self):
        with open(os.path.join(APP, "..", "docs", "api.md"), encoding="utf-8") as f:
            doc = f.read()
        for k, v in link.EXAMPLES.items():
            self.assertIn(v, doc, k)

    def test_opens_the_real_explorer(self):
        with mock.patch.object(link.subprocess, "Popen") as p:
            link.save_script(os.path.join(APP, "..", "scripts", "island.py"), self.dir.name)
        self.assertTrue(p.call_args[0][0].startswith(f'"{os.environ["SystemRoot"]}\\explorer.exe" /select,"'), p.call_args)

    def test_save_script(self):
        src = os.path.join(APP, "..", "scripts", "island.py")
        with open(src, "rb") as f:
            data = f.read()
        a = link.save_script(src, self.dir.name, False)
        self.assertEqual((link.save_script(src, self.dir.name, False), os.listdir(self.dir.name)), (a, ["island.py"]))   # 一樣的就用同一份
        with open(a, "ab") as f:
            f.write("# 我改過\n".encode())
        b = link.save_script(src, self.dir.name, False)
        self.assertEqual(os.path.basename(b), "island_2.py")
        with open(b, "rb") as f:
            self.assertEqual(f.read(), data)
        with open(a, "rb") as f:
            self.assertTrue(f.read().endswith("# 我改過\n".encode()))


class Http(Base):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(linkhttp, "PORTS", (0,))
        p.start()
        self.addCleanup(p.stop)
        self.h = self.hub()
        s = self.h.set("api", True)["api"]
        self.assertEqual((s["ok"], s["why"]), (True, ""))
        self.addCleanup(self.h.set, "api", False)
        self.port, self.key = s["port"], self.file()["key"]

    def send(self, method, path, body=None, key=True, headers=None, timeout=5):
        """回傳 (代碼, 內容, 標頭)。key：False＝不帶金鑰，字串＝用那個。"""
        head = {"Content-Type": "application/json"} if body is not None else {}
        if key:
            head["Authorization"] = "Bearer " + (self.key if key is True else key)
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            c.request(method, path, body if isinstance(body, (bytes, str)) or body is None else json.dumps(body), {**head, **(headers or {})})
            r = c.getresponse()
            data = r.read()
            return r.status, json.loads(data) if data else None, {k.lower(): v for k, v in r.getheaders()}
        finally:
            c.close()

    def ok(self, *a, **k):
        code, body, _ = self.send(*a, **k)
        self.assertEqual(code, 200, body)
        return body

    def bad(self, code, error, *a, **k):
        got, body, head = self.send(*a, **k)
        self.assertEqual((got, body["error"]), (code, error), body)
        self.assertTrue(re.search("[\u4e00-\u9fff]", body["message"]), body)
        self.assertEqual([h for h in head if h.startswith("access-control") or h in ("server", "date")], [])
        return body

    def raw(self, data):
        s = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        s.sendall(data)
        return s

    def items(self):
        return self.h.wait(-1, 1)["items"]


class Safe(Http):
    """規格第 6 節「安全」的每一條。"""

    def test_key(self):
        a = self.bad(401, "key", "GET", "/v1/state", key=False)
        for k in ("x", self.key[:-1], self.key + "x", self.key.upper(), "金鑰".encode().decode("latin-1")):
            self.assertEqual(self.bad(401, "key", "GET", "/v1/state", key=k), a)   # 錯的一律同一個回答
        self.assertEqual(self.bad(401, "key", "GET", "/nothing", key=False), a)   # 沒有金鑰連網址對不對都不說
        for auth in ("Basic " + self.key, self.key, "Bearer", "Bearer "):
            self.bad(401, "key", "GET", "/v1/state", key=False, headers={"Authorization": auth})
        self.ok("GET", "/v1/state", key=False, headers={"Authorization": "bearer " + self.key})

    def test_only_this_computer(self):
        self.assertEqual(self.h._src["api"]._sock.getsockname()[0], "127.0.0.1")
        for ip in {i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)} - {"127.0.0.1"}:
            with self.assertRaises(OSError):
                socket.create_connection((ip, self.port), timeout=.3)

    def test_browser(self):
        for h in ({"Origin": "https://evil.example"}, {"Origin": "null"}, {"Origin": f"http://127.0.0.1:{self.port}"}, {"Sec-Fetch-Site": "none"}, {"Sec-Fetch-Site": "cross-site"}):
            self.bad(403, "browser", "POST", "/v1/notify", {"title": "x"}, headers=h)
        for key in (True, False):
            self.bad(403, "browser", "OPTIONS", "/v1/notify", key=key)
        self.assertEqual(self.items(), [])

    def test_host(self):
        for host in ("evil.example", f"evil.example:{self.port}", "127.0.0.1", f"127.0.0.1:{self.port + 1}", f"127.0.0.1:{self.port}.evil.example", f"[::1]:{self.port}", ""):
            self.bad(403, "host", "GET", "/v1/state", headers={"Host": host})
        self.ok("GET", "/v1/state", headers={"Host": f"LocalHost:{self.port}"})
        for lines in ("", f"Host: 127.0.0.1:{self.port}\r\nHost: evil.example\r\n"):   # 沒寫、寫兩個
            s = self.raw(f"GET /v1/state HTTP/1.1\r\n{lines}Authorization: Bearer {self.key}\r\n\r\n".encode())
            self.assertIn(b" 403 ", s.recv(100))
            s.close()

    def test_too_big(self):
        self.bad(413, "big", "POST", "/v1/notify", {"title": "x" * 70_000})
        self.bad(413, "big", "POST", "/v1/notify", b"{}", headers={"Content-Length": "99999999999"})
        self.assertEqual(self.items(), [])
        self.ok("POST", "/v1/notify", {"title": "x", "多的": "y" * 65_000})
        s = self.raw(b"GET /v1/state HTTP/1.1\r\n" + b"X-A: " + b"y" * 60_000 + b"\r\nX-B: " + b"y" * 60_000)   # 標頭沒完沒了
        s.settimeout(3)
        try:
            self.assertEqual(s.recv(100), b"")
        except ConnectionError:
            pass
        s.close()

    def test_not_json(self):
        for kind in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data"):   # 網頁的表單只能送這幾種
            self.bad(415, "type", "POST", "/v1/notify", {"title": "x"}, headers={"Content-Type": kind})
        for body in ("", "x", "{", "[]", "1", "null", '{"title":}', "[" * 30_000, '{"title":"x"} x', '{"id":' + "9" * 9000 + "}"):
            self.bad(400, "json", "POST", "/v1/notify", body.encode())
        s = self.raw(f"POST /v1/notify HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nAuthorization: Bearer {self.key}\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n".encode())
        self.assertIn(b" 411 ", s.recv(100))
        s.close()

    def test_wrong_kinds(self):
        for path, body in (("notify", {}), ("notify", {"title": 5}), ("notify", {"title": ["x"]}), ("notify", {"title": " \x00\n "}), ("notify", {"title": "x", "text": {"a": 1}}),
                           ("notify", {"title": "x", "source": 1}), ("job", {"title": "x"}), ("job", {"id": "a", "state": "跑"}), ("job", {"id": "a", "state": ["done"]}),
                           ("job", {"id": "a", "progress": 63}), ("job", {"id": "a", "progress": -0.1}), ("job", {"id": "a", "progress": "0.5"}), ("job", {"id": "a", "progress": True}),
                           ("job", {"id": "a", "eta": -1}), ("job", {"id": "a", "stale": 1}), ("ask", {"title": "x"}), ("ask", {"title": "x", "options": []}),
                           ("ask", {"title": "x", "options": ["1", "2", "3", "4", "5"]}), ("ask", {"title": "x", "options": ["好", 1]}), ("ask", {"title": "x", "options": ["好", ""]}),
                           ("ask", {"title": "x", "options": "好"}), ("ask", {"title": "x", "options": ["好"], "timeout": 9999}), ("ask", {"title": "x", "options": ["好"], "wait": 500}),
                           ("add", {}), ("add", {"text": 5}), ("add", {"kind": "file"}), ("add", {"kind": "event", "title": "x"}), ("add", {"kind": "event", "title": "x", "date": "2026-02-30"}),
                           ("add", {"kind": "event", "title": "x", "date": "2026-12-30", "time": "25:00"}), ("add", {"kind": "timer", "title": "x"}), ("add", {"kind": "timer", "minutes": 0}),
                           ("do", {}), ("do", {"do": "shutdown"}), ("do", {"do": ["play"]})):
            with mock.patch.object(linkhttp, "BURST", 999):
                self.h._src["api"].rate[True].n = 99
                self.bad(400, "value", "POST", "/v1/" + path, body)
        for body in (b'{"id":"a","progress":NaN}', b'{"id":"a","progress":Infinity}', b'{"id":"a","eta":1e999}'):
            self.bad(400, "value", "POST", "/v1/job", body)
        for q in ("0", "43", "x", "nan", "inf"):
            self.bad(400, "value", "GET", "/v1/agenda?days=" + q)
        r = self.h.wait(-1, 1)
        self.assertEqual((r["items"], r["ask"], r["add"], self.acts), ([], [], [], []))

    def test_options_that_look_the_same(self):
        a = "把資料夾裡三個月以前的舊檔案全部刪掉（"
        self.bad(400, "value", "POST", "/v1/ask", {"title": "?", "options": [a + "先備份）", a + "不備份，救不回來）"]})
        self.assertEqual(self.h.wait(-1, 1)["ask"], [])

    def test_long_and_odd_text(self):
        self.ok("POST", "/v1/notify", {"title": "字" * 500, "text": "a\u202eb\x1b[31m\r\nc" + "x" * 500, "source": "s" * 500})
        x = self.items()[0]
        self.assertEqual((len(x["title"]), len(x["text"]), len(x["src"]), x["text"][:10]), (60, 120, 24, "a b [31m c"))
        self.ok("POST", "/v1/notify", {"title": "<img src=x onerror=alert(1)>"})   # 原樣當文字，網頁那邊用 esc()
        self.assertEqual(self.items()[1]["title"], "<img src=x onerror=alert(1)>")

    def test_time_in_full_width_digits(self):
        self.bad(400, "value", "POST", "/v1/add", {"kind": "event", "title": "x", "date": "2026-12-30", "time": "1４:3０"})

    def test_url(self):
        for u in ("file:///C:/Windows/System32/calc.exe", "javascript:alert(1)", "java\nscript:alert(1)", "data:text/html,x", "ms-settings:", "C:\\Windows\\notepad.exe", "\\\\evil\\share",
                  "http:", "http://", "https:///x", " //evil.example", "https", 5, ["https://a.b"], "https://a.b/" + "x" * 2000):
            self.bad(400, "value", "POST", "/v1/notify", {"title": "x", "url": u})
        self.assertEqual(self.items(), [])
        self.ok("POST", "/v1/notify", {"title": "x", "url": 'https://example.com/a?q=中 文&b="--flag'})
        self.assertEqual(self.opened, [])                      # 使用者點了才開
        self.assertTrue(self.h.act(self.items()[0]["id"], "open"))
        self.assertEqual(self.opened, ["https://example.com/a?q=%E4%B8%AD%20%E6%96%87&b=%22--flag"])

    def test_rate(self):
        t0, codes = time.monotonic(), []
        while len(codes) < 70:
            codes.append(self.send("POST", "/v1/job", {"id": "a", "progress": .1})[0])
        took = time.monotonic() - t0
        self.assertEqual(set(codes), {200, 429})
        self.assertAlmostEqual(codes.count(200), 40 + 10 * took, delta=3)
        time.sleep(.3)
        self.ok("GET", "/v1/state")                            # 等一下又可以了

    def test_wrong_key_does_not_use_up_the_rate(self):
        codes = [self.send("GET", "/v1/state", key="x")[0] for _ in range(60)]
        self.assertEqual(set(codes), {401, 429})
        self.ok("GET", "/v1/state")

    def test_30_connections(self):
        l = [socket.create_connection(("127.0.0.1", self.port), timeout=3) for _ in range(30)]
        time.sleep(.3)
        self.assertEqual(len(self.h._src["api"]._conns), 16)
        turned_away = 0
        for s in l:
            s.settimeout(.05)
            try:
                turned_away += b" 429 " in s.recv(100)
            except TimeoutError:
                pass
        self.assertEqual(turned_away, 14)
        for s in l:
            s.close()
        time.sleep(.2)
        self.assertEqual(len(self.h._src["api"]._conns), 0)
        self.ok("GET", "/v1/state")

    def test_slow(self):
        with mock.patch.object(linkhttp, "SLOW", .6):
            halves = [self.raw(x) for x in (b"", b"GET /v1/st", b"GET /v1/state HTTP/1.1\r\nHost: ", b"POST /v1/notify HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nAuthorization: Bearer %s\r\n"
                                            b"Content-Type: application/json\r\nContent-Length: 50\r\n\r\n{" % (self.port, self.key.encode()))]
            t0 = time.monotonic()
            drip = self.raw(b"G")
            try:
                for _ in range(40):                            # 每 0.05 秒送一個字：也不能一直占著
                    time.sleep(.05)
                    drip.sendall(b"E")
            except OSError:
                pass
            self.assertLess(time.monotonic() - t0, 1.6)
            for s in halves:
                s.settimeout(1)
                self.assertEqual(s.recv(10), b"")
                s.close()
            drip.close()
        self.assertEqual(self.items(), [])
        self.ok("GET", "/v1/state")

    def test_key_not_in_log_or_settings(self):
        with self.assertLogs(level="DEBUG") as got:
            logging.info("x")
            self.send("GET", "/v1/state?" + self.key)
            self.send("GET", "/v1/state", key="x")
            self.h.set("api", False)
            self.h.set("api", True)
        self.assertNotIn(self.key, "\n".join(got.output))
        self.assertNotIn(self.key, json.dumps([self.cfg, self.h.state(), self.h.wait(-1, 0)]))

    def test_strange_requests(self):
        for path in ("/", "/v1", "/v2/state", "/v1/files", "/v1/state/x/y", "/v1/../v1/state", "/etc/passwd", "//v1/state/a/b"):
            self.bad(404, "path", "GET", path)
        for m, path in (("POST", "/v1/state"), ("GET", "/v1/notify"), ("PUT", "/v1/job"), ("DELETE", "/v1/job"), ("PATCH", "/v1/job/a"), ("GET", "/v1/ask"), ("FOO", "/v1/state")):
            self.bad(405, "method", m, path)
        self.assertEqual(self.send("HEAD", "/v1/state")[0], 405)
        for data in (b"\r\n", b"GET\r\n\r\n", b"GET /v1/state\r\n\r\n", b"GET /v1/state HTTP/9\r\n\r\n", b"\x16\x03\x01\x02\x00\x01\x00\r\n\r\n", b"A" * 70_000 + b"\r\n\r\n"):
            s = self.raw(data)
            try:
                self.assertNotIn(b" 200 ", s.recv(4096))
            except ConnectionError:
                pass
            s.close()
        self.ok("GET", "/v1/state")


class Switch(Http):
    def test_closing_lets_go(self):
        """關掉接口：等答案的馬上放掉、送一半的切斷、埠放開。馬上再打開還是同一個埠、同一把金鑰。"""
        with mock.patch.object(linkhttp, "PORTS", (self.port, 0)):
            out, half = [], self.raw(b"GET /v1/st")
            t = [threading.Thread(target=lambda: out.append((self.send("POST", "/v1/ask", {"title": "?", "options": ["好"], "wait": 60}, timeout=20)[1], time.monotonic()))) for _ in range(3)]
            for x in t:
                x.start()
            while len(self.h.wait(-1, 0)["ask"]) < 3:
                time.sleep(.01)
            t0 = time.monotonic()
            self.h.set("api", False)
            for x in t:
                x.join(3)
            self.assertEqual(([r["state"] for r, _ in out], max(at for _, at in out) - t0 < .5), (["closed"] * 3, True))
            self.assertFalse(self.file()["on"])
            with self.assertRaises(OSError):
                socket.create_connection(("127.0.0.1", self.port), timeout=.3)
            half.settimeout(1)
            try:
                self.assertEqual(half.recv(10), b"")
            except ConnectionError:
                pass
            t0 = time.monotonic()
            for _ in range(10):
                s = self.h.set("api", True)["api"]
                self.assertEqual((s["port"], self.file()["key"], self.file()["on"]), (self.port, self.key, True))
                self.ok("GET", "/v1/state")
                self.h.set("api", False)
            self.assertLess(time.monotonic() - t0, 3)          # 剛才切斷的那條不會讓後面每次都多等
            half.close()
            self.h.set("api", True)

    def test_port_taken(self):
        a = socket.socket()
        self.addCleanup(a.close)
        a.bind(("127.0.0.1", 0))
        a.listen()
        taken = a.getsockname()[1]
        self.h.set("api", False)
        with mock.patch.object(linkhttp, "PORTS", (taken,)), self.assertLogs("linkhttp", "WARNING"):
            s = self.h.set("api", True)["api"]
        self.assertEqual((s["on"], s["ok"], s["why"]), (True, False, "port"))
        with mock.patch.object(linkhttp, "PORTS", (taken, 0)):
            s = self.h.set("api", True)["api"]
        self.assertTrue(s["ok"] and s["port"] != taken)

    def test_new_key(self):
        self.assertRegex(self.key, r"^[\w-]{43}$")
        self.assertEqual(self.h.new_key()["api"]["port"], self.port)
        new = self.file()["key"]
        self.assertNotEqual(new, self.key)
        self.bad(401, "key", "GET", "/v1/state")
        self.ok("GET", "/v1/state", key=new)
        with open(os.path.join(self.dir.name, "link.json"), "w", encoding="utf-8") as f:
            f.write("{壞")
        self.h.set("api", False)
        self.h.set("api", True)
        self.port = self.h.state()["api"]["port"]
        self.ok("GET", "/v1/state", key=self.file()["key"])    # 檔案壞了就重做一把


class Use(Http):
    def test_notify_and_encodings(self):
        self.ok("POST", "/v1/notify", {"title": "跑完了", "text": "花了 12 分", "source": "訓練"})
        s = '{"title":"跑完了","text":"花了 12 分"}'
        self.ok("POST", "/v1/notify", s.replace('"', "'").encode())
        self.ok("POST", "/v1/notify", ("\ufeff" + s).encode())
        if ctypes.windll.kernel32.GetACP() == 950:             # 中文 Windows：有的程式送 Big5
            self.ok("POST", "/v1/notify", s.encode("cp950"))
        self.assertEqual({(x["title"], x["text"]) for x in self.items()}, {("跑完了", "花了 12 分")})
        self.assertEqual([s["what"] for s in self.h.wait(-1, 1)["say"]][:1], ["note"])
        self.assertEqual([x["src"] for x in self.h.state()["api"]["last"]], ["", "訓練"])

    def test_job(self):
        self.ok("POST", "/v1/job", {"id": "訓練 1", "title": "MobileNet", "progress": .42, "text": "第 21/50 輪", "source": "train.py"})
        x = self.items()[0]
        self.assertEqual((x["id"], x["kind"], x["p"], x["title"], x["bad"]), ("job:訓練 1", "job", .42, "MobileNet", False))
        self.ok("POST", "/v1/job", {"id": "訓練 1", "progress": None, "title": ""})
        self.assertEqual((self.items()[0]["p"], self.items()[0]["title"]), (None, "MobileNet"))
        self.ok("DELETE", "/v1/job/%E8%A8%93%E7%B7%B4%201")
        self.bad(404, "id", "DELETE", "/v1/job/%E8%A8%93%E7%B7%B4%201")
        self.assertEqual((self.items(), self.h.wait(-1, 1)["say"]), ([], []))

    def test_ask(self):
        r = self.ok("POST", "/v1/ask", {"title": "要重開 bot 嗎？", "options": ["重開", "先不要"]})
        self.assertEqual(r["state"], "waiting")
        path = "/v1/ask/" + r["id"]
        self.assertEqual(self.ok("GET", path)["state"], "waiting")
        threading.Timer(.2, self.h.act, ("ask:" + r["id"], "answer", 0)).start()
        t0 = time.monotonic()
        self.assertEqual(self.ok("GET", path + "?wait=25"), {"id": r["id"], "state": "answered", "answer": "重開", "index": 0})
        self.assertLess(time.monotonic() - t0, 1)
        self.bad(404, "id", "GET", "/v1/ask/xyz")
        r = self.ok("POST", "/v1/ask", {"title": "x", "options": ["好"]})
        self.ok("DELETE", "/v1/ask/" + r["id"])
        self.assertEqual(self.ok("GET", "/v1/ask/" + r["id"])["state"], "closed")
        self.bad(404, "id", "DELETE", "/v1/ask/xyz")
        r = self.ok("POST", "/v1/ask", {"title": "x", "options": ["好"], "timeout": 0})
        self.assertEqual(self.ok("GET", "/v1/ask/" + r["id"])["state"], "waiting")
        self.ok("DELETE", "/v1/ask/" + r["id"])
        self.bad(400, "value", "POST", "/v1/ask", {"title": "x", "options": ["好"], "timeout": 3})

    def test_notify_stay(self):
        self.ok("POST", "/v1/notify", {"title": "做完了", "stay": True})
        self.ok("POST", "/v1/notify", {"title": "一般的", "stay": False})
        r = self.h.wait(-1, 0)
        self.assertEqual(([a["title"] for a in r["ask"]], [x["title"] for x in r["items"]]), (["做完了"], ["一般的"]))
        self.bad(400, "value", "POST", "/v1/notify", {"title": "x", "stay": "yes"})

    def test_asker_gone(self):
        """問的程式被關掉了：問題收起來，不要留在畫面上。"""
        body = json.dumps({"title": "?", "options": ["好"], "wait": 60}).encode()
        s = self.raw(b"POST /v1/ask HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nAuthorization: Bearer %s\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n" % (self.port, self.key.encode(), len(body)) + body)
        while not self.h.wait(-1, 0)["ask"]:
            time.sleep(.01)
        s.close()
        end = time.monotonic() + 4
        while self.h.wait(-1, 0)["ask"] and time.monotonic() < end:
            time.sleep(.05)
        self.assertEqual(self.h.wait(-1, 0)["ask"], [])

    def test_add(self):
        self.h.add = functools.partial(self.h.add, seconds=.3)
        self.bad(503, "not_ready", "POST", "/v1/add", {"text": "明天 14:00 考試"})
        for m in ({}, {"minutes": None}, {"minutes": 0}):
            self.bad(400, "value", "POST", "/v1/add", {"kind": "timer", **m})
        got = []

        def page(result):
            r = self.h.wait(-1, 0)
            while not r["add"]:
                r = self.h.wait(r["ver"], 0)
            got.append(r["add"][0])
            self.h.done(r["add"][0]["n"], result)
        for body, what, result, back in (
                ({"text": "明天 14:00 考試"}, {"do": "text", "text": "明天 14:00 考試"}, {"ok": True, "kind": "event", "title": "考試", "date": "2026-12-29", "time": "14:00", "end": "", "dup": False, "多的": 1},
                 {"ok": True, "kind": "event", "title": "考試", "date": "2026-12-29", "time": "14:00", "end": "", "dup": False}),
                ({"kind": "event", "title": "口試", "date": "2026-12-30", "time": "14:00", "end": "15:00"}, {"do": "event", "title": "口試", "date": "2026-12-30", "time": "14:00", "end": "15:00", "note": ""}, {"ok": True}, {"ok": True}),
                ({"kind": "todo", "title": "買牛奶"}, {"do": "todo", "title": "買牛奶"}, {"ok": True}, {"ok": True}),
                ({"kind": "timer", "minutes": 25}, {"do": "timer", "min": 25, "title": ""}, {"ok": True}, {"ok": True})):
            t = threading.Thread(target=page, args=(result,))
            t.start()
            self.assertEqual(self.ok("POST", "/v1/add", body), back)
            t.join(2)
            self.assertEqual({k: v for k, v in got[-1].items() if k != "n"}, what)
        t = threading.Thread(target=page, args=({"ok": False, "error": "日期不對"},))
        t.start()
        self.assertEqual(self.bad(400, "unclear", "POST", "/v1/add", {"text": "2/30 考試"})["message"], "日期不對")
        t.join(2)

    def test_add_too_fast(self):
        """程式寫錯一直加：30 個以後要等。其他的照樣能用。"""
        n = []
        self.h.add = lambda what: n.append(what) or {"ok": True}
        for i in range(30):
            self.ok("POST", "/v1/add", {"kind": "todo", "title": f"第 {i} 件"})
        self.bad(429, "fast", "POST", "/v1/add", {"kind": "todo", "title": "太多了"})
        self.bad(400, "value", "POST", "/v1/add", {"kind": "todo"})
        self.assertEqual(len(n), 30)
        self.ok("GET", "/v1/state")

    def test_state_and_agenda(self):
        self.h.tell({"line": "這一句", "nextLine": "", "mine": {"events": [{"date": time.strftime("%Y-%m-%d"), "time": "23:59", "title": "交作業"}], "todos": [{"title": "買牛奶"}], "timers": [{"title": "煮麵", "end": time.time() + 60}]}})
        s = self.ok("GET", "/v1/state")
        self.assertEqual((s["app"], s["version"], s["song"]["line"], s["next"]["title"], s["quiet"]), ("lyric-island", 15, "這一句", "交作業", ""))
        self.assertIn(s["timers"][0]["left"], (59, 60))
        a = self.ok("GET", "/v1/agenda?days=1")
        self.assertEqual((a["events"], a["todos"]), ([{"date": time.strftime("%Y-%m-%d"), "time": "23:59", "end": "", "title": "交作業", "note": "", "from": "island", "done": False}], [{"title": "買牛奶"}]))
        self.assertEqual(self.ok("GET", "/v1/agenda")["events"], a["events"])

    def test_do(self):
        for w in ("play", "pause", "next", "prev", "show", "hide"):
            self.assertEqual(self.ok("POST", "/v1/do", {"do": w}), {"ok": True})
        self.assertEqual(self.acts, ["play", "pause", "next", "prev", "show", "hide"])


class Script(Http):
    """scripts/island.py：真的當成另一個程式跑。"""
    DIR = os.path.normpath(os.path.join(APP, "..", "scripts"))

    def py(self, *a, code=0):
        r = subprocess.run([sys.executable, "-X", "utf8", *a], capture_output=True, text=True, encoding="utf-8", timeout=30,
                           env={**os.environ, "LYRIC_DATA": self.dir.name, "PYTHONPATH": self.DIR, "PYTHONDONTWRITEBYTECODE": "1"})
        self.assertEqual(r.returncode, code, r.stderr)
        return r.stdout.strip(), r.stderr.strip()

    def cmd(self, *a, **k):
        return self.py(os.path.join(self.DIR, "island.py"), *a, **k)

    def shown(self, not_id="", sec=12):
        """等到島上有題目（不是 not_id 那一題），回傳代號。"""
        end = time.monotonic() + sec
        while time.monotonic() < end:
            x = [a["id"] for a in self.h.wait(-1, 0)["ask"] if a["id"] != not_id]
            if x:
                return x[0]
            time.sleep(.05)
        self.fail("島上沒有題目")

    def asking(self, *a):
        p = subprocess.Popen([sys.executable, "-X", "utf8", os.path.join(self.DIR, "island.py"), "ask", "要重開嗎？", "重開", "先不要", *a], stdout=subprocess.PIPE,
                             env={**os.environ, "LYRIC_DATA": self.dir.name, "PYTHONDONTWRITEBYTECODE": "1"})
        self.addCleanup(p.kill)
        self.addCleanup(p.stdout.close)
        return p, self.shown()

    def test_ask_stuck(self):
        """一直等的問題：島卡住超過 4 秒，問的人還在等，之後按了收得到。"""
        p, i = self.asking("--timeout", "0")
        with self.h._cv:
            time.sleep(5.5)
        self.assertEqual(self.shown(), i)
        time.sleep(.5)
        self.assertIsNone(p.poll())
        self.h.act(i, "answer", 0)
        self.assertEqual(p.communicate(timeout=10)[0].decode().strip(), "重開")

    def test_ask_restart(self):
        """等的時候島重開：再問一次，有時間限制的用剩下的時間。"""
        for a in ("0", "60"):
            p, i = self.asking("--timeout", a)
            self.h.close()
            time.sleep(1.5)
            self.h = link.Hub(self.dir.name, self.cfg, lambda: None, self.h.app)
            self.h.start()
            j = self.shown(i)
            self.assertIsNone(p.poll())
            left = [x["until"] for x in self.h.wait(-1, 0)["ask"]][0] - time.time()
            self.assertTrue(left > 1e8 if a == "0" else 40 < left < 60, left)
            self.h.act(j, "answer", 1)
            self.assertEqual(p.communicate(timeout=10)[0].decode().strip(), "先不要")

    def test_progress(self):
        """更新得再快，也是背景每秒送一次；最後做完一定送到，程式結束前會等它。"""
        got, job = [], self.h.job
        self.h.job = lambda name, state="running", **new: got.append((state, new.get("progress"), new.get("text"))) or job(name, state, **new)
        out, _ = self.py("-c", """if 1:
            import island, time
            t, n = time.perf_counter(), 0
            with island.progress("訓練") as p:
                while time.perf_counter() - t < 3:
                    n += 1
                    p.update(min(1, n / 1e6), f"第 {n} 次")
            print(n)""")
        self.assertGreater(int(out), 1000)
        self.assertTrue(3 <= len(got) <= 6, got)   # 開始、中間至少一次、做完。電腦忙的時候中間會少送幾次
        self.assertEqual((got[-1][0], got[-1][2]), ("done", ""))
        x = self.items()[0]
        self.assertEqual((x["kind"], x["ok"], x["title"], x["src"], 1 <= x["secs"] <= 5), ("end", True, "訓練", "Python", True))

    def test_track_and_errors(self):
        _, err = self.py("-c", """if 1:
            import island
            assert list(island.track(range(5), "轉檔")) == [0, 1, 2, 3, 4]
            for x in island.track(iter("abc"), "中途離開"):
                if x == "b":
                    break
            class Odd:
                def __str__(self):
                    raise RuntimeError
                def __len__(self):
                    raise TypeError("算不出來")
                def __iter__(self):
                    return iter("ab")
            assert list(island.track(Odd(), "沒有長度")) == ["a", "b"]
            island.job("自己管", title="上傳", progress=float("nan"), eta="x", stale=1)   # 奇怪的值不能讓程式停掉
            assert (island.job(Odd()), island.notify(Odd()), island.ask(Odd(), 5), island.add(Odd()), island.agenda("x")) == (None, False, None, None, None)
            p = island.progress("沒有說完")
            p.update(7)
            with island.progress("訓練"):
                raise ValueError("形狀不對")""", code=1)
        self.assertTrue(err.endswith("ValueError: 形狀不對"), err)
        got = {x["title"]: (x["kind"], x.get("ok"), x["text"]) for x in self.items()}
        self.assertEqual(got, {"轉檔": ("end", True, "5/5"), "沒有長度": ("end", True, "2"), "中途離開": ("end", False, "1"), "上傳": ("job", None, ""), "沒有說完": ("end", False, "程式結束了"), "訓練": ("end", False, "ValueError: 形狀不對")})

    def test_answers(self):
        def page():
            v = -1
            while not self.bye:
                r = self.h.wait(v, 0)
                v = r["ver"]
                for a in r["ask"]:
                    self.h.act(a["id"], "answer", 1)
                for a in r["add"]:
                    self.h.done(a["n"], {"ok": True, "kind": "event", "title": "考試", "date": "2026-12-29", "time": "14:00"} if "考試" in a["text"] else {"ok": False, "error": "看不懂"})
        self.bye = False
        t = threading.Thread(target=page)
        t.start()
        try:
            self.assertEqual(self.cmd("ask", "要重開嗎？", "重開", "先不要"), ("先不要", ""))
            self.assertEqual(self.cmd("ask", "一直等", "好", "不好", "--timeout", "0"), ("不好", ""))
            self.assertEqual(self.cmd("add", "明天", "14:00", "考試"), ("行程 2026-12-29 14:00 考試", ""))
            self.assertEqual(self.cmd("add", "嗯", code=1), ("", "看不懂"))
            self.assertEqual(json.loads(self.cmd("state")[0])["song"]["title"], "測試歌")
        finally:
            self.bye = True
            self.h._bump()
            t.join(2)

    def test_run(self):
        """跑別的程式：輸出、結束代碼都不變，說做完或停了。"""
        self.assertEqual(self.cmd("run", "--name", "甲", "--", sys.executable, "-c", "import sys; print(sys.argv[1:]); sys.exit(3)", "--", "--name", "x y", code=3), ("['--', '--name', 'x y']", ""))
        self.cmd("run", "--name", "乙", "--", sys.executable, "-c", "import ctypes; ctypes.windll.kernel32.ExitProcess(0xC0000005)", code=0xC0000005)
        self.cmd("run", "--name", "丙", sys.executable, "-c", "")
        self.assertEqual([(x["title"], x["ok"], x["text"]) for x in self.items()], [("甲", False, "結束代碼 3"), ("乙", False, "結束代碼 3221225477"), ("丙", True, "")])

    def test_jupyter_stop(self):
        """Jupyter 的一格按了停止或出錯，沒說完的馬上算停了；好幾格一起用的、跑完的不受影響。"""
        out, _ = self.py("-c", """if 1:
            import sys, types
            class Events:
                on = []
                def register(self, name, fn): self.on.append(fn)
                def unregister(self, name, fn): self.on.remove(fn)
                def cell(self, e=None):
                    for f in self.on[:]: f(types.SimpleNamespace(error_in_exec=e))
            ev = Events()
            sys.modules["IPython"] = types.SimpleNamespace(get_ipython=lambda: types.SimpleNamespace(events=ev))
            import island
            def state(p): return island._full[p.id]["state"], island._full[p.id].get("text")
            a = island.progress("按停止"); a.update(.5, "第 5 份"); ev.cell(KeyboardInterrupt())
            b = island.progress("出錯"); b.update(.5); ev.cell(ValueError("壞了"))
            c = island.progress("好幾格一起"); c.update(.5); ev.cell(); d = state(c)[0]; c.update(.6); c.end()
            with island.progress("跑完"): pass
            e = island.progress("重跑"); e.update(.5); f = island.progress("重跑"); f.update(.1); f.end(); ev.cell(KeyboardInterrupt())
            print(state(a), state(b), d, state(c)[0], state(e)[0], len(ev.on))
        """)
        self.assertEqual(out, "('failed', '按了停止') ('failed', 'ValueError: 壞了') running done done 0")

    def test_island_is_off(self):
        """島沒開：什麼都不丟，連不上只等一次 0.5 秒。"""
        code = """if 1:
            import island, sys, time
            t = time.perf_counter()
            for i in range(200):
                assert (island.notify("x"), island.ask("x", ["好"]), island.add("x"), island.state(), island.agenda(), island.job("a")) == (False, None, None, None, None, None)
            with island.progress("x") as p:
                p.update(.5)
            assert list(island.track([1, 2])) == [1, 2]
            sys.exit(0 if time.perf_counter() - t < .9 else f"{time.perf_counter() - t:.2f} 秒")"""
        port = self.port
        self.h.set("api", False)
        self.py("-c", code)
        self.assertEqual(self.cmd("notify", "x", code=1), ("", "島沒開，或接口沒打開（島的設定 → 連動 → 開放接口）"))
        with open(os.path.join(self.dir.name, "link.json"), "w", encoding="utf-8") as f:   # 島當掉了，檔案還寫著開著
            json.dump({"v": 1, "on": True, "port": port, "key": "x"}, f)
        self.py("-c", code)
        os.remove(os.path.join(self.dir.name, "link.json"))
        self.py("-c", code)

    def test_opened_later(self):
        """跑到一半才打開接口，馬上就跑完：最後一則還是會到。"""
        self.h.set("api", False)
        out = subprocess.Popen([sys.executable, "-X", "utf8", "-B", "-c", "import island\nwith island.progress('訓練') as p:\n    print(1, flush=True); input()"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               env={**os.environ, "LYRIC_DATA": self.dir.name, "PYTHONPATH": self.DIR})
        out.stdout.readline()
        time.sleep(.3)
        self.h.set("api", True)
        out.communicate(b"\n", timeout=10)
        self.assertEqual([(x["title"], x["kind"]) for x in self.items()], [("訓練", "end")])

    def test_someone_else_on_the_port(self):
        """島當掉、埠被別的程式拿去用：回什麼怪東西都當作沒開。"""
        s = socket.socket()
        self.addCleanup(s.close)
        s.bind(("127.0.0.1", 0))
        s.listen()

        def answer():
            for body in (b"[1, 2]", b"<html>", b""):
                c, _ = s.accept()
                c.recv(4096)
                c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
                c.close()
        threading.Thread(target=answer, daemon=True).start()
        self.h.set("api", False)
        with open(os.path.join(self.dir.name, "link.json"), "w", encoding="utf-8") as f:
            json.dump({"v": 1, "on": True, "port": s.getsockname()[1], "key": "x"}, f)
        self.py("-c", """if 1:
            import island
            for _ in range(3):
                assert island.notify("x") is False and island.state() is None
                island._rest = 0.0
                assert island._thread is None or island._thread.is_alive()""")

    def test_python_38(self):
        with open(os.path.join(self.DIR, "island.py"), encoding="utf-8") as f:
            ast.parse(f.read(), feature_version=(3, 8))


if __name__ == "__main__":
    unittest.main()
