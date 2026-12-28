"""換一台電腦：設定視窗要整個在螢幕裡、設定檔寫不進去不要當掉、根憑證不全也連得到、舊的 WebView2 還沒關完要等。"""
import ctypes
import json
import os
import ssl
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

import winutil


class KeepInside(unittest.TestCase):
    """winutil.inside：視窗 (x, y, 寬, 高) 在工作區裡該放哪。"""

    def check(self, win, area):
        x, y, w, h = winutil.inside(win, area)
        self.assertTrue(area[0] <= x and area[1] <= y and x + w <= area[2] and y + h <= area[3], (win, area, (x, y, w, h)))
        return x, y, w, h

    def test_full_hd_150(self):   # 筆電最常見：1920x1080、150%，Windows 每次往右下排
        for i in range(1, 8):
            self.assertEqual(self.check((38 * i, 38 * i, 1260, 960), (0, 0, 1920, 1008))[2:], (1260, 960))

    def test_small_laptop(self):
        for i in range(1, 8):
            self.check((26 * i, 26 * i, 840, 640), (0, 0, 1366, 720))

    def test_too_big_is_shrunk(self):   # 1920x1080、200%：1680x1280 比螢幕高
        self.assertEqual(self.check((52, 52, 1680, 1280), (0, 0, 1920, 984)), (52, 0, 1680, 984))

    def test_other_screen_and_side_taskbar(self):
        self.check((-1700, 700, 1260, 960), (-1920, 0, 0, 1008))
        self.check((0, 0, 1260, 960), (90, 0, 1920, 1080))

    def test_fits_stays(self):
        self.assertEqual(winutil.inside((300, 100, 840, 640), (0, 0, 1920, 1032)), (300, 100, 840, 640))


class Boot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        with mock.patch.dict(os.environ, {"LYRIC_DATA": cls.dir.name}):
            sys.modules.pop("lyric_island", None)
            import lyric_island
        cls.app = lyric_island

    def test_save_cfg_failure_keeps_old(self):
        self.app.cfg["glass"] = False
        self.app.save_cfg()
        with mock.patch.object(self.app.json, "dump", side_effect=OSError(28, "No space left")):
            self.app.save_cfg()   # 磁碟滿了：不丟例外
        with open(self.app.CFG_PATH, encoding="utf-8") as f:
            self.assertFalse(json.load(f)["glass"])   # 舊的還在，沒有被清空

    def test_save_cfg_one_at_a_time(self):
        """兩條執行緒同時存設定：寫進同一個暫存檔會混在一起，要一個一個來。"""
        busy, most = [], []

        def dump(*a, **k):
            busy.append(1)
            most.append(len(busy))
            time.sleep(.05)
            busy.pop()
        with mock.patch.object(self.app.json, "dump", dump):
            ts = [threading.Thread(target=self.app.save_cfg) for _ in range(3)]
            [t.start() for t in ts]
            [t.join() for t in ts]
        self.app.save_cfg()
        self.assertEqual(most, [1, 1, 1])

    def test_https_has_own_roots(self):
        """Windows 裡沒有網站用的根憑證（乾淨的電腦）：每個連線都帶自己的一份。"""
        with mock.patch.object(ssl.SSLContext, "load_default_certs", lambda *a: None):
            names = {dict(x[0] for x in c["subject"]).get("commonName") for c in ssl._create_default_https_context().get_ca_certs()}
        self.assertTrue({"ISRG Root X1", "GTS Root R1"} <= names)


class OldBrowser(unittest.TestCase):
    def test_waits_until_old_one_is_gone(self):
        import wvhost
        n = []

        def create(_):
            n.append(1)
            return len(n)

        def wait(task):
            if task < 3:
                raise RuntimeError("HRESULT: 0x8007139F")
            return "ctrl"
        host = types.SimpleNamespace(env=types.SimpleNamespace(CreateCoreWebView2ControllerAsync=create), wait=wait)
        with mock.patch.object(wvhost.time, "sleep"):
            self.assertEqual(wvhost.Host.controller(host, 1), "ctrl")
            host.wait = mock.Mock(side_effect=RuntimeError("別的錯"))
            self.assertRaises(RuntimeError, wvhost.Host.controller, host, 1)
            host.wait.assert_called_once()


class OtherScreen(unittest.TestCase):
    def test_settings_uses_the_rect_from_windows(self):
        """設定視窗拖到縮放不同的螢幕：放在 Windows 給的位置，不自己算（不然在交界會來回跳）。"""
        import wvhost
        r, put = wvhost.wt.RECT(1900, 40, 2740, 680), []
        win = types.SimpleNamespace(size=(840, 640), hwnd=1, overlay=False, _rescale=lambda: put.append("rescale"), _on_screen=None)
        with mock.patch.object(wvhost, "user32", types.SimpleNamespace(SetWindowPos=lambda h, a, *v: put.append(v[:4]))):
            self.assertEqual(wvhost.Window.on_message(win, wvhost.WM_DPICHANGED, 0, ctypes.addressof(r)), 0)
        self.assertEqual(put, [(1900, 40, 840, 640), "rescale"])

    def test_title_bar_follows_windows(self):
        """使用者在 Windows 換深淺色：設定視窗的標題列跟著換，島不用。"""
        import wvhost
        with mock.patch.object(wvhost.winutil, "paint_title") as paint:
            for overlay in (False, True):
                wvhost.Window.on_message(types.SimpleNamespace(overlay=overlay, hwnd=7, ctrl=None, _on_screen=None), wvhost.WM_SETTINGCHANGE, 0, 0)
        paint.assert_called_once_with(7, *wvhost.PAGE_BG)


if __name__ == "__main__":
    unittest.main()
