"""updater.py：下載、核對、換檔。不連網，用暫存資料夾裡的假檔案。"""
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import updater  # noqa: E402

NEW = b"new exe " * 100000


def info(body=NEW, **k):
    return {"version": 9, "size": len(body), "sha256": hashlib.sha256(body).hexdigest(), **k}


class UpdaterTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.exe = os.path.join(self.dir.name, "LyricIsland (1).exe")
        with open(self.exe, "wb") as f:
            f.write(b"old")
        self.left = []
        self.up = updater.Updater(8, lambda: self.left.append(1), self.exe)

    def go(self, meta, body=NEW, check=0, runs=True):
        def opened(name, timeout=0):
            if name.endswith(".json"):
                return io.BytesIO(json.dumps(meta).encode())
            if isinstance(body, Exception):
                raise body
            return io.BytesIO(body)
        made = []

        def spawn(cmd, **k):
            made.append(cmd)
            p = mock.Mock(returncode=1)
            p.wait.return_value = check
            p.poll.return_value = None if runs else 1
            return p
        with mock.patch.object(updater, "_open", opened), mock.patch.object(updater, "spawn", spawn), \
                mock.patch.object(updater.time, "sleep"), self.assertLogs("update", "INFO") as _:
            updater.log.info("start")
            self.up._work()
        return made

    def content(self):
        with open(self.exe, "rb") as f:
            return f.read()

    def kept(self, kind):
        self.assertEqual((self.up.state()["st"], self.up.state()["err"]), ("err", kind))
        self.assertEqual(self.content(), b"old")
        self.assertEqual(os.listdir(self.dir.name), [os.path.basename(self.exe)])
        self.assertEqual(self.left, [])
        self.assertFalse(self.up._busy)

    def test_ok(self):
        made = self.go(info())
        self.assertEqual(self.content(), NEW)
        self.assertEqual([made[0][1:], self.left, self.up.state()["st"]], [["--check", "9"], [1], "go"])
        self.assertTrue(os.path.exists(self.up.old))
        self.assertTrue(self.up._remove(self.up.old))

    def test_cut_short(self):
        self.go(info(), NEW[:-5])
        self.kept("net")

    def test_changed(self):
        self.go(info(), NEW[:-1] + b"x")
        self.kept("net")

    def test_too_long(self):
        self.go(info(), NEW + b"x")
        self.kept("net")

    def test_offline(self):
        self.go(info(), OSError("down"))
        self.kept("net")

    def test_bad_info(self):
        for bad in ({"version": "9"}, {"sha256": "zz"}, {"size": 0}, {"size": 10 ** 12}):
            self.go(info(**bad))
            self.kept("net")

    def test_check_fails(self):
        self.go(info(), check=3)
        self.kept("bad")

    def test_new_one_dies(self):
        self.go(info(), runs=False)
        self.kept("bad")

    def test_new_one_deleted(self):   # 防毒把剛換上去的刪掉：舊的要回來
        real = updater.time.sleep
        with mock.patch.object(updater.Updater, "check"):
            meta = info()

            def spawn(cmd, **k):
                os.remove(self.exe)
                raise OSError("blocked")
            with mock.patch.object(updater, "_open", lambda n, timeout=0: io.BytesIO(json.dumps(meta).encode() if n.endswith(".json") else NEW)), \
                    mock.patch.object(updater, "spawn", spawn), mock.patch.object(updater.time, "sleep", lambda s: real(0)), self.assertLogs("update", "INFO"):
                self.up._work()
        self.kept("bad")

    def test_undo(self):
        os.replace(self.exe, self.up.old)
        with open(self.exe, "wb") as f:
            f.write(b"broken new")
        with mock.patch.object(updater, "spawn") as sp, mock.patch.object(updater.sys, "argv", ["x", "--portable", "--after", "1"]):
            self.assertTrue(self.up.undo())
            self.assertFalse(self.up.undo())   # 沒有舊的就不要動
        self.assertEqual((self.content(), sp.call_count), (b"old", 1))
        self.assertEqual(sp.call_args[0][0][:-1], [self.exe, "--portable", "--after"])

    def test_folder_locked(self):
        with mock.patch.object(updater.os, "replace", side_effect=PermissionError("no")):
            self.go(info())
        self.kept("folder")

    def test_same(self):
        self.assertEqual(self.go(info(version=8)), [])
        self.assertEqual((self.up.state()["st"], self.content(), self.up._busy), ("same", b"old", False))


if __name__ == "__main__":
    unittest.main()
