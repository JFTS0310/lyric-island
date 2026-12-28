"""Spotify 自己的音量：Windows「音量混合器」裡 Spotify 那一條，不動整台電腦的音量，也不用登入。

Spotify 很久沒出聲時混合器裡沒有它，get() 回 None，網頁就不顯示音量條。recording() 是同一套介面的錄音那一邊，pcwatch.py 用來看是不是在開會。
"""
import ctypes
import logging
import os
import threading
import uuid
from ctypes import POINTER, byref, c_float, c_int, c_uint32, c_void_p, wintypes

log = logging.getLogger(__name__)

EXE = "spotify.exe"
CLSCTX_ALL = 23
_ole = ctypes.WinDLL("ole32")
_k32 = ctypes.WinDLL("kernel32")
_k32.OpenProcess.restype = wintypes.HANDLE
_k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, POINTER(wintypes.DWORD)]


def _guid(s):
    return (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(s).bytes_le)


CLSID_ENUM = _guid("BCDE0395-E52F-467C-8E3D-C4579291692E")
IID_ENUM = _guid("A95664D2-9614-4F35-A746-DE8DB63617E6")
IID_MANAGER2 = _guid("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F")
IID_CONTROL2 = _guid("BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D")
IID_VOLUME = _guid("87CE5498-68D6-44E5-9215-6DA47EF883D8")


class _Com:
    """一個 COM 介面指標，用第幾個方法來呼叫；離開 with 時放掉。"""

    def __init__(self, ptr):
        self.p = ptr

    def call(self, i, types, *args):
        table = ctypes.cast(self.p, POINTER(POINTER(c_void_p))).contents
        hr = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, *types)(table[i])(self.p, *args)
        if hr < 0:
            raise OSError(f"COM 0x{hr & 0xFFFFFFFF:08X}")

    def out(self, i, types=(), *args, kind=c_void_p):
        v = kind()
        self.call(i, (*types, c_void_p), *args, byref(v))
        return _Com(c_void_p(v.value)) if kind is c_void_p else v.value

    def query(self, iid):
        return self.out(0, (c_void_p,), byref(iid))

    def __enter__(self):
        return self

    def __exit__(self, *_):
        table = ctypes.cast(self.p, POINTER(POINTER(c_void_p))).contents
        ctypes.WINFUNCTYPE(c_uint32, c_void_p)(table[2])(self.p)


def _exe(pid):
    h = _k32.OpenProcess(0x1000, False, pid) if pid else None
    if not h:
        return ""
    try:
        buf, n = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        return os.path.basename(buf.value).lower() if _k32.QueryFullProcessImageNameW(h, 0, buf, byref(n)) else ""
    finally:
        _k32.CloseHandle(h)


_said = set()


def _note(what, e):
    """同樣的話只記一次：開會那邊幾秒就問一次。"""
    if f"{what} {e}" not in _said:
        _said.add(f"{what} {e}")
        log.info("%s: %s", what, e)


def _each(fn, flow):
    """對每個聲音裝置（flow 0：播放，1：錄音）上的每一條做 fn(那一條, 程序編號, 正在用嗎)。"""
    p = c_void_p()
    hr = _ole.CoCreateInstance(byref(CLSID_ENUM), None, CLSCTX_ALL, byref(IID_ENUM), byref(p))
    if hr < 0:
        raise OSError(f"CoCreateInstance 0x{hr & 0xFFFFFFFF:08X}")
    with _Com(p) as enum, enum.out(3, (c_int, c_uint32), flow, 1) as devs:   # 1：接著、沒停用的
        for i in range(devs.out(3, kind=c_uint32)):
            try:
                with devs.out(4, (c_uint32,), i) as dev, \
                        dev.out(3, (c_void_p, c_uint32, c_void_p), byref(IID_MANAGER2), CLSCTX_ALL, None) as man, \
                        man.out(5) as ses:
                    for j in range(ses.out(3, kind=c_int)):
                        try:
                            with ses.out(4, (c_int,), j) as s, s.query(IID_CONTROL2) as c:
                                fn(s, c.out(14, kind=c_uint32), c.out(3, kind=c_int) == 1)
                        except OSError as e:   # 別的程式剛好關掉：看下一條，Spotify 可能排在後面
                            _note("audio session", e)
            except OSError as e:       # 耳機剛拔掉之類的，看下一個裝置
                _note("audio device", e)


_lock = threading.Lock()


def _run(fn, flow=0):
    """回傳問不問得到。"""
    with _lock:
        hr = _ole.CoInitializeEx(None, 0)
        try:
            _each(fn, flow)
            return True
        except OSError as e:
            _note("volume", e)
            return False
        finally:
            if hr >= 0:
                _ole.CoUninitialize()


def _spotify(fn):
    """對 Spotify 的那幾條做 fn(音量介面, 正在出聲嗎)，回傳結果的清單。"""
    res = []

    def one(s, pid, on):
        if _exe(pid) == EXE:
            with s.query(IID_VOLUME) as v:
                res.append(fn(v, on))
    _run(one)
    return res


def recording():
    """正在用麥克風的程序編號，問不到時 None。一次約 1 ms；靜音也算在用。"""
    pids = set()
    return pids if _run(lambda s, pid, on: on and pid and pids.add(pid), 1) else None


def get():
    """{"vol": 0～1, "mute": 靜音嗎}；混合器裡沒有 Spotify 時 None。好幾條時看正在出聲的那條。"""
    r = _spotify(lambda v, on: (on, v.out(4, kind=c_float), bool(v.out(6, kind=c_int))))
    if not r:
        return None
    _, vol, mute = max(r, key=lambda x: x[0])
    return {"vol": round(vol, 3), "mute": mute}


def put(vol=None, mute=None):
    """改音量（0～1）、靜音；沒給的不動。回傳改完的樣子，同 get()。"""
    if vol is not None:
        vol = min(1.0, max(0.0, float(vol)))

    def one(v, _on):
        if vol is not None:
            v.call(3, (c_float, c_void_p), vol, None)
        if mute is not None:
            v.call(5, (c_int, c_void_p), int(bool(mute)), None)
    _spotify(one)
    return get()
