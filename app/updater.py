"""程式自己更新（設定視窗或島上按「更新」）：下載 → 核對 → 試開 → 換掉 → 開新的、自己結束。

只從 GitHub 上這個專案的 latest Release 抓，網址寫死在這裡，網頁不能指定。Release 裡的 LyricIsland.json 寫著版本、大小、sha256，
打包完才會更新（見 .github/workflows/build-exe.yml），所以看到新版時檔案一定已經在了。哪一步失敗都留著舊的繼續用。
"""
import ctypes
import hashlib
import http.client
import json
import logging
import os
import re
import ssl
import stat
import subprocess
import sys
import threading
import time
import urllib.request

import certifi

log = logging.getLogger("update")

BASE = "https://github.com/jfts0310/lyric-island/releases/download/latest/"
if os.environ.get("LYRIC_DATA"):   # 開發用：從自己電腦的伺服器抓
    BASE = os.environ.get("LYRIC_UPD") or BASE
FROZEN = getattr(sys, "frozen", False)


class Fail(Exception):
    """kind：net＝沒下載完整、folder＝資料夾不能寫、bad＝新的打不開。網頁照這個說明。"""

    def __init__(self, kind, why=""):
        super().__init__(f"{kind} {why}".strip())
        self.kind = kind


def _open(name, timeout=20):
    req = urllib.request.Request(BASE + name, headers={"User-Agent": "LyricIsland", "Cache-Control": "no-cache"})
    # Python 只認得 Windows 已經裝好的根憑證，乾淨的電腦不一定有 GitHub 用的那張：自己再帶一份
    ctx = ssl.create_default_context()
    ctx.load_verify_locations(certifi.where())
    return urllib.request.urlopen(req, timeout=timeout, context=ctx)


def read_info(raw):
    """LyricIsland.json 的內容；格式不對丟 ValueError。"""
    d = json.loads(raw)
    v, size, sha = d["version"], d["size"], str(d["sha256"]).lower()
    if type(v) is not int or type(size) is not int or not 1 <= size <= 400 * 2 ** 20 or not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise ValueError("bad info")
    return {"version": v, "size": size, "sha256": sha}


def latest():
    with _open("LyricIsland.json", 8) as r:
        return read_info(r.read(4096))


def download(info, path, progress):
    """存到 path，大小和 sha256 都要對。"""
    got, h = 0, hashlib.sha256()
    try:
        out = open(path, "wb")
    except OSError as e:
        raise Fail("folder", e) from e
    with out:
        try:
            r = _open("LyricIsland.exe", 30)
        except (OSError, http.client.HTTPException) as e:
            raise Fail("net", e) from e
        with r:
            while True:
                try:
                    part = r.read(1 << 18)
                except (OSError, ValueError, http.client.HTTPException) as e:
                    raise Fail("net", e) from e
                if not part:
                    break
                got += len(part)
                if got > info["size"]:
                    break
                h.update(part)
                try:
                    out.write(part)
                except OSError as e:
                    raise Fail("folder", e) from e
                progress(got / info["size"])
        out.flush()
        os.fsync(out.fileno())   # 真的寫進硬碟才換，不然剛換好就停電會剩一個壞的 exe
    if got != info["size"] or h.hexdigest() != info["sha256"]:
        raise Fail("net", f"size {got}/{info['size']}")


def move(a, b, seconds=10):
    """改名。剛寫好、剛跑過的 exe 常被防毒鎖住幾秒，等一下再試。"""
    for i in range(seconds * 2):
        try:
            return os.replace(a, b)
        except FileNotFoundError:
            raise
        except OSError:
            if i == seconds * 2 - 1:
                raise
            time.sleep(.5)


def back(exe, new, old):
    """換回舊的。新的可能已經被防毒刪掉或鎖住，不管怎樣舊的都要回到原本的位置。"""
    try:
        move(exe, new, 3)
    except OSError as e:
        log.warning("new exe: %s", e)
    move(old, exe, 60)


def swap(exe, new, old):
    """正在跑的 exe 不能覆蓋但可以改名：舊的改名讓開，新的換上來。換不成就改回去。"""
    try:
        move(exe, old)
    except OSError as e:
        raise Fail("folder", e) from e
    try:
        move(new, exe)
    except OSError as e:
        move(old, exe, 60)
        raise Fail("folder", e) from e


def outer_pid():
    """要等哪個程序結束：單一檔的 exe 外面還有一層負責解壓縮和清暫存的，等它整個結束才算完。"""
    return os.getppid() if FROZEN else os.getpid()


def spawn(cmd, **kw):
    # 打包過的程式會把自己的解壓縮位置傳給子程序，不清掉的話新的會去用舊的檔案
    env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    mei = getattr(sys, "_MEIPASS", None)
    if mei:
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    try:
        return subprocess.Popen(cmd, env=env, close_fds=True, **kw)
    finally:
        if mei:
            ctypes.windll.kernel32.SetDllDirectoryW(mei)


def again_cmd(exe=None):
    me = [exe or sys.executable] if exe or FROZEN else [sys.executable, os.path.abspath(sys.argv[0])]
    return me + [a for a in sys.argv[1:] if a in ("--local", "--portable")] + ["--after", str(outer_pid())]


class Updater:
    def __init__(self, now, leave, exe=None):
        self.now, self._leave = now, leave
        self.exe = exe or (sys.executable if FROZEN else "")
        stem = os.path.splitext(self.exe)[0]
        self.new, self.old = stem + ".new.exe", stem + ".old"
        self._lock, self._busy = threading.Lock(), False
        self._st = {"st": "", "pct": 0, "err": ""}

    def state(self):
        return dict(self._st)

    def _say(self, st, pct=0, err=""):
        self._st = {"st": st, "pct": pct, "err": err}

    def start(self):
        with self._lock:
            if self._busy:
                return
            self._busy = True
            self._say("get")
        threading.Thread(target=self._work, name="update", daemon=True).start()

    def _work(self):
        try:
            self.run()
        except Fail as e:
            log.warning("update failed: %s", e)
            self._say("err", err=e.kind)
        except Exception:  # noqa: BLE001
            log.exception("update failed")
            self._say("err", err="bad")
        else:
            return   # 正在換過去，不要再按一次
        self._remove(self.new)
        self._busy = False

    def run(self):
        if not self.exe:
            raise Fail("folder", "not packaged")
        try:
            info = latest()
        except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException) as e:
            raise Fail("net", e) from e
        if info["version"] <= self.now:
            self._say("same")
            self._busy = False
            return
        log.info("update %s -> %s", self.now, info["version"])
        try:
            download(info, self.new, lambda f: self._say("get", int(f * 100)))
        except OSError as e:   # 磁碟滿：有時到關檔才說
            raise Fail("folder", e) from e
        self._say("check")
        self.check(info["version"])
        self._remove(self.old)
        swap(self.exe, self.new, self.old)
        try:
            p = spawn(again_cmd(), cwd=os.path.dirname(self.exe))
            for _ in range(16):   # 解壓縮加載入約 4 秒，看久一點才知道真的跑起來了；新的會等這邊結束，最多 30 秒
                time.sleep(.5)
                if p.poll() is not None:
                    raise OSError(f"exit {p.returncode}")
        except OSError as e:   # 被防毒擋下來之類的：換回舊的
            back(self.exe, self.new, self.old)
            raise Fail("bad", e) from e
        self._say("go")
        time.sleep(.6)   # 讓網頁來得及顯示「正在重開」
        self._leave()

    def check(self, version):
        """先讓新的自己開一次（不顯示視窗），開得起來、版本也對才換。"""
        try:
            p = spawn([self.new, "--check", str(version)])
            code = p.wait(90)
        except OSError as e:
            raise Fail("bad", e) from e
        except subprocess.TimeoutExpired as e:   # 卡住了：連裡面那層一起收掉，不然檔案一直被占住，下次也換不了
            subprocess.run([os.path.expandvars(r"%SystemRoot%\System32\taskkill.exe"), "/PID", str(p.pid), "/T", "/F"], creationflags=0x08000000, capture_output=True)
            raise Fail("bad", e) from e
        if code != 0:
            raise Fail("bad", f"check exit {code}")

    def undo(self):
        """剛換好就當掉：把舊的換回來、打開它。沒有舊的回 False。"""
        if not self.exe or not os.path.exists(self.old):
            return False
        back(self.exe, self.new, self.old)
        spawn(again_cmd(self.exe), cwd=os.path.dirname(self.exe))
        return True

    @staticmethod
    def _remove(path):
        try:
            os.remove(path)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            try:
                os.chmod(path, stat.S_IWRITE)   # 使用者把 exe 設成唯讀過
                os.remove(path)
                return True
            except OSError:
                return False

    def clean(self):
        """換好之後把舊的刪掉。先等 20 秒：新的要是一開就當掉，還能換回舊的（見 undo）。"""
        def work():
            time.sleep(20)
            for _ in range(20):
                if all([self._remove(self.old), self._remove(self.new)]):
                    return
                time.sleep(3)
        if self.exe:
            threading.Thread(target=work, name="clean", daemon=True).start()
