"""Spotify 自己的音量：Windows「音量混合器」裡 Spotify 那一條，不動整台電腦的音量，也不用登入。

Spotify 很久沒出聲時混合器裡沒有它，get() 回 None，網頁就不顯示音量條。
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


def _each(fn):
    """對每個輸出裝置上 Spotify 的那一條做 fn(音量介面, 正在出聲嗎)，回傳結果的清單。"""
    res = []
    p = c_void_p()
    hr = _ole.CoCreateInstance(byref(CLSID_ENUM), None, CLSCTX_ALL, byref(IID_ENUM), byref(p))
    if hr < 0:
        raise OSError(f"CoCreateInstance 0x{hr & 0xFFFFFFFF:08X}")
    with _Com(p) as enum, enum.out(3, (c_int, c_uint32), 0, 1) as devs:      # 播放裝置、使用中的
        for i in range(devs.out(3, kind=c_uint32)):
            try:
                with devs.out(4, (c_uint32,), i) as dev, \
                        dev.out(3, (c_void_p, c_uint32, c_void_p), byref(IID_MANAGER2), CLSCTX_ALL, None) as man, \
                        man.out(5) as ses:
                    for j in range(ses.out(3, kind=c_int)):
                        try:
                            with ses.out(4, (c_int,), j) as s, s.query(IID_CONTROL2) as c:
                                if _exe(c.out(14, kind=c_uint32)) == EXE:
                                    with s.query(IID_VOLUME) as v:
                                        res.append(fn(v, c.out(3, kind=c_int) == 1))
                        except OSError as e:   # 別的程式剛好關掉：看下一條，Spotify 可能排在後面
                            log.info("audio session %d: %s", j, e)
            except OSError as e:       # 耳機剛拔掉之類的，看下一個裝置
                log.info("audio device %d: %s", i, e)
    return res


_lock = threading.Lock()


def _run(fn):
    with _lock:
        hr = _ole.CoInitializeEx(None, 0)
        try:
            return _each(fn)
        except OSError as e:
            log.info("volume: %s", e)
            return []
        finally:
            if hr >= 0:
                _ole.CoUninitialize()


def get():
    """{"vol": 0～1, "mute": 靜音嗎}；混合器裡沒有 Spotify 時 None。好幾條時看正在出聲的那條。"""
    r = _run(lambda v, on: (on, v.out(4, kind=c_float), bool(v.out(6, kind=c_int))))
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
    _run(one)
    return get()
