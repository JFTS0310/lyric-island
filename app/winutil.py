"""直接呼叫 Windows API 的部分：透明、不出現在工作列、只有島那塊收滑鼠、開機啟動、只開一個。"""
import ctypes
import ctypes.wintypes as wt
import sys
import winreg

user32, gdi32, dwmapi, kernel32 = ctypes.windll.user32, ctypes.windll.gdi32, ctypes.windll.dwmapi, ctypes.windll.kernel32
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.GetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.SetWindowRgn.argtypes = [wt.HWND, wt.HRGN, wt.BOOL]
gdi32.CreateRectRgn.restype = wt.HRGN
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
dwmapi.DwmEnableBlurBehindWindow.argtypes = [wt.HWND, ctypes.c_void_p]

GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW, WS_EX_APPWINDOW, WS_EX_NOACTIVATE, WS_EX_TOPMOST = 0x80, 0x40000, 0x8000000, 0x8
HWND_TOPMOST = wt.HWND(-1)
SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x10, 0x40
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


class DWM_BLURBEHIND(ctypes.Structure):
    _fields_ = [("dwFlags", wt.DWORD), ("fEnable", wt.BOOL), ("hRgnBlur", wt.HRGN), ("fTransitionOnMaximized", wt.BOOL)]


def make_overlay(hwnd):
    """不出現在工作列、點了不會搶走焦點、永遠在最上層；再讓 DWM 照網頁的透明度畫視窗（透明的地方看得到桌面）。"""
    ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    ex = (ex | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST) & ~WS_EX_APPWINDOW
    user32.ShowWindow(hwnd, SW_HIDE)
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex)
    # 模糊區域給一塊空的區域：不會真的模糊，但 DWM 會照內容的 alpha 合成
    rgn = gdi32.CreateRectRgn(0, 0, -1, -1)
    bb = DWM_BLURBEHIND(0x1 | 0x2, True, rgn, False)
    dwmapi.DwmEnableBlurBehindWindow(hwnd, ctypes.byref(bb))
    gdi32.DeleteObject(rgn)
    set_region(hwnd, None)
    user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)


def window_width(hwnd):
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.right - r.left


def place_top_center(hwnd, w_px, h_px):
    """放在主螢幕最上面正中間（實際像素）。"""
    w, h = int(round(w_px)), int(round(h_px))
    sw = user32.GetSystemMetrics(0)
    user32.SetWindowPos(hwnd, HWND_TOPMOST, (sw - w) // 2, 0, w, h, SWP_NOACTIVATE | SWP_SHOWWINDOW)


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
