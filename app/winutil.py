"""直接呼叫 Windows API 的部分：透明、不出現在工作列、只有島那塊收滑鼠、開機啟動、只開一個。"""
import ctypes
import time
import ctypes.wintypes as wt
import sys
import winreg

user32, gdi32, kernel32 = ctypes.windll.user32, ctypes.windll.gdi32, ctypes.windll.kernel32
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.GetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.SetWindowRgn.argtypes = [wt.HWND, wt.HRGN, wt.BOOL]
user32.GetForegroundWindow.restype = wt.HWND
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.WindowFromPoint.argtypes = [wt.POINT]
user32.WindowFromPoint.restype = wt.HWND
user32.GetAncestor.argtypes = [wt.HWND, wt.UINT]
user32.GetAncestor.restype = wt.HWND
user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
gdi32.CombineRgn.argtypes = [wt.HRGN, wt.HRGN, wt.HRGN, ctypes.c_int]
gdi32.CreateRectRgn.restype = wt.HRGN
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]

GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW, WS_EX_APPWINDOW, WS_EX_NOACTIVATE, WS_EX_TOPMOST = 0x80, 0x40000, 0x8000000, 0x8
HWND_TOPMOST = wt.HWND(-1)
SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x10, 0x40
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def place_top_center(hwnd):
    """大小不變，移到主螢幕最上面正中間（實際像素）。"""
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    sw = user32.GetSystemMetrics(0)
    user32.SetWindowPos(hwnd, HWND_TOPMOST, (sw - w) // 2, 0, w, h, SWP_NOACTIVATE | SWP_SHOWWINDOW)


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]


user32.MonitorFromPoint.argtypes = [wt.POINT, wt.DWORD]
user32.MonitorFromPoint.restype = wt.HMONITOR
user32.GetMonitorInfoW.argtypes = [wt.HMONITOR, ctypes.c_void_p]


def work_area(x, y, nearest=True):
    """(x, y) 那個螢幕扣掉工作列的範圍 (左, 上, 右, 下)；nearest=False 時點不在任何螢幕上就回 None。"""
    m = user32.MonitorFromPoint(wt.POINT(int(x), int(y)), 2 if nearest else 0)
    if not m:
        return None
    mi = _MONITORINFO(ctypes.sizeof(_MONITORINFO))
    user32.GetMonitorInfoW(m, ctypes.byref(mi))
    w = mi.rcWork
    return w.left, w.top, w.right, w.bottom


def _clamp(x, y, box, wa):
    """視窗左上角 (x, y) 限制在螢幕裡：box（島展開後在視窗裡的範圍）整塊要在 wa 裡面，上緣不超過螢幕頂。"""
    x = min(max(x, wa[0] - box[0]), wa[2] - box[2])
    y = min(max(y, wa[1]), wa[3] - box[3])
    return x, y


def window_pos(hwnd):
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top


def move(hwnd, x, y):
    user32.SetWindowPos(hwnd, None, int(x), int(y), 0, 0, SWP_NOACTIVATE | 0x0001 | 0x0004)   # 不改大小、前後順序


def slide(hwnd, x, y, ms=110):
    """從現在的位置滑過去（先快後慢）。"""
    x0, y0 = window_pos(hwnd)
    t0 = time.perf_counter()
    while (x0, y0) != (x, y):
        k = min(1, (time.perf_counter() - t0) * 1000 / ms)
        e = 1 - (1 - k) ** 3
        move(hwnd, round(x0 + (x - x0) * e), round(y0 + (y - y0) * e))
        if k >= 1:
            break
        time.sleep(0.006)


def fit_in_screen(hwnd, box):
    """box（視窗裡的一塊，實際像素）有一部分在螢幕外時，把視窗滑進來；回傳原本的位置，不用移就回 None。"""
    x, y = window_pos(hwnd)
    to = _clamp(x, y, box, work_area(x + (box[0] + box[2]) // 2, y + 20))
    if to == (x, y):
        return None
    slide(hwnd, *to)
    return x, y


def follow_cursor(hwnd, get_box, snap):
    """按住滑鼠時視窗跟著游標移動，放開後回傳視窗最後的左上角。
    get_box()：島展開後在視窗裡的範圍（實際像素）和現在的縮放，拖到縮放不同的螢幕時會變；
    snap：島的中心離螢幕正中間多近就吸過去（實際像素）。"""
    btn = 0x02 if user32.GetSystemMetrics(23) else 0x01   # 左右鍵對調時是右鍵
    p = wt.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    x, y = window_pos(hwnd)
    ox, oy, last = p.x - x, p.y - y, None
    box, ratio = get_box()
    while user32.GetAsyncKeyState(btn) & 0x8000:
        user32.GetCursorPos(ctypes.byref(p))
        box, now = get_box()
        if now != ratio:
            ox, oy, ratio = round(ox * now / ratio), round(oy * now / ratio), now
        x, y = _clamp(p.x - ox, p.y - oy, box, work_area(p.x, p.y))
        if (x, y) != last:
            move(hwnd, x, y)
            last = (x, y)
        time.sleep(0.005)
    # 放開時島在螢幕正中間附近就對齊正中間，離頂端很近就貼齊頂端
    cx = x + (box[0] + box[2]) // 2
    wa = work_area(cx, y + box[1])
    mid = (wa[0] + wa[2]) // 2
    tx = x + mid - cx if abs(cx - mid) < snap else x
    ty = wa[1] if y - wa[1] < snap // 2 else y
    tx, ty = _clamp(tx, ty, box, wa)
    slide(hwnd, tx, ty)
    return tx, ty


def foreground():
    return user32.GetForegroundWindow()


def set_focusable(hwnd, on):
    """on：視窗可以拿到鍵盤焦點（面板裡要打字），並馬上拿；off：變回點了不搶焦點。"""
    ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex & ~WS_EX_NOACTIVATE if on else ex | WS_EX_NOACTIVATE)
    if on:
        user32.SetForegroundWindow(hwnd)


def clicked_outside(hwnd):
    """滑鼠左鍵剛在這個視窗以外的地方按下。"""
    if not user32.GetAsyncKeyState(0x02 if user32.GetSystemMetrics(23) else 0x01) & 0x8001:
        return False
    p = wt.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return user32.GetAncestor(user32.WindowFromPoint(p), 2) != hwnd


def place_at(hwnd, x, y):
    """移到存下來的位置；那裡已經不在任何螢幕上（例如拔掉了第二個螢幕）就回 False。"""
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    if not work_area(x + w // 2, y + 20, nearest=False):
        return False
    user32.SetWindowPos(hwnd, HWND_TOPMOST, int(x), int(y), w, h, SWP_NOACTIVATE | SWP_SHOWWINDOW)
    return True


def set_region(hwnd, rects):
    """視窗只保留這幾塊（島、小圓、面板；實際像素、相對視窗左上角），其他地方的滑鼠會穿過去點到底下的視窗。
    空的＝整個藏起來。"""
    rgn = gdi32.CreateRectRgn(0, 0, 0, 0)
    for r in rects:
        one = gdi32.CreateRectRgn(*r)
        gdi32.CombineRgn(rgn, rgn, one, 2)   # 聯集
        gdi32.DeleteObject(one)
    user32.SetWindowRgn(hwnd, rgn, True)   # 成功後區域歸系統管，不用自己刪


def single_instance(name="LyricIsland.SingleInstance"):
    h = kernel32.CreateMutexW(None, False, name)
    return h if kernel32.GetLastError() != 183 else None   # 183：已經有一個在跑


def autostart_enabled(name="LyricIsland"):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, name)
            return True
    except OSError:
        return False


def set_autostart(on, name="LyricIsland"):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, f'"{sys.executable}"')
        else:
            try:
                winreg.DeleteValue(k, name)
            except OSError:
                pass


def message_box(text, title="歌詞靈動島"):
    user32.MessageBoxW(None, text, title, 0x40)



def exclude_from_capture(hwnd, on):
    """截圖、錄影都看不到這個視窗（WDA_EXCLUDEFROMCAPTURE）。毛玻璃要截島後面的畫面，不能截到島自己。"""
    return bool(user32.SetWindowDisplayAffinity(wt.HWND(hwnd), 0x11 if on else 0))
