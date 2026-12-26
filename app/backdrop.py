"""毛玻璃：每秒截幾次島後面的畫面、模糊後給網頁當島的背景。

Windows 的模糊（acrylic）會忽略視窗的圓角區域，只能畫成方形，所以自己做。
島的視窗設成截圖看不到（winutil.exclude_from_capture），截到的才是島後面的東西。
"""
import base64
import ctypes
import ctypes.wintypes as wt
import io
import logging
import threading
import time

from PIL import Image, ImageFilter

log = logging.getLogger(__name__)
u, g = ctypes.windll.user32, ctypes.windll.gdi32
for f in (g.CreateCompatibleDC, g.CreateCompatibleBitmap, g.CreateDIBSection, g.SelectObject, u.GetDC):
    f.restype = ctypes.c_void_p
g.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
g.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
g.CreateDIBSection.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wt.UINT, ctypes.c_void_p, ctypes.c_void_p, wt.DWORD]
g.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
g.BitBlt.argtypes = [ctypes.c_void_p] + [ctypes.c_int] * 4 + [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, wt.DWORD]
g.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wt.UINT, wt.UINT, ctypes.c_void_p, ctypes.c_void_p, wt.UINT]
g.DeleteObject.argtypes = [ctypes.c_void_p]
g.DeleteDC.argtypes = [ctypes.c_void_p]
u.ReleaseDC.argtypes = [wt.HWND, ctypes.c_void_p]

SCALE = 3      # 縮小幾倍再模糊，比較快，反正要模糊
PAD = 24       # 截的範圍比島大一圈（實際像素），模糊時邊緣才不會變暗


class _BIH(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long), ("biPlanes", wt.WORD),
                ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD), ("x", ctypes.c_long),
                ("y", ctypes.c_long), ("c", wt.DWORD), ("i", wt.DWORD)]


def grab(x, y, w, h):
    sdc = u.GetDC(None)
    mdc = g.CreateCompatibleDC(sdc)
    bmp = g.CreateCompatibleBitmap(sdc, w, h)
    g.SelectObject(mdc, bmp)
    g.BitBlt(mdc, 0, 0, w, h, sdc, x, y, 0x00CC0020)
    bi = _BIH(ctypes.sizeof(_BIH), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
    buf = ctypes.create_string_buffer(w * h * 4)
    g.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
    g.DeleteObject(bmp)
    g.DeleteDC(mdc)
    u.ReleaseDC(None, sdc)
    return Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB")


class Shot:
    """一直截同一塊用的：記憶體留著重複用，大小變了才換。只給 Backdrop 的那條執行緒用。"""
    def __init__(self):
        self._size, self._dc, self._bmp, self._bits = None, None, None, ctypes.c_void_p()

    def free(self):
        if self._dc:
            g.DeleteDC(self._dc)
        if self._bmp:
            g.DeleteObject(self._bmp)
        self._size = self._dc = self._bmp = None

    def take(self, x, y, w, h):
        """螢幕上那一塊的原始資料（BGRX）。"""
        sdc = u.GetDC(None)
        try:
            if self._size != (w, h):
                self.free()
                bi = _BIH(ctypes.sizeof(_BIH), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
                self._dc = g.CreateCompatibleDC(sdc)
                self._bmp = g.CreateDIBSection(self._dc, ctypes.byref(bi), 0, ctypes.byref(self._bits), None, 0)
                if not self._bmp:
                    self.free()
                    raise OSError("CreateDIBSection")
                g.SelectObject(self._dc, self._bmp)
                self._size = (w, h)
            g.BitBlt(self._dc, 0, 0, w, h, sdc, x, y, 0x00CC0020)
            g.GdiFlush()
            return ctypes.string_at(self._bits, w * h * 4)
        finally:
            u.ReleaseDC(None, sdc)


def saturate(img, s):
    """加飽和度（跟 ImageEnhance.Color 一樣，只花一半時間）。"""
    if abs(s - 1) < 0.01:
        return img
    a, b, c = (1 - s) * 0.299, (1 - s) * 0.587, (1 - s) * 0.114
    return img.convert("RGB", (a + s, b, c, 0, a, b + s, c, 0, a, b, c + s, 0))


class Backdrop:
    def __init__(self):
        self.lock = threading.Condition()
        self.target = None      # (hwnd, [x0, y0, x1, y1]（實際像素、相對視窗）, 模糊半徑（實際像素）, 飽和度, ratio)
        self.frame = None       # {"v", "url", "rect"（網頁像素、相對視窗）}；字和底色深淺由網頁從圖上島的位置取色
        self.v = 0
        self._last, self._raw = None, b""
        self._shot, self._work = Shot(), 0.0   # _work：上一張截完之後處理了幾秒
        self.paused = False
        threading.Thread(target=self._run, name="backdrop", daemon=True).start()

    def set_target(self, target):
        with self.lock:
            self.target = target
            if target is None:
                self.frame, self._last, self._raw = None, None, b""

    def get(self, have, wait=1.0):
        """有比 have 新的就馬上回，沒有就最多等 wait 秒（網頁一直來拿，新的一截好就送出去）。"""
        with self.lock:
            if not (self.frame and self.frame["v"] != have):
                self.lock.wait(wait)
            f = self.frame
        return f if f and f["v"] != have else None

    def _run(self):
        changed_at, spent = 0.0, 0.0
        while True:
            # 島後面最近 3 秒有變化就一秒截 30 次（跟得上），一直沒變就放慢到 0.15 秒（省電）。
            # 處理得慢的電腦、很大的範圍：至少休息處理時間的 3 倍，不會一直占著
            time.sleep(max(0.033 - spent, self._work * 3, 0.005) if time.monotonic() - changed_at < 3 else 0.15)
            began, self._work = time.monotonic(), 0.0
            with self.lock:
                tg = self.target
            if not tg or self.paused:
                continue
            try:
                if self._capture(*tg):
                    changed_at = time.monotonic()
            except Exception as e:  # noqa: BLE001
                log.info("backdrop failed: %s", e)
                time.sleep(1)
            spent = time.monotonic() - began

    def _capture(self, hwnd, shape, blur_px, sat, ratio):
        r = wt.RECT()
        u.GetWindowRect(wt.HWND(hwnd), ctypes.byref(r))
        # 所有螢幕合起來的範圍（島可能被拖到第二個螢幕，座標可能是負的）
        vx, vy = u.GetSystemMetrics(76), u.GetSystemMetrics(77)
        vr, vb = vx + u.GetSystemMetrics(78), vy + u.GetSystemMetrics(79)
        x0 = max(vx, r.left + shape[0] - PAD)
        y0 = max(vy, r.top + shape[1] - PAD)
        x1 = min(vr, r.left + shape[2] + PAD)
        y1 = min(vb, r.top + shape[3] + PAD)
        if x1 - x0 < 8 or y1 - y0 < 8:
            return
        w, h = x1 - x0, y1 - y0
        raw = self._shot.take(x0, y0, w, h)
        t0 = time.monotonic()
        # 模糊、飽和度也算進去：只改設定、畫面沒動時也要重做一張
        key = (x0, y0, x1, y1, round(blur_px, 1), sat)
        if key == self._last and raw == self._raw:
            return False
        self._last, self._raw = key, raw
        img = Image.frombuffer("RGB", (w, h), raw, "raw", "BGRX", 0, 1)
        # 不模糊（實色半透明）就不縮小，不然會糊
        sc = SCALE if blur_px >= 0.5 else 1
        if sc > 1:
            img = img.resize((max(1, w // sc), max(1, h // sc)), Image.BILINEAR).filter(ImageFilter.GaussianBlur(blur_px / sc))
        out = saturate(img, sat)
        buf = io.BytesIO()
        out.save(buf, "JPEG", quality=90)
        url = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
        rect = [(x0 - r.left) / ratio, (y0 - r.top) / ratio, (x1 - r.left) / ratio, (y1 - r.top) / ratio]
        with self.lock:
            self.v += 1
            self.frame = {"v": self.v, "url": url, "rect": rect}
            self.lock.notify_all()
        self._work = time.monotonic() - t0
        return True
