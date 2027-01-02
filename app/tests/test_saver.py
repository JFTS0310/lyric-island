"""待機畫面：說好「碰了要輸入密碼」的，不管怎麼收起來都要先鎖住電腦。"""
import types
import unittest
from unittest import mock

import lyric_island
import winutil

Api = lyric_island.Api


class Guard(unittest.TestCase):
    def setUp(self):
        self.log, self.is_locked, self.saver = [], False, False
        api = self.api = Api.__new__(Api)
        api._full = api._guard = False
        api._host = types.SimpleNamespace(call=lambda f: types.SimpleNamespace(result=lambda s: self.log.append("大小")))
        api._win = types.SimpleNamespace(dark=False)
        api._refresh = lambda: None

        def lock():
            self.log.append("鎖")
            self.is_locked = True
            return True
        for name, fn in (("lock", lock), ("locked", lambda: self.is_locked or self.saver), ("secured", lambda: self.is_locked), ("display_needed", lambda: False)):
            p = mock.patch.object(winutil, name, fn)
            p.start()
            self.addCleanup(p.stop)

    def test_plain_never_locks(self):
        self.api.full(True)
        self.api.full(False)
        self.assertEqual(self.log, ["大小", "大小"])

    def test_page_reloaded(self):   # 網頁重新載入，一開始就叫 full(False)：先鎖，再打開
        self.api.full(True, True)
        self.api.full(False)
        self.assertEqual(self.log, ["大小", "鎖", "大小"])

    def test_locks_once(self):   # 網頁自己先叫 lock 的，打開時不再鎖一次（使用者可能已經解開了）
        self.api.full(True, True)
        self.assertTrue(self.api.lock())
        self.is_locked = False
        self.api.full(False)
        self.assertEqual(self.log, ["大小", "鎖", "大小"])

    def test_guard_later(self):   # 出現 5 秒後才說要鎖：視窗大小不用再動
        self.api.full(True)
        self.api.full(True, True)
        self.assertEqual(self.log, ["大小"])
        self.api._locked_first()
        self.assertEqual(self.log, ["大小", "鎖"])

    def test_already_locked(self):   # 已經按了 Win＋L
        self.api.full(True, True)
        self.is_locked = True
        self.assertEqual(self.api.screen(), {"need": False, "off": True, "locked": True})
        self.api.full(False)
        self.assertEqual(self.log, ["大小", "大小"])

    def test_screensaver_is_not_a_lock(self):
        self.api.full(True, True)
        self.saver = True
        self.assertEqual(self.api.screen(), {"need": False, "off": True, "locked": False})
        self.api.full(False)
        self.assertEqual(self.log, ["大小", "鎖", "大小"])

    def test_remote_is_not_locked(self):
        with mock.patch.object(winutil, "lock", lambda: False):
            self.api.full(True, True)
            self.assertFalse(self.api.lock())
            self.api.full(False)
        self.assertEqual(self.log, ["大小", "大小"])


class Lock(unittest.TestCase):
    def test_remote(self):   # 遠端桌面連進來：連問都不要問 Windows
        u = mock.Mock()
        u.LockWorkStation.return_value = 1
        with mock.patch.object(winutil, "user32", u):
            u.GetSystemMetrics.return_value = 1
            self.assertFalse(winutil.lock())
            u.LockWorkStation.assert_not_called()
            u.GetSystemMetrics.return_value = 0
            self.assertTrue(winutil.lock())
