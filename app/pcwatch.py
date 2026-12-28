"""電腦上的事：開會（在用麥克風、鏡頭）、專注和勿擾、藍牙耳機、下載完成。給 link.py 的 Hub 用，打開那個開關才載入。

能等 Windows 通知的都用等的，沒事時不佔 CPU。跟 Windows 打交道的包成小函式，測試時換掉。
"""
import ctypes
import logging
import os
import re
import struct
import sys
import threading
import time
import uuid
import winreg
from ctypes import POINTER, byref, c_void_p, wintypes as wt

import volume
from link import clean

log = logging.getLogger("pc")

_k32, _adv, _cm = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("advapi32"), ctypes.WinDLL("cfgmgr32")
_ole, _sh, _ver = ctypes.WinDLL("ole32"), ctypes.WinDLL("shell32"), ctypes.WinDLL("version")
for _f, _res, *_args in (
        (_k32.CreateEventW, wt.HANDLE, c_void_p, wt.BOOL, wt.BOOL, wt.LPCWSTR),
        (_k32.SetEvent, wt.BOOL, wt.HANDLE),
        (_k32.CloseHandle, wt.BOOL, wt.HANDLE),
        (_k32.WaitForSingleObject, wt.DWORD, wt.HANDLE, wt.DWORD),
        (_k32.WaitForMultipleObjects, wt.DWORD, wt.DWORD, c_void_p, wt.BOOL, wt.DWORD),
        (_k32.CreateToolhelp32Snapshot, wt.HANDLE, wt.DWORD, wt.DWORD),
        (_k32.Process32FirstW, wt.BOOL, wt.HANDLE, c_void_p),
        (_k32.Process32NextW, wt.BOOL, wt.HANDLE, c_void_p),
        (_k32.OpenProcess, wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD),
        (_k32.GetProcessTimes, wt.BOOL, wt.HANDLE, c_void_p, c_void_p, c_void_p, c_void_p),
        (_k32.QueryFullProcessImageNameW, wt.BOOL, wt.HANDLE, wt.DWORD, wt.LPWSTR, POINTER(wt.DWORD)),
        (_k32.GetPackageFamilyName, wt.LONG, wt.HANDLE, POINTER(wt.UINT), wt.LPWSTR),
        (_k32.CreateFileW, wt.HANDLE, wt.LPCWSTR, wt.DWORD, wt.DWORD, c_void_p, wt.DWORD, wt.DWORD, wt.HANDLE),
        (_k32.ReadDirectoryChangesW, wt.BOOL, wt.HANDLE, c_void_p, wt.DWORD, wt.BOOL, wt.DWORD, c_void_p, c_void_p, c_void_p),
        (_k32.GetOverlappedResult, wt.BOOL, wt.HANDLE, c_void_p, POINTER(wt.DWORD), wt.BOOL),
        (_k32.CancelIoEx, wt.BOOL, wt.HANDLE, c_void_p),
        (_adv.RegNotifyChangeKeyValue, wt.LONG, wt.HANDLE, wt.BOOL, wt.DWORD, wt.HANDLE, wt.BOOL),
        (_ver.GetFileVersionInfoSizeW, wt.DWORD, wt.LPCWSTR, c_void_p),
        (_ver.GetFileVersionInfoW, wt.BOOL, wt.LPCWSTR, wt.DWORD, wt.DWORD, c_void_p),
        (_ver.VerQueryValueW, wt.BOOL, c_void_p, wt.LPCWSTR, c_void_p, POINTER(wt.UINT)),
        (_ole.CoTaskMemFree, None, c_void_p),
        (_sh.SHGetKnownFolderPath, wt.LONG, c_void_p, wt.DWORD, wt.HANDLE, c_void_p),
        (_sh.ILCreateFromPathW, c_void_p, wt.LPCWSTR),
        (_sh.ILFree, None, c_void_p),
        (_sh.SHOpenFolderAndSelectItems, wt.LONG, c_void_p, wt.UINT, c_void_p, wt.DWORD),
        (_cm.DevGetObjects, wt.LONG, wt.ULONG, wt.ULONG, wt.ULONG, c_void_p, wt.ULONG, c_void_p, POINTER(wt.ULONG), c_void_p),
        (_cm.DevFreeObjects, None, wt.ULONG, c_void_p),
        (_cm.CM_Unregister_Notification, wt.DWORD, c_void_p)):
    _f.restype, _f.argtypes = _res, _args

TOO_LONG = 6 * 3600   # 麥克風一直占著、勿擾一直開著：超過這麼久就不再讓島安靜


# ---------- 共用（claudewatch.py 也用） ----------
class Handle:
    """Windows 的控制代碼，沒人用了自己關掉。"""

    def __init__(self, h):
        self.h = None if h == wt.HANDLE(-1).value else h
        if not self.h:
            raise ctypes.WinError(ctypes.get_last_error())

    def on(self):
        """事件：有人 set 了；程序：結束了。"""
        return _k32.WaitForSingleObject(self.h, 0) == 0

    def __del__(self):
        if self.h:
            _k32.CloseHandle(self.h)


class Event(Handle):
    """Windows 的事件，才能跟登錄檔、資料夾的變動一起等。stay：亮了就一直亮著，不然等到的人會順手關掉。"""

    def __init__(self, stay=False):
        super().__init__(_k32.CreateEventW(None, stay, False, None))

    def set(self):
        _k32.SetEvent(self.h)


def wait(things, sec=None):
    """等其中一個亮起來，回傳第幾個；時間到了回 None。"""
    hs = (wt.HANDLE * len(things))(*(x.h for x in things))
    r = _k32.WaitForMultipleObjects(len(hs), hs, False, 0xFFFFFFFF if sec is None else max(0, int(sec * 1000) + 1))
    if r == 0xFFFFFFFF:
        raise ctypes.WinError(ctypes.get_last_error())
    return r if r < len(hs) else None


class Off(Exception):
    """這台電腦沒有（none）、太舊（old）：不是出錯，隔久一點再看。"""


class Source:
    """一個來源一條執行緒：_run(stop) 一直做到 stop 亮。出錯同樣的話只記一次，隔一陣子再試。"""
    key, again = "", 600   # again：這台電腦沒有的話，幾秒後再看

    def __init__(self, hub):
        self.hub, self._stop, self._why, self._lock = hub, None, "", threading.Lock()

    def start(self):
        with self._lock:
            if self._stop is None:
                self._stop, self._why = Event(True), ""
                threading.Thread(target=self._loop, args=(self._stop,), name=self.key, daemon=True).start()

    def stop(self):
        with self._lock:
            stop, self._stop = self._stop, None
        if stop:
            stop.set()

    def status(self):
        return {"on": self._stop is not None, "ok": not self._why, "why": self._why}

    def open(self, item_id):
        return False

    def _loop(self, stop):
        said = None
        while not stop.on():
            try:
                self._run(stop)
                continue
            except Off as e:
                why, sec = str(e), self.again
            except Exception as e:  # noqa: BLE001
                why, sec = "error", 60
                if repr(e) != said:
                    said = repr(e)
                    log.warning("%s: %s", self.key, said)
            if why != self._why and not stop.on():
                self._why = why
                self._clear()
            wait([stop], sec)
        with self._lock:   # 關掉馬上又打開的，不要把新的清掉
            if self._stop is None:
                self._clear()

    def _clear(self):
        self.hub.drop_src(self.key)


class _PE(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("pid", wt.DWORD), ("heap", ctypes.c_size_t), ("module", wt.DWORD),
                ("threads", wt.DWORD), ("parent", wt.DWORD), ("pri", wt.LONG), ("flags", wt.DWORD), ("exe", wt.WCHAR * 260)]


def procs():
    """現在的程序 {編號: (父程序, 檔名)}。一次約 8 ms，不要一直叫。"""
    snap, e, out = Handle(_k32.CreateToolhelp32Snapshot(2, 0)), _PE(ctypes.sizeof(_PE)), {}
    ok = _k32.Process32FirstW(snap.h, byref(e))
    while ok:
        out[e.pid] = e.parent, e.exe
        ok = _k32.Process32NextW(snap.h, byref(e))
    return out


def born(p):
    """程序什麼時候開的（FILETIME：1601 年起，100 奈秒一格；登錄檔裡的時間也是）。"""
    t = (ctypes.c_ulonglong * 4)()
    return t[0] if _k32.GetProcessTimes(p.h, byref(t, 0), byref(t, 8), byref(t, 16), byref(t, 24)) else 0


# ---------- 開會 ----------
STORE = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore"   # Windows 記誰在用麥克風、鏡頭，沒有正式文件
START, END, LATE = 3, 5, 30   # 連續用幾秒才算開會、停幾秒才算結束；開了 2 分鐘以上的停久一點才算（LATE）
EAR, EAR_ON = 5, 2   # 幾秒問一次聲音服務誰在錄音（一次約 1 ms）；有人在錄的時候勤一點，才知道什麼時候停
NAMES = {"zoom.exe": "Zoom", "ms-teams.exe": "Teams", "teams.exe": "Teams", "chrome.exe": "Chrome", "msedge.exe": "Edge", "firefox.exe": "Firefox",
         "discord.exe": "Discord", "line.exe": "LINE", "linecall.exe": "LINE", "ciscocollabhost.exe": "Webex", "webexhost.exe": "Webex", "atmgr.exe": "Webex"}
# 不算開會：錄音錄影、語音輸入（Claude Code 也有）、虛擬聲卡和降噪、我們自己
IGNORE = {"obs64.exe", "obs32.exe", "streamlabs obs.exe", "bdcam.exe", "camtasiastudio.exe", "camrecorder.exe", "sharex.exe", "medal.exe", "ffmpeg.exe",
          "nvidia share.exe", "nvidia overlay.exe", "nvcontainer.exe", "audacity.exe", "reaper.exe",
          "voiceaccess.exe", "wispr flow.exe", "typeless.exe", "claude.exe",
          "voicemeeter.exe", "voicemeeterpro.exe", "voicemeeter8.exe", "voicemeeter8x64.exe", "nvidia broadcast.exe", "nvidia broadcast ui.exe",
          "krisp.exe", "steelseriessonar.exe", os.path.basename(sys.executable).lower()}
# 商店的程式看套件名稱。第一個是 Windows 設定（音效那頁會試麥克風），最後一個是 Win+H 語音輸入
IGNORE_STORE = ("windows.immersivecontrolpanel", "microsoft.windowssoundrecorder", "microsoft.windowscamera", "microsoft.screensketch",
                "microsoft.xboxgam", "microsoft.copilot", "microsoftwindows.client.")
WINDOWS = os.path.expandvars("%SystemRoot%\\").lower()   # Windows 自己的（語音輸入、即時輔助字幕、音效設定的音量計）都不算，遠端桌面除外


def using():
    """登錄檔說正在用的：[(mic 或 cam, 程式, 是不是商店的, 開始的時間)]。一般程式是完整路徑，斜線換成 #。"""
    out = []
    for use, cap in (("cam", "webcam"), ("mic", "microphone")):
        for sub in ("", r"\NonPackaged"):
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, f"{STORE}\\{cap}{sub}") as k:
                    for name in [winreg.EnumKey(k, i) for i in range(winreg.QueryInfoKey(k)[0])]:
                        with winreg.OpenKey(k, name) as app:
                            try:
                                start, stop = (winreg.QueryValueEx(app, "LastUsedTime" + x)[0] for x in ("Start", "Stop"))
                            except OSError:   # 沒用過
                                continue
                        if start and not stop:
                            out.append((use, name, not sub, start))
            except OSError:
                pass
    return out


WEBVIEW = "msedgewebview2.exe"


def family(p):
    """商店的程式的套件名稱，一般程式是空的。"""
    buf = ctypes.create_unicode_buffer(256)
    return "" if _k32.GetPackageFamilyName(p.h, byref(wt.UINT(256)), buf) else buf.value


def host(pid, every):
    """錄音的程序算在哪個程式：(套件名稱或檔名, 是不是商店的)。WebView2 是別的程式的一部分（新版 Teams），往上找。"""
    exe, me = "", pid
    for _ in range(8):
        if pid not in every:
            break
        me, (pid, exe) = pid, every[pid]
        if exe.lower() != WEBVIEW:
            break
    h = _k32.OpenProcess(0x1000, False, me)
    fam = family(Handle(h)) if h else ""
    return fam or exe, bool(fam)


def owner(name, store, start):
    """正在用的那個程序（Handle，多 exe、path），結束時會亮。當機、斷電會留下假的「使用中」，
    所以要真的在跑、而且比 start 早開的才算（重開機後又打開同一個程式的不算）；沒有回 None。"""
    best = None
    for pid, (_, exe) in procs().items():
        if not store and exe.lower() != name.split("#")[-1].lower():
            continue
        h = _k32.OpenProcess(0x101000, False, pid)   # 等它結束、問它的名稱
        if not h:
            continue
        p, buf, n = Handle(h), ctypes.create_unicode_buffer(1024), wt.DWORD(1024)
        if store and family(p) != name:
            continue
        p.t, p.exe, p.path = born(p), exe, buf.value if _k32.QueryFullProcessImageNameW(h, 0, buf, byref(n)) else exe
        if store and p.path.lower().startswith(WINDOWS):   # Windows 幫它開的（RuntimeBroker）也掛著它的套件名稱，有時還比較早開
            continue
        if 0 < p.t <= start and (best is None or p.t < best.t):   # 同一個程式好幾個程序：最早開的是主程式
            best = p
    return best


def describe(path):
    """exe 檔案說明裡的名稱，沒有就用檔名。"""
    name, p, size = os.path.splitext(os.path.basename(path))[0], c_void_p(), wt.UINT()
    n = _ver.GetFileVersionInfoSizeW(path, None)
    buf = ctypes.create_string_buffer(n or 1)
    if n and _ver.GetFileVersionInfoW(path, 0, n, buf) and _ver.VerQueryValueW(buf, r"\VarFileInfo\Translation", byref(p), byref(size)) and size.value >= 4:
        lang = "%04x%04x" % struct.unpack("<HH", ctypes.string_at(p, 4))
        if _ver.VerQueryValueW(buf, rf"\StringFileInfo\{lang}\FileDescription", byref(p), byref(size)) and size.value:
            name = ctypes.wstring_at(p).strip() or name
    return clean(name, 60)


class Users:
    """現在誰在用麥克風、鏡頭（不算的先去掉）。"""

    def __init__(self):
        self.known = {}   # (程式, 開始的時間) → 程序；None 是假的「使用中」，不用每次重找
        self.heard = {}   # 聲音服務說在錄音的 {程序編號: (程式, 是不是商店的, 第一次看到的時間)}
        self.web = {}     # 其中是 WebView2 在錄的，登錄檔寫的是 msedgewebview2.exe，不是那個程式

    def _hear(self):
        """跟 using() 一樣的清單，問的是聲音服務。微軟從 2026 年 9 月起分批讓 Windows 不再寫登錄檔，只看那裡會變成誰都沒在用。"""
        pids = volume.recording()
        if pids is not None:   # 問不到就當作沒變
            new, at = pids - self.heard.keys(), int((time.time() + 11644473600) * 1e7)
            every = procs() if new else {}
            self.heard = {p: self.heard.get(p) or (*host(p, every), at) for p in pids}
            self.web = {p: x for p, x in self.heard.items() if p in self.web or every.get(p, (0, ""))[1].lower() == WEBVIEW}
        return [("mic", *x) for x in self.heard.values()]

    def now(self, skip=()):
        """[{app, exe, use, at, proc}]，先開始用的在前面。"""
        known, apps, heard = {}, {}, self._hear()
        for use, name, store, start in using() + heard:
            if self.web and name.lower().endswith("#" + WEBVIEW):
                name, store, _ = next(iter(self.web.values()))
            if name.lower().startswith(IGNORE_STORE) if store else name.split("#")[-1].lower() in IGNORE:
                continue
            p = self.known.get((name, start), 0)
            if p == 0 or p and p.on():
                p = known.get((name, start)) or owner(name, store, start)
            known[name, start] = p
            exe = p.exe.lower() if p else ""
            if not p or exe in skip or exe in IGNORE or p.path.lower().startswith(WINDOWS) and exe != "mstsc.exe":   # 商店版的 Claude 看套件名稱認不出來
                continue
            a, at = apps.setdefault(exe, {"use": "mic", "at": 1e12}), start / 1e7 - 11644473600
            a.update(app=NAMES.get(exe) or describe(p.path), exe=p.exe, proc=p, at=min(at, a["at"]), use="cam" if "cam" in (use, a["use"]) else "mic")
        self.known = known
        return sorted(apps.values(), key=lambda a: a["at"])


class Meeting:
    """連續用 3 秒才算在開會，停 5 秒才算結束：靜音、重連時不要一直跳。
    開了一陣子的會停 30 秒：換耳機、斷線重連常常不只 5 秒，不能開到一半就把收著的說出來。那個程式整個關掉的不用等。"""

    def __init__(self):
        self.cur, self.edge, self.since = None, None, 0

    def see(self, user, t):
        """user：現在在用的程式，沒有是 None。回傳 (在開會的程式或 None, 幾秒後要再看一次)。"""
        if bool(user) == bool(self.cur):
            gap, self.edge = 0 if self.edge is None else t - self.edge, None
            if user:   # 同一個程式重開麥克風：開始的時間不變。停了 5 秒以上可能是下一場，要重算，網頁才知道現在開的是哪一件
                self.cur = {**user, "at": self.cur["at"]} if user["exe"] == self.cur["exe"] and gap <= END else user
            return self.cur, None
        self.edge = t if self.edge is None else self.edge
        gone = self.cur and "proc" in self.cur and self.cur["proc"].on()
        left = (START if user else END if gone or self.edge - self.since < 120 else LATE) - (t - self.edge)
        if left > 0:
            return self.cur, left
        self.cur, self.edge, self.since = user, None, t
        return self.cur, None


class Meet(Source):
    key = "meet"

    def __init__(self, hub):
        super().__init__(hub)
        self._poke, self._now, self._skip = Event(), None, None

    def _skips(self):
        return {str(x).lower() for x in self.hub.cfg.get("linkSkip") or []}

    def status(self):
        skip, now = self._skips(), self._now
        if skip != self._skip:   # 剛在設定裡改過：馬上重看一次
            self._poke.set()
        return {**super().status(), "now": now if now and now["exe"].lower() not in skip else None, "skip": list(self.hub.cfg.get("linkSkip") or [])}

    def _clear(self):
        self._now = None
        super()._clear()
        self.hub.quiet("meet", False)

    def _run(self, stop):
        keys = []
        for cap in ("webcam", "microphone"):
            try:
                keys.append(winreg.OpenKey(winreg.HKEY_CURRENT_USER, f"{STORE}\\{cap}"))
            except OSError:
                pass
        if not keys and volume.recording() is None:
            raise Off("none")
        rings = [Event() for _ in keys]
        for k, ring in zip(keys, rings):
            self._listen(k, ring)
        users, meeting, shown, self._why = Users(), Meeting(), None, ""
        while True:
            self._skip, old = self._skips(), time.time() - TOO_LONG
            apps = users.now(self._skip)
            user = next((a for a in apps if a["at"] > old), None)   # 常駐的語音軟體會一直占著麥克風：太久的不算
            self._now = next(({k: a[k] for k in ("app", "exe", "use", "at")} for a in [user, *apps] if a), None)
            if not user and meeting.cur and meeting.cur["exe"].lower() in self._skip:   # 剛按了「這個不算」：不用等它停
                meeting = Meeting()
            cur, soon = meeting.see(user, time.monotonic())
            item = cur and {"id": "meet", "src": cur["app"], "kind": "meet", "icon": cur["use"], "title": cur["app"], "text": "", "at": cur["at"], "go": False}
            if item != shown and not stop.on():
                self.hub.put(item) if item else self.hub.drop("meet")
                if not (item and shown):
                    self.hub.quiet("meet", bool(item))
                shown = item
            i = wait([stop, *rings, self._poke, *(a["proc"] for a in apps)], min(x for x in (soon, user and user["at"] - old, EAR_ON if users.heard else EAR) if x))
            if i == 0:
                return
            if i and i <= len(keys):
                self._listen(keys[i - 1], rings[i - 1])

    @staticmethod
    def _listen(key, ring):
        """登錄檔這一塊（含底下）有變就讓 ring 亮；一次只管用一次，亮了要再登記。"""
        r = _adv.RegNotifyChangeKeyValue(int(key), True, 0x5, ring.h, True)
        if r:
            raise ctypes.WinError(r)


# ---------- 專注、勿擾 ----------
def focus_api():
    """(專注模式, 勿擾)：兩個都是 Windows 11 公開的接口，這版沒有的是 None。"""
    foc = dnd = None
    try:
        from winrt.windows.ui.shell import FocusSessionManager
        foc = FocusSessionManager.get_default() if FocusSessionManager.is_supported else None
    except Exception:  # noqa: BLE001
        pass
    try:
        from winrt.windows.ui.notifications import ToastNotificationManager
        dnd = ToastNotificationManager.get_default()
        int(dnd.notification_mode)
    except Exception:  # noqa: BLE001
        dnd = None
    return foc, dnd


class Focus(Source):
    key = "focus"

    def __init__(self, hub):
        super().__init__(hub)
        self._mode, self._usual = "", False   # _mode：focus 專注模式、dnd 勿擾。_usual：勿擾一直開著，不算

    def status(self):
        return {**super().status(), "now": bool(self._mode), "usual": self._usual}

    def _clear(self):
        self._mode, self._usual = "", False
        super()._clear()
        self.hub.quiet("focus", False)

    def _run(self, stop):
        foc, dnd = focus_api()
        if not foc and not dnd:
            raise Off("none")
        ring, offs = Event(), []
        try:
            if foc:
                offs.append((foc.remove_is_focus_active_changed, foc.add_is_focus_active_changed(lambda *_: ring.set())))
            if dnd:
                offs.append((dnd.remove_notification_mode_changed, dnd.add_notification_mode_changed(lambda *_: ring.set())))
            # 有人勿擾一直開著，照算的話行程提醒永遠出不來：一開始就開著的、開了太久的都不算（usual）
            self._mode, self._why, self._usual, at = "", "", True, 0
            while True:
                on = bool(dnd) and int(dnd.notification_mode) != 0
                self._usual = on and (self._usual or self._mode == "dnd" and time.time() - at > TOO_LONG)
                mode = "focus" if foc and foc.is_focus_active else "dnd" if on and not self._usual else ""
                if stop.on():
                    return
                if mode != self._mode:
                    self._mode, at = mode, time.time()
                    if mode:   # why：網頁用來寫「專注模式」還是「勿擾」
                        self.hub.put({"id": "focus", "src": "Windows", "kind": "focus", "icon": "moon", "title": "", "text": "", "at": at, "why": mode, "go": False})
                    else:
                        self.hub.drop("focus")
                    self.hub.quiet("focus", bool(mode))
                if wait([stop, ring], 60) == 0:   # 60 秒：萬一漏掉通知
                    return
        finally:
            for off, token in offs:
                off(token)


# ---------- 藍牙 ----------
class _KEY(ctypes.Structure):
    _fields_ = [("set", ctypes.c_byte * 16), ("pid", wt.ULONG), ("store", wt.ULONG), ("locale", wt.LPCWSTR)]


class _PROP(ctypes.Structure):
    _fields_ = [("key", _KEY), ("type", wt.ULONG), ("size", wt.ULONG), ("buf", c_void_p)]


class _FILTER(ctypes.Structure):
    _fields_ = [("op", wt.ULONG), ("prop", _PROP)]


class _OBJ(ctypes.Structure):
    _fields_ = [("type", wt.ULONG), ("id", wt.LPCWSTR), ("n", wt.ULONG), ("props", POINTER(_PROP))]


class _NOTIFY(ctypes.Structure):
    _fields_ = [("size", wt.DWORD), ("flags", wt.DWORD), ("type", wt.DWORD), ("reserved", wt.DWORD), ("target", wt.HANDLE), ("pad", ctypes.c_byte * 392)]


_TOLD = ctypes.WINFUNCTYPE(wt.DWORD, c_void_p, c_void_p, wt.DWORD, c_void_p, wt.DWORD)
_cm.CM_Register_Notification.argtypes = [c_void_p, c_void_p, _TOLD, POINTER(c_void_p)]


def _guid(s):
    return (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(s).bytes_le)


HCI = uuid.UUID("fc240062-1541-49be-b463-84c4dcd7bf7f").bytes_le   # GUID_BLUETOOTH_HCI_EVENT：有裝置連上或斷線
BT_PROPS = (_KEY * 4)(_KEY(_guid("a45c254e-df1c-4efd-8020-67d146a850e0"), 14),   # 名稱
                      _KEY(_guid("83da6326-97a6-4088-9453-a1923f573b29"), 15),   # 連著嗎
                      _KEY(_guid("104ea319-6ee2-4701-bd47-8ddbf425bbe5"), 2),    # 電量 %，沒連著時是上次的
                      _KEY(_guid("8c7ed206-3f8a-4827-b3ab-ae9e1faefc6c"), 2))    # 容器編號：同一個東西的好幾個節點一樣
SOUND = re.compile(r"\{(0000110b|0000111e|00001108|0000184e)-|^BTHHFENUM", re.I)   # 音樂、通話、LE Audio 的節點
PHONE = re.compile(r"\{0000111f-", re.I)   # 用電腦接手機的電話：聲音的節點跟耳機一樣，但它是手機
LOW, OK_AGAIN = 20, 30


def bt_nodes():
    """每個藍牙節點 [(編號, 名稱, 連著嗎, 電量, 容器編號)]，一次約 3 ms。"""
    want, n, o = ctypes.create_unicode_buffer("BTH"), wt.ULONG(), POINTER(_OBJ)()
    f = _FILTER(9, _PROP(_KEY(_guid("78c34fc8-104a-4aca-9ea4-524d52996e57"), 256), 0x12, ctypes.sizeof(want), ctypes.addressof(want)))   # 編號開頭是 BTH
    hr = _cm.DevGetObjects(3, 0, 4, BT_PROPS, 1, byref(f), byref(n), byref(o))
    if hr < 0:
        raise OSError(f"DevGetObjects 0x{hr & 0xFFFFFFFF:08X}")
    try:
        out = []
        for d in o[:n.value]:
            v = [(p.type, ctypes.string_at(p.buf, p.size) if p.buf else b"") for p in d.props[:4]]
            out.append((d.id, v[0][1].decode("utf-16-le").rstrip("\0") if v[0][0] == 0x12 else "", v[1][1] not in (b"", b"\0"),
                        v[2][1][0] if v[2][0] == 3 else None, v[3][1]))
        return out
    finally:
        _cm.DevFreeObjects(n, o)


def paired(nodes):
    """配對過的裝置 {容器編號: {name, on, pct, head}}：同一副耳機的節點合成一個，只有服務、沒有裝置本身的不算。"""
    out, phones = {}, {box for path, *_, box in nodes if PHONE.search(path)}
    for path, name, on, pct, box in nodes:
        d = out.setdefault(box, {"name": "", "on": False, "pct": None, "head": False})
        if re.match(r"BTH(ENUM|LE)\\DEV_", path, re.I):   # 傳統藍牙和 LE 各一個，不一定都有名稱
            d["name"] = clean(name, 60) or d["name"]
        d["on"], d["head"] = d["on"] or on, d["head"] or bool(SOUND.search(path)) and box not in phones
        d["pct"] = pct if d["pct"] is None else d["pct"]
    return {box: d for box, d in out.items() if d["name"]}


class Devices:
    """跟上一次比：剛接上的耳機、剛變低的電量。"""

    def __init__(self):
        self.all, self.told = None, {}

    def back(self):
        """藍牙關掉又打開：現在連著的都是剛接上的，但上次的電量、說過快沒電了要記得。"""
        self.all = {box: {**s, "on": False, "until": None} for box, s in (self.all or {}).items()}

    def see(self, found, t):
        """回傳 ([(head 或 low, 名稱, 電量)], 1 秒後要不要再看)。"""
        first, out, soon = self.all is None, [], False
        self.all = {box: s for box, s in (self.all or {}).items() if box in found}
        for box, d in found.items():
            s = self.all.setdefault(box, {"on": first and d["on"], "pct": d["pct"] if first else None, "low": False, "until": None})
            if not d["on"]:
                s.update(on=False, until=None, pct=d["pct"])
                continue
            if not s["on"]:   # 剛接上：電量還是上次的，等它更新
                s.update(on=True, until=t + 5, old=s["pct"])
            pct, name = d["pct"], d["name"]
            if s["until"]:
                if pct == s["old"] and t < s["until"]:
                    soon = True
                    continue
                s["until"] = None
                if d["head"]:
                    if t - self.told.get(name, -99) > 60:   # 訊號不好一直斷、兩個節點各連一次：說一次就好
                        out.append(("head", name, pct))
                        s.update(pct=pct, low=s["low"] or pct is not None and pct <= LOW)   # 說了才算說過快沒電
                    self.told[name] = t
            if pct is not None:
                if pct >= OK_AGAIN:
                    s["low"] = False
                elif pct <= LOW and not s["low"] and (s["pct"] is None or pct < s["pct"]):
                    s["low"] = True
                    out.append(("low", name, pct))
                s["pct"] = pct
        return out, soon


def bt_radio():
    """藍牙晶片；沒有、關著回 None。"""
    try:
        api, h = ctypes.WinDLL("BluetoothApis.dll"), wt.HANDLE()
    except OSError:
        return None
    api.BluetoothFindFirstRadio.restype, api.BluetoothFindRadioClose.argtypes = wt.HANDLE, [wt.HANDLE]
    f = api.BluetoothFindFirstRadio(byref(wt.DWORD(4)), byref(h))
    return Handle(h.value) if f and api.BluetoothFindRadioClose(f) else None


class Bluetooth(Source):
    key, again = "bt", 10   # 藍牙關著：10 秒看一次開了沒（0.05 ms）

    def __init__(self, hub):
        super().__init__(hub)
        self._list, self._devs = [], Devices()

    def status(self):
        return {**super().status(), "list": self._list}

    def _run(self, stop):
        radio = bt_radio()
        if not radio:
            self._list = []
            raise Off("none")
        ring, n, state, held = Event(), c_void_p(), {"heard": False, "gone": False}, [radio]
        del radio

        def told(_h, _ctx, action, data, size):
            if action in (2, 4, 5):   # 藍牙要關掉了：馬上放手，不然會關不掉
                state["gone"] = True
                held.clear()
            elif action == 6 and size >= 24 and ctypes.string_at(data + 8, 16) == HCI:
                state["heard"] = True
            else:
                return 0
            ring.set()
            return 0
        told = _TOLD(told)
        bad = _cm.CM_Register_Notification(byref(_NOTIFY(ctypes.sizeof(_NOTIFY), 0, 1, 0, held[0].h)), None, told, byref(n))
        try:
            if self._why == "none":   # 剛剛還沒有藍牙
                self._devs.back()
            else:
                self._devs = Devices()
            self._why, look = "", 0
            while not state["gone"] and bt_radio():   # 在設定裡關掉藍牙不一定有通知
                found, t = paired(bt_nodes()), time.monotonic()
                says, soon = self._devs.see(found, t)
                self._list = sorted(({"name": d["name"], "pct": d["pct"], "on": d["on"]} for d in found.values()), key=lambda d: (not d["on"], d["name"]))
                for what, name, pct in says:
                    if not stop.on():
                        self.hub.say(what, id=f"bt:{name}", src="Bluetooth", title=name, **({} if pct is None else {"pct": pct}))
                # 收到過連線通知的就靠它，一分鐘讀一次電量；沒收到過的 10 秒看一次（一次 3 ms）
                i = wait([stop, ring], 1 if soon or t < look else 60 if state["heard"] else 10)
                if i == 0:
                    return
                if i:   # 通知比「連著嗎」早到：接下來幾秒多看幾次
                    look = time.monotonic() + 8
            wait([stop], 3)
        finally:
            if not bad:
                _cm.CM_Unregister_Notification(n)


# ---------- 下載 ----------
# 瀏覽器下載中的檔名。.tmp 只認瀏覽器那種一長串編號的：Word 等程式存檔也是先存成 .tmp
TEMP = re.compile(r"\.(crdownload|part|partial|opdownload)$|^\{?[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}\}?\.tmp$", re.I)


class _OVERLAPPED(ctypes.Structure):
    _fields_ = [("internal", c_void_p), ("high", c_void_p), ("offset", wt.DWORD), ("offset2", wt.DWORD), ("event", wt.HANDLE)]


class Folder:
    """資料夾裡的變動：ring 亮了就 take()。what：1 檔名、0x10 寫入時間。用完要 close()。"""

    def __init__(self, path, what=1):
        self.dir, self.ring, self.what = Handle(_k32.CreateFileW(path, 1, 7, None, 3, 0x42000000, None)), Event(True), what
        self.buf, self.ov = (wt.DWORD * 8192)(), _OVERLAPPED(event=self.ring.h)
        self._ask()

    def _ask(self):
        if not _k32.ReadDirectoryChangesW(self.dir.h, self.buf, ctypes.sizeof(self.buf), False, self.what, None, byref(self.ov), None):
            self.ov.internal = 0   # 沒登記成的也會留在「等待中」，close() 會等不到
            raise ctypes.WinError(ctypes.get_last_error())

    def take(self):
        """[(動作, 檔名)]：4 改名前、5 改名後。變動太多裝不下時是空的。"""
        n = wt.DWORD()
        if not _k32.GetOverlappedResult(self.dir.h, byref(self.ov), byref(n), False) and ctypes.get_last_error() != 1022:   # 1022：裝不下
            raise ctypes.WinError(ctypes.get_last_error())
        raw, out, i = ctypes.string_at(self.buf, n.value), [], 0
        self._ask()
        while i + 12 <= len(raw):
            step, act, size = struct.unpack_from("<III", raw, i)
            out.append((act, raw[i + 12:i + 12 + size].decode("utf-16-le", "replace")))
            if not step:
                break
            i += step
        return out

    def close(self):
        _k32.CancelIoEx(self.dir.h, byref(self.ov))
        _k32.GetOverlappedResult(self.dir.h, byref(self.ov), byref(wt.DWORD()), True)   # 等它真的停，Windows 才不會寫到已經還掉的記憶體


class Renames:
    """瀏覽器先用暫時的檔名存，好了才改成真正的：從變動裡找出剛下載好的。"""

    def __init__(self):
        self.old = ""

    def feed(self, events):
        done = []
        for act, name in events:
            if act == 5 and TEMP.search(self.old) and not TEMP.search(name):
                done.append(name)
            self.old = name if act == 4 else self.old if act != 5 else ""
        return done


def shorten(name, room=30):
    """太長的檔名截中間、留副檔名；中文字算兩格。"""
    wide = lambda s: sum(2 if ord(c) > 0x2E7F else 1 for c in s)
    if wide(name) <= room:
        return name
    stem, ext = os.path.splitext(name)
    tail, head = "…" + stem[-4:] + ext[:8], ""
    for c in stem:
        if wide(head + c + tail) > room:
            break
        head += c
    return head + tail


def downloads_dir():
    """真正的「下載」資料夾（使用者可能搬過）。"""
    p = c_void_p()
    try:
        return ctypes.wstring_at(p) if _sh.SHGetKnownFolderPath(_guid("374de290-123f-4565-9164-39c4925e467b"), 0, None, byref(p)) == 0 else ""
    finally:
        _ole.CoTaskMemFree(p)


def reveal(path):
    """打開檔案總管並選到這個檔，不會打開檔案本身。"""
    com = _ole.CoInitializeEx(None, 2)
    p = _sh.ILCreateFromPathW(path)
    try:
        return bool(p) and _sh.SHOpenFolderAndSelectItems(p, 0, None, 0) == 0
    finally:
        _sh.ILFree(p)
        if com >= 0:
            _ole.CoUninitialize()


class Downloads(Source):
    key = "dl"

    def __init__(self, hub):
        super().__init__(hub)
        self._files, self._n = {}, 0   # 說過的檔案，只有這些點了打得開

    def status(self):
        return {**super().status(), "dir": os.path.basename(downloads_dir())}

    def open(self, item_id):
        path = self._files.get(item_id)
        return bool(path) and os.path.isfile(path) and reveal(path)

    def _run(self, stop):
        path = downloads_dir()
        if not os.path.isdir(path):
            raise Off("none")
        folder, names, got, due, self._why = Folder(path), Renames(), [], None, ""
        try:
            while True:
                i = wait([stop, folder.ring], due and due - time.monotonic())
                if i == 0:
                    return
                if i == 1:
                    got += [n for n in names.feed(folder.take()) if os.path.isfile(os.path.join(path, n))]
                    if got and not due:
                        due = time.monotonic() + 1   # 一秒內好幾個合成一則
                if due and time.monotonic() >= due:
                    self._say(path, got)
                    got, due = [], None
        finally:
            folder.close()

    def _say(self, path, names):
        self._n += 1
        key = f"dl:{self._n}"
        self._files[key] = os.path.join(path, names[0])
        self._files.pop(f"dl:{self._n - 20}", None)
        more = len(set(names)) - 1
        self.hub.say("dl", id=key, src="Downloads", title=shorten(clean(names[0], 200)) + (f" +{more}" if more else ""))
