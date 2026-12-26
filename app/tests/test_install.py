"""install.py：裝進電腦、換新版、移除。全部在暫存資料夾裡做，登錄檔用另外的名字，不碰真的開始功能表和開機啟動。"""
import os
import sys
import tempfile
import unittest
import uuid
import winreg
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import install  # noqa: E402
import updater  # noqa: E402


class InstallTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        self.home = os.path.join(d.name, "Programs", "LyricIsland")
        self.exe = os.path.join(self.home, "LyricIsland.exe")
        self.key = r"Software\LyricIsland-unittest-" + uuid.uuid4().hex[:8]
        self.menu = os.path.join(d.name, "開始功能表")
        self.auto, self.ran = [], []
        for k, v in (("DIR", self.home), ("EXE", self.exe), ("KEY", self.key), ("MENU", self.menu), ("TEST", None), ("FROZEN", True)):
            self.patch(install, k, v)
        self.patch(install.winutil, "set_autostart", lambda on, name="LyricIsland", exe=None: self.auto.append((on, exe)))
        self.patch(install.winutil, "autostart_enabled", lambda name="LyricIsland": True)
        self.patch(updater, "spawn", lambda cmd, **k: self.ran.append(cmd))
        self.patch(updater.Updater, "check", lambda up, v: None)
        self.patch(install.subprocess, "Popen", mock.Mock())
        self.addCleanup(self.drop_key)
        self.down = self.file("下載/LyricIsland (1).exe", b"version 14")
        self.patch(install.sys, "executable", self.down)
        logs = self.assertLogs("install", "INFO")
        logs.__enter__()
        install.log.info("start")
        self.addCleanup(logs.__exit__, None, None, None)

    def patch(self, o, k, v):
        p = mock.patch.object(o, k, v)
        p.start()
        self.addCleanup(p.stop)

    def drop_key(self):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, self.key)
        except OSError:
            pass

    def file(self, name, body=b"x"):
        p = os.path.join(self.dir, *name.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(body)
        return p

    def body(self, p):
        with open(p, "rb") as f:
            return f.read()

    def value(self, n):
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.key) as k:
            return winreg.QueryValueEx(k, n)[0]

    def run_as(self, p):
        self.patch(install.sys, "executable", p)

    def test_first_time(self):
        """第一次用的人打開下載的檔：裝好、換成裝好的那份，下載的檔留著。"""
        self.assertTrue(install.at_start(14, True))
        self.assertEqual(self.body(self.exe), b"version 14")
        self.assertTrue(os.path.exists(self.down))
        self.assertEqual(os.listdir(self.home), ["LyricIsland.exe"])
        self.assertEqual(os.listdir(self.menu), ["歌詞靈動島.lnk"])
        with open(os.path.join(self.menu, "歌詞靈動島.lnk"), "rb") as f:
            self.assertIn(self.exe.encode("utf-16-le"), f.read())
        self.assertEqual([self.value("DisplayName"), self.value("DisplayVersion"), self.value("UninstallString")], ["歌詞靈動島", "14", f'"{self.exe}" --uninstall'])
        self.assertEqual(self.auto, [(True, self.exe)])   # 開機啟動改成裝好的那份
        self.assertEqual(self.ran, [[self.exe, "--moved", "--after", str(updater.outer_pid())]])
        self.assertEqual(install.installed(), 14)

    def test_in_use_is_asked_first(self):
        """已經在用的人（不是第一次）：不自己裝，留在原地。"""
        self.assertFalse(install.at_start(14, False))
        self.assertFalse(os.path.exists(self.home))
        self.assertEqual([self.ran, self.auto, install.installed()], [[], [], 0])

    def test_opening_the_download_again(self):
        """裝好之後又打開下載的那個：換成裝好的那份，不重裝。"""
        install.put(14)
        before = os.stat(self.exe).st_mtime_ns
        self.ran.clear()
        self.assertTrue(install.at_start(14, False))
        self.assertEqual([os.stat(self.exe).st_mtime_ns, len(self.ran)], [before, 1])
        self.assertTrue(install.at_start(13, False))   # 比裝好的還舊也一樣
        self.assertEqual(self.body(self.exe), b"version 14")

    def test_no_endless_handing_over(self):
        """換過來了卻認不出自己是裝好的那份：照樣用，不要又打開一個。"""
        install.put(14)
        self.ran.clear()
        self.patch(install.sys, "argv", ["x", "--moved", "--after", "1"])
        self.assertFalse(install.at_start(14, True))
        self.assertEqual(self.ran, [])

    def test_newer_download_replaces(self):
        install.put(14)
        os.remove(os.path.join(self.menu, "歌詞靈動島.lnk"))
        self.run_as(self.file("下載/LyricIsland (2).exe", b"version 15"))
        self.assertTrue(install.at_start(15, False))
        self.assertEqual([self.body(self.exe), install.installed()], [b"version 15", 15])
        self.assertEqual(self.body(os.path.join(self.home, "LyricIsland.old")), b"version 14")   # 新的一開就當掉時換得回來
        self.assertEqual(os.listdir(self.menu), [])   # 使用者自己刪掉的捷徑不要又放回去

    def test_after_own_update(self):
        """裝好的那份自己更新過：版本號跟著改，照常打開。"""
        install.put(14)
        self.ran.clear()
        self.run_as(self.exe)
        self.assertFalse(install.at_start(15, True))
        self.assertEqual([install.installed(), self.ran], [15, []])

    def test_will_not_start(self):
        """裝進去的打不開（被擋、壞掉）：什麼都不留，在原地用。"""
        self.patch(updater.Updater, "check", mock.Mock(side_effect=updater.Fail("bad", "blocked")))
        self.assertFalse(install.at_start(14, True))
        self.assertEqual([os.listdir(self.home), self.ran, install.installed()], [[], [], 0])

    def test_folder_not_writable(self):
        self.file("Programs", b"a file is in the way")
        self.assertFalse(install.at_start(14, True))
        with self.assertRaises(updater.Fail) as c:
            install.put(14)
        self.assertEqual(c.exception.kind, "folder")

    def test_failed_upgrade_keeps_old(self):
        install.put(14)
        self.run_as(self.file("下載/new.exe", b"version 15"))
        self.patch(updater.Updater, "check", mock.Mock(side_effect=updater.Fail("bad")))
        self.assertFalse(install.at_start(15, False))
        self.assertEqual([self.body(self.exe), install.installed(), os.listdir(self.home)], [b"version 14", 14, ["LyricIsland.exe"]])

    def test_exe_gone(self):
        """程式被自己刪掉、登記還在：當作沒裝。"""
        install.put(14)
        os.remove(self.exe)
        self.assertEqual(install.installed(), 0)

    def data(self):
        for n in ("config.json", "gcal.txt", "gcal_cache.json", "agenda.json", "gcal_poke", "fonts/a.woff2", "webview2/EBWebView/x", "使用者自己放的.txt"):
            self.file("AppData/" + n)
        return os.path.join(self.dir, "AppData")

    def test_uninstall_keeps_data(self):
        install.put(14)
        self.run_as(self.exe)
        d, stopped = self.data(), []
        self.assertTrue(install.uninstall(d, lambda zh, en: zh, lambda: stopped.append(1) or True, quiet=True))
        self.assertEqual([stopped, os.path.exists(self.home), os.listdir(self.menu), install.installed()], [[1], False, [], 0])
        self.assertEqual(sorted(os.listdir(d)), ["agenda.json", "config.json", "fonts", "gcal.txt", "gcal_cache.json", "gcal_poke", "webview2", "使用者自己放的.txt"])
        self.assertEqual(self.auto[-1], (False, None))
        with self.assertRaises(OSError):
            self.value("DisplayName")
        tmp = os.path.join(tempfile.gettempdir(), f"LyricIsland-{os.getpid()}.exe")   # 正在跑的那個搬到暫存，等結束再刪
        self.assertIn(tmp, install.subprocess.Popen.call_args[0][0])
        os.remove(tmp)

    def test_uninstall_temp_on_other_drive(self):
        """暫存資料夾在別的磁碟，搬不過去：留在原地，等這個程式結束再刪。"""
        install.put(14)
        self.run_as(self.exe)
        with mock.patch.object(install.os, "replace", side_effect=OSError(18, "cross-device")):
            install.remove()
        cmd = install.subprocess.Popen.call_args[0][0]
        self.assertIn(f'del /f /q "{self.exe}"', cmd)
        self.assertIn(f'rd "{self.home}"', cmd)
        self.assertEqual(install.installed(), 0)

    def test_uninstall_with_data(self):
        """選「是」：只刪程式自己寫的，別的檔案留著。"""
        install.put(14)
        d = self.data()
        with mock.patch.object(install.winutil, "ask", return_value=True), mock.patch.object(install.logging, "shutdown"), mock.patch.object(install.logging, "disable"):
            self.assertTrue(install.uninstall(d, lambda zh, en: zh, lambda: True))
        self.assertEqual(os.listdir(d), ["使用者自己放的.txt"])

    def test_uninstall_cancel_or_busy(self):
        install.put(14)
        with mock.patch.object(install.winutil, "ask", return_value=None):
            self.assertFalse(install.uninstall(None, lambda zh, en: zh, lambda: True))
        with mock.patch.object(install.winutil, "ask", return_value=False), mock.patch.object(install.winutil, "message_box") as box:
            self.assertFalse(install.uninstall(None, lambda zh, en: zh, lambda: False))
        self.assertTrue(box.called)
        self.assertEqual(install.installed(), 14)


if __name__ == "__main__":
    unittest.main()
