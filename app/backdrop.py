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

from PIL import Image, ImageEnhance, ImageFilter

log = logging.getLogger(__name__)
u, g = ctypes.windll.user32, ctypes.windll.gdi32
for f in (g.CreateCompatibleDC, g.CreateCompatibleBitmap, g.SelectObject, u.GetDC):
    f.restype = ctypes.c_void_p
g.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
g.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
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


class Backdrop:
    def __init__(self):
        self.lock = threading.Condition()
        self.target = None      # (hwnd, [x0, y0, x1, y1]（實際像素、相對視窗）, 模糊半徑（實際像素）, 飽和度, ratio)
        self.frame = None       # {"v", "url", "rect"（網頁像素、相對視窗）}；字和底色深淺由網頁從圖上島的位置取色
        self.v = 0
        self._last = None
        self.paused = False
        threading.Thread(target=self._run, name="backdrop", daemon=True).start()

    def set_target(self, target):
        with self.lock:
            self.target = target
            if target is None:
                self.frame, self._last = None, None

    def get(self, have, wait=0.3):
        """有比 have 新的就馬上回，沒有就最多等 wait 秒（網頁一直來拿，新的一截好就送出去）。"""
        with self.lock:
            if not (self.frame and self.frame["v"] != have):
                self.lock.wait(wait)
            f = self.frame
        return f if f and f["v"] != have else None

    def _run(self):
        changed_at = 0.0
        while True:
            # 島後面最近 3 秒有變化就每 0.03 秒截一次（跟得上），一直沒變就放慢到 0.15 秒（省電）
            time.sleep(0.03 if time.monotonic() - changed_at < 3 else 0.15)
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
        img = grab(x0, y0, x1 - x0, y1 - y0)
        # 不模糊（實色半透明）就不縮小，不然會糊
        sc = SCALE if blur_px >= 0.5 else 1
        small = img.resize((max(1, img.width // sc), max(1, img.height // sc)), Image.BILINEAR) if sc > 1 else img
        # 模糊、飽和度也算進去：只改設定、畫面沒動時也要重做一張
        key = (x0, y0, x1, y1, round(blur_px, 1), sat, small.tobytes())
        if key == self._last:
            return False
        self._last = key
        out = small.filter(ImageFilter.GaussianBlur(blur_px / sc)) if blur_px >= 0.5 else small
        out = ImageEnhance.Color(out).enhance(sat)
        buf = io.BytesIO()
        out.save(buf, "JPEG", quality=90)
        url = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
        rect = [(x0 - r.left) / ratio, (y0 - r.top) / ratio, (x1 - r.left) / ratio, (y1 - r.top) / ratio]
        with self.lock:
            self.v += 1
            self.frame = {"v": self.v, "url": url, "rect": rect}
            self.lock.notify_all()
        return True
