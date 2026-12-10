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
user32.FindWindowW.restype = wt.HWND
gdi32.CreateRectRgn.restype = wt.HRGN
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]

GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW, WS_EX_APPWINDOW, WS_EX_NOACTIVATE, WS_EX_TOPMOST = 0x80, 0x40000, 0x8000000, 0x8
HWND_TOPMOST = wt.HWND(-1)
SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x10, 0x40
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def find_window(title):
    return user32.FindWindowW(None, title) or None


def make_overlay(hwnd):
    """不出現在工作列、點了不會搶走焦點、永遠在最上層；一開始整個視窗都不收滑鼠，等網頁回報島的位置。"""
    ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    ex = (ex | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST) & ~WS_EX_APPWINDOW
    user32.ShowWindow(hwnd, SW_HIDE)
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex)
    set_region(hwnd, None)
    user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)


def window_width(hwnd):
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.right - r.left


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


def follow_cursor(hwnd, box, snap):
    """按住滑鼠時視窗跟著游標移動，放開後回傳視窗最後的左上角。
    box：島展開後在視窗裡的範圍（實際像素）；snap：島的中心離螢幕正中間多近就吸過去（實際像素）。"""
    btn = 0x02 if user32.GetSystemMetrics(23) else 0x01   # 左右鍵對調時是右鍵
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    p = wt.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    ox, oy = p.x - r.left, p.y - r.top
    x, y, last = r.left, r.top, None
    flags = SWP_NOACTIVATE | 0x0001 | 0x0004   # 不改大小、不改前後順序
    while user32.GetAsyncKeyState(btn) & 0x8000:
        user32.GetCursorPos(ctypes.byref(p))
        x, y = _clamp(p.x - ox, p.y - oy, box, work_area(p.x, p.y))
        if (x, y) != last:
            user32.SetWindowPos(hwnd, None, x, y, 0, 0, flags)
            last = (x, y)
        time.sleep(0.008)
    # 放開時島在螢幕正中間附近就對齊正中間，離頂端很近就貼齊頂端
    wa = work_area(x + (box[0] + box[2]) // 2, y + box[1])
    cx = x + (box[0] + box[2]) // 2
    tx = x + ((wa[0] + wa[2]) // 2 - cx if abs(cx - (wa[0] + wa[2]) // 2) < snap else 0)
    ty = wa[1] if y - wa[1] < snap // 2 else y
    tx, ty = _clamp(tx, ty, box, wa)
    for i in range(1, 7):
        k = 1 - (1 - i / 6) ** 3
        user32.SetWindowPos(hwnd, None, round(x + (tx - x) * k), round(y + (ty - y) * k), 0, 0, flags)
        time.sleep(0.012)
    return tx, ty


def place_at(hwnd, x, y):
    """移到存下來的位置；那裡已經不在任何螢幕上（例如拔掉了第二個螢幕）就回 False。"""
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    if not work_area(x + w // 2, y + 20, nearest=False):
        return False
    user32.SetWindowPos(hwnd, HWND_TOPMOST, int(x), int(y), w, h, SWP_NOACTIVATE | SWP_SHOWWINDOW)
    return True


def set_region(hwnd, rect_px):
    """視窗只保留島那一塊（實際像素、相對視窗左上角），其他地方的滑鼠會穿過去點到底下的視窗。None＝整個藏起來。"""
    rgn = gdi32.CreateRectRgn(*rect_px) if rect_px else gdi32.CreateRectRgn(0, 0, 0, 0)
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
