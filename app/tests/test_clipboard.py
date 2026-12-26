import ctypes
import types
import unittest
from unittest import mock

import winutil


class Fn:
    """假的 Windows 函式：可以設 argtypes，叫的時候照給的做。"""

    def __init__(self, run):
        self.run = run

    def __call__(self, *a):
        return self.run(*a)


class Clipboard(unittest.TestCase):
    """放進去的字要完整；剪貼簿全部是假的，不碰真的。"""

    def fake(self, opened=1):
        log = []

        def put(fmt, h):
            log.append((fmt, ctypes.wstring_at(winutil.kernel32.GlobalLock(h))))
            winutil.kernel32.GlobalUnlock(h)
            winutil.kernel32.GlobalFree(h)
            return h
        return log, types.SimpleNamespace(
            OpenClipboard=Fn(lambda w: opened), EmptyClipboard=Fn(lambda: log.append("清空")),
            CloseClipboard=Fn(lambda: log.append("關")), SetClipboardData=Fn(put))

    def test_text(self):
        log, u = self.fake()
        with mock.patch.object(winutil, "user32", u):
            self.assertTrue(winutil.set_clipboard_text("測試歌（Live）🎵 測試歌手"))
        self.assertEqual(log, ["清空", (13, "測試歌（Live）🎵 測試歌手"), "關"])

    def test_busy(self):
        log, u = self.fake(opened=0)
        with mock.patch.object(winutil, "user32", u), mock.patch.object(winutil.time, "sleep"):
            self.assertFalse(winutil.set_clipboard_text("x"))
        self.assertEqual(log, [])


if __name__ == "__main__":
    unittest.main()
