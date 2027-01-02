"""toastwatch.py：只說選了的程式、打開之前的不說、清掉了跟著拿掉。通知中心換成假的，不碰真的通知。"""
import threading
import time
import unittest
from unittest import mock

import toastwatch
from pcwatch import Off

STAMP = toastwatch.stamp   # 下面會換成假的


class Hub:
    def __init__(self, *picked):
        self.cfg, self.items, self.says = {"linkToast": [{"id": p, "name": p.title()} for p in picked]}, {}, []

    def put(self, x):
        self.items[x["id"]] = x

    def drop(self, i):
        self.items.pop(i, None)

    def drop_src(self, key):
        self.items = {k: v for k, v in self.items.items() if not k.startswith(key + ":")}

    def say(self, what, **kw):
        self.says.append((what, kw["src"], kw["title"], kw["text"]))


class Fake:
    """通知中心：box 是 {編號: (程式編號, 名稱, 每行字)}。改了就換檔案時間。"""
    box, tick, reads = {}, 0, 0

    def all(self):
        type(self).reads += 1
        return dict(self.box)

    def app(self, n):
        return n[0], n[1]

    def text(self, n):
        return n[2]


class ToastTest(unittest.TestCase):
    def setUp(self):
        Fake.box, Fake.tick, Fake.reads = {1: ("chat", "Chat", ["舊的", "之前就有"])}, 1, 0
        self.enterContext(mock.patch.object(toastwatch, "Center", Fake))
        self.enterContext(mock.patch.object(toastwatch, "stamp", lambda: [Fake.tick]))
        real = toastwatch.wait
        self.enterContext(mock.patch.object(toastwatch, "wait", lambda things, sec: real(things, .01)))

    def go(self, t):
        before = set(threading.enumerate())
        t.start()
        mine = set(threading.enumerate()) - before

        def end():   # 等它真的停：慢一步的話會去讀下一項測試的假通知中心，次數就多一次
            t.stop()
            for th in mine:
                th.join(3)
        self.addCleanup(end)

    def run_it(self, *picked):
        hub = Hub(*picked)
        t = toastwatch.Toasts(hub)
        self.go(t)
        self.until(lambda: Fake.reads)
        time.sleep(.03)
        return hub, t

    def until(self, ok):
        end = time.time() + 3
        while not ok():
            self.assertLess(time.time(), end)
            time.sleep(.005)

    def add(self, i, *what):
        Fake.box = {**Fake.box, i: what}
        Fake.tick += 1

    def test_only_new_and_picked(self):
        hub, t = self.run_it("chat")
        self.assertEqual((hub.says, hub.items), ([], {}))   # 打開之前就有的不說
        self.add(2, "ads", "Ads", ["特價", "看都不看"])
        self.add(3, "chat", "Chat", ["小明", "到了嗎", "第三行"])
        self.until(lambda: hub.says)
        self.assertEqual(hub.says, [("note", "Chat", "小明", "到了嗎 第三行")])
        self.assertEqual(list(hub.items), ["toast:3"])
        self.assertEqual([(a["id"], a["on"]) for a in t.status()["apps"]], [("ads", False), ("chat", True)])

    def test_reads_only_when_changed(self):
        self.run_it("chat")
        time.sleep(.2)
        self.assertEqual(Fake.reads, 1)

    def test_no_file_reads_every_time(self):
        self.enterContext(mock.patch.object(toastwatch, "stamp", lambda: [0, 0]))
        hub, _ = self.run_it("chat")
        self.add(2, "chat", "Chat", ["小明"])
        self.until(lambda: hub.says)

    def test_gone_from_windows(self):
        hub, t = self.run_it("chat")
        self.add(2, "chat", "Chat", ["小明"])
        self.until(lambda: hub.items)
        with mock.patch.object(toastwatch.os, "startfile") as go:
            self.assertTrue(t.open("toast:2"))
            self.assertFalse(t.open("toast:9"))
        go.assert_called_once_with("shell:AppsFolder\\chat")
        Fake.box = {1: Fake.box[1]}
        Fake.tick += 1
        self.until(lambda: not hub.items)
        self.assertFalse(t.open("toast:2"))

    def test_no_text(self):
        hub, _ = self.run_it("chat")
        self.add(2, "chat", "Chat", [])
        self.add(3, "chat", "Chat", ["有字"])
        self.until(lambda: hub.says)
        self.assertEqual(list(hub.items), ["toast:3"])

    def test_picked_stays_listed(self):
        """選過、但最近沒有通知的程式還是要列出來，才關得掉。"""
        _, t = self.run_it("mail")
        self.assertEqual([(a["name"], a["on"]) for a in t.status()["apps"]], [("Chat", False), ("Mail", True)])

    def test_denied(self):
        self.enterContext(mock.patch.object(toastwatch, "Center", side_effect=Off("denied")))
        t = toastwatch.Toasts(Hub("chat"))
        self.go(t)
        self.until(lambda: t.status()["why"])
        self.assertEqual({k: v for k, v in t.status().items() if k != "apps"}, {"on": True, "ok": False, "why": "denied"})

    def test_stamp(self):
        with mock.patch.object(toastwatch, "FILES", [__file__, __file__ + ".no"]):
            self.assertEqual([bool(x) for x in STAMP()], [True, False])


if __name__ == "__main__":
    unittest.main()
