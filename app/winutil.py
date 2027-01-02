"""直接呼叫 Windows API 的部分：透明、不出現在工作列、只有島那塊收滑鼠、開機啟動、只開一個。"""
import ctypes
import ctypes.wintypes as wt
import sys
import time
import uuid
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
user32.GetWindow.argtypes, user32.GetWindow.restype = [wt.HWND, wt.UINT], wt.HWND
user32.IsWindowVisible.argtypes = user32.IsIconic.argtypes = [wt.HWND]
user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
gdi32.CombineRgn.argtypes = [wt.HRGN, wt.HRGN, wt.HRGN, ctypes.c_int]
gdi32.CreateRectRgn.restype = wt.HRGN
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]

GWL_EXSTYLE = -20
WS_EX_TRANSPARENT, WS_EX_LAYERED = 0x20, 0x80000
WS_EX_TOOLWINDOW, WS_EX_APPWINDOW, WS_EX_NOACTIVATE, WS_EX_TOPMOST = 0x80, 0x40000, 0x8000000, 0x8
user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]


user32.MonitorFromPoint.argtypes = [wt.POINT, wt.DWORD]
user32.MonitorFromPoint.restype = wt.HMONITOR
user32.MonitorFromRect.argtypes = [ctypes.POINTER(wt.RECT), wt.DWORD]
user32.MonitorFromRect.restype = wt.HMONITOR
user32.GetMonitorInfoW.argtypes = [wt.HMONITOR, ctypes.c_void_p]


def work_area(x, y, full=False):
    """(x, y) 那個螢幕（不在任何螢幕上就找最近的）扣掉工作列的範圍 (左, 上, 右, 下)。full：連工作列一起。"""
    m = user32.MonitorFromPoint(wt.POINT(int(x), int(y)), 2)
    mi = _MONITORINFO(ctypes.sizeof(_MONITORINFO))
    user32.GetMonitorInfoW(m, ctypes.byref(mi))
    w = mi.rcMonitor if full else mi.rcWork
    return w.left, w.top, w.right, w.bottom


def cursor():
    p = wt.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def foreground():
    return user32.GetForegroundWindow()


def set_focusable(hwnd, on):
    """on：視窗可以拿到鍵盤焦點（面板裡要打字），並馬上拿；off：變回點了不搶焦點。"""
    ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex & ~WS_EX_NOACTIVATE if on else ex | WS_EX_NOACTIVATE)
    if on:
        user32.SetForegroundWindow(hwnd)


def set_through(hwnd, on):
    """on：整個視窗不收滑鼠（看得到、點不到，直接點到底下的視窗）。LAYERED 要跟 TRANSPARENT 一起才穿得過別的程式的視窗，
    一開始就要設成完全不透明，不然整個視窗會看不見。"""
    ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    if on and not ex & WS_EX_LAYERED:
        user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED)
        user32.SetLayeredWindowAttributes(hwnd, 0, 255, 2)
        ex |= WS_EX_LAYERED
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex | WS_EX_TRANSPARENT if on else ex & ~WS_EX_TRANSPARENT)


class _LASTINPUT(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]


def idle_seconds():
    """多久沒有動滑鼠、鍵盤（秒）。"""
    li = _LASTINPUT(ctypes.sizeof(_LASTINPUT))
    user32.GetLastInputInfo(ctypes.byref(li))
    return ((kernel32.GetTickCount() - li.dwTime) & 0xFFFFFFFF) / 1000


def presenting():
    """Windows 說現在不該跳通知：全螢幕程式（2）、全螢幕遊戲（3）、簡報模式（4）。"""
    state = ctypes.c_int(0)
    try:
        return ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) == 0 and state.value in (2, 3, 4)
    except (AttributeError, OSError):
        return False


def display_needed():
    """有程式要螢幕一直亮著（播影片、視訊會議、簡報）。Windows 自己的螢幕保護程式也是看這個決定要不要出現。"""
    flags = wt.ULONG(0)
    try:
        return ctypes.windll.powrprof.CallNtPowerInformation(16, None, 0, ctypes.byref(flags), 4) == 0 and bool(flags.value & 2)   # SystemExecutionState、ES_DISPLAY_REQUIRED
    except (AttributeError, OSError):
        return False


def locked():
    """鎖定畫面、換別人登入、遠端桌面斷線、Windows 的螢幕保護程式在跑：這時候畫什麼都沒有人看得到。"""
    state = ctypes.c_int(0)
    try:
        return ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) == 0 and state.value == 1
    except (AttributeError, OSError):
        return False


def secured():
    """真的鎖住了，要輸入密碼才進得來。螢幕保護程式在跑不算，它不一定會要密碼。"""
    saver = wt.BOOL(False)
    user32.SystemParametersInfoW(0x72, 0, ctypes.byref(saver), 0)   # SPI_GETSCREENSAVERRUNNING
    return locked() and not saver.value


def remote():
    """現在是用遠端桌面連進來的。"""
    return bool(user32.GetSystemMetrics(0x1000))   # SM_REMOTESESSION


def lock():
    """鎖住電腦，跟 Win＋L 一樣。遠端桌面連進來時不鎖，連線的人會被擋在外面。回傳有沒有去鎖。"""
    return not remote() and bool(user32.LockWorkStation())


def watch_display(hwnd):
    """螢幕關掉、打開時，這個視窗會收到 WM_POWERBROADCAST（見 display_off）。"""
    guid = (ctypes.c_ubyte * 16).from_buffer_copy(DISPLAY_STATE)
    user32.RegisterPowerSettingNotification.argtypes = [wt.HANDLE, ctypes.c_void_p, wt.DWORD]
    user32.RegisterPowerSettingNotification.restype = wt.HANDLE
    user32.RegisterPowerSettingNotification(hwnd, guid, 0)


DISPLAY_STATE = uuid.UUID("2b84c20e-ad23-4ddf-93db-05ffbd7efca5").bytes_le   # GUID_SESSION_DISPLAY_STATUS：這個登入的人看的螢幕


def display_off(lp):
    """WM_POWERBROADCAST 帶來的內容：螢幕關了嗎。不是在說螢幕就回 None。用遠端桌面連進來時，這台自己的螢幕關著也沒關係。"""
    if ctypes.string_at(lp, 16) != DISPLAY_STATE:
        return None
    if remote():
        return False
    return ctypes.string_at(lp + 20, 1) == b"\0"   # 0 關、1 開、2 變暗


def mouse_down():
    return any(user32.GetAsyncKeyState(k) & 0x8000 for k in (1, 2, 4))


def clicked_outside(hwnd):
    """滑鼠左鍵剛在這個視窗以外的地方按下。"""
    if not user32.GetAsyncKeyState(0x02 if user32.GetSystemMetrics(23) else 0x01) & 0x8001:
        return False
    p = wt.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return user32.GetAncestor(user32.WindowFromPoint(p), 2) != hwnd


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
    if kernel32.GetLastError() != 183:
        return h
    kernel32.CloseHandle(wt.HANDLE(h))   # 已經有一個在跑。不關的話，等那一個結束了這個名字也還在，永遠輪不到這個
    return None


def running(name="LyricIsland.SingleInstance"):
    """有沒有一個正在跑（只看，不佔位子）。"""
    kernel32.OpenMutexW.restype, kernel32.OpenMutexW.argtypes = wt.HANDLE, [wt.DWORD, wt.BOOL, wt.LPCWSTR]
    h = kernel32.OpenMutexW(0x100000, False, name)
    if h:
        kernel32.CloseHandle(wt.HANDLE(h))
    return bool(h)


def wait_pid(pid, seconds):
    """等某個程序結束；已經不在就馬上回來。"""
    kernel32.OpenProcess.restype, kernel32.WaitForSingleObject.argtypes = wt.HANDLE, [wt.HANDLE, wt.DWORD]
    h = kernel32.OpenProcess(0x100000, False, pid)   # SYNCHRONIZE
    if h:
        kernel32.WaitForSingleObject(h, int(seconds * 1000))
        kernel32.CloseHandle(wt.HANDLE(h))


def end(code=0):
    """馬上結束整個程式。用 os._exit 的話 .NET 要收尾，視窗都關了還會多等 2 秒，更新和關掉馬上再開都會卡在那裡。"""
    kernel32.GetCurrentProcess.restype, kernel32.TerminateProcess.argtypes = wt.HANDLE, [wt.HANDLE, wt.UINT]
    kernel32.TerminateProcess(kernel32.GetCurrentProcess(), code)


def open_event(name):
    """同名的 Windows 事件：第二次執行 exe 時用它通知已經開著的那個。回傳 (事件, 之前就有了沒)。"""
    h = kernel32.CreateEventW(None, False, False, name)
    return h, kernel32.GetLastError() == 183


def event_there(name):
    """有沒有這個名字的事件（只看，不建立）。"""
    kernel32.OpenEventW.restype, kernel32.OpenEventW.argtypes = wt.HANDLE, [wt.DWORD, wt.BOOL, wt.LPCWSTR]
    h = kernel32.OpenEventW(0x100000, False, name)
    if h:
        kernel32.CloseHandle(wt.HANDLE(h))
    return bool(h)


def set_event(h):
    kernel32.SetEvent(h)


def keep_on_top(hwnd):
    """有時 Windows 會把置頂的視窗排到一般視窗後面，記號還在、順序卻錯了。上面有一般視窗的話就回到最上面，回傳有沒有動。"""
    if not user32.IsWindowVisible(hwnd) or not user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE) & WS_EX_TOPMOST:
        return False
    x, cloaked = user32.GetWindow(hwnd, 3), ctypes.c_int()   # GW_HWNDPREV：往上一層一層看
    while x:
        if user32.IsWindowVisible(x) and not user32.IsIconic(x) and not user32.GetWindowLongPtrW(x, GWL_EXSTYLE) & WS_EX_TOPMOST:
            r = wt.RECT()
            user32.GetWindowRect(x, ctypes.byref(r))
            ctypes.windll.dwmapi.DwmGetWindowAttribute(wt.HWND(x), 14, ctypes.byref(cloaked), 4)   # 在別的虛擬桌面、看不到的不算
            if r.right - r.left > 1 and r.bottom - r.top > 1 and not cloaked.value:
                user32.SetWindowPos(wt.HWND(hwnd), wt.HWND(-1), 0, 0, 0, 0, 0x1 | 0x2 | 0x10)
                return True
        x = user32.GetWindow(x, 3)
    return False


def wants_motion():
    """使用者自己的 Windows 設定有沒有開動畫。用遠端桌面連進來時系統會暫時關掉，網頁就以為使用者不想看，所以要看登錄檔裡他自己的設定。"""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop") as k:
            return bool(winreg.QueryValueEx(k, "UserPreferencesMask")[0][4] & 2)
    except (OSError, IndexError, TypeError):
        return False


def dark_apps():
    """Windows 的「應用程式模式」是不是深色。"""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return not winreg.QueryValueEx(k, "AppsUseLightTheme")[0]
    except OSError:
        return False


def paint_title(hwnd, light, dark):
    """標題列跟著深淺（20），底色換成給的那個（35，Windows 11 才有；10 聽不懂，用系統的深色或淺色）。"""
    d = dark_apps()
    r, g, b = dark if d else light
    for attr, v in ((20, int(d)), (35, r | g << 8 | b << 16)):
        ctypes.windll.dwmapi.DwmSetWindowAttribute(wt.HWND(hwnd), attr, ctypes.byref(ctypes.c_int(v)), 4)


def bring_back(hwnd):
    """視窗的標題列不在任何一個螢幕上（拔掉螢幕、遠端桌面換解析度之後會這樣），就搬回主螢幕中間。"""
    r, area = wt.RECT(), wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    bar = wt.RECT(r.left + 60, r.top, r.right - 60, r.top + 30)
    if user32.IsIconic(hwnd) or user32.MonitorFromRect(ctypes.byref(bar), 0):
        return False
    user32.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0)   # SPI_GETWORKAREA
    w, h = min(r.right - r.left, area.right - area.left), min(r.bottom - r.top, area.bottom - area.top)
    user32.SetWindowPos(hwnd, None, (area.left + area.right - w) // 2, (area.top + area.bottom - h) // 2, w, h, 0x4 | 0x10)
    return True


def inside(win, area):
    """視窗 (x, y, 寬, 高) 超出工作區 (左, 上, 右, 下) 就挪進來，比工作區大就縮小。"""
    x, y, w, h = win
    w, h = min(w, area[2] - area[0]), min(h, area[3] - area[1])
    return max(area[0], min(x, area[2] - w)), max(area[1], min(y, area[3] - h)), w, h


def keep_inside(hwnd):
    """剛建好的視窗整個放進它在的那個螢幕。"""
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    was = (r.left, r.top, r.right - r.left, r.bottom - r.top)
    now = inside(was, work_area((r.left + r.right) // 2, r.top))
    if now != was:
        user32.SetWindowPos(wt.HWND(hwnd), None, *now, 0x4 | 0x10)


def wait_event(h):
    return kernel32.WaitForSingleObject(h, 0xFFFFFFFF) == 0


def is_zh():
    """Windows 的介面語言是不是中文。"""
    return kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x04


def autostart_enabled(name="LyricIsland"):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, name)
            return True
    except OSError:
        return False


def set_autostart(on, name="LyricIsland", exe=None):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, f'"{exe or sys.executable}"')
        else:
            try:
                winreg.DeleteValue(k, name)
            except OSError:
                pass


def clipboard_text():
    """剪貼簿裡的文字，沒有文字就是空字串。"""
    user32.GetClipboardData.restype = wt.HANDLE
    kernel32.GlobalLock.argtypes, kernel32.GlobalLock.restype = [wt.HANDLE], ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wt.HANDLE]
    for _ in range(10):   # 別的程式剛好在用剪貼簿時會打不開，等一下再試
        if user32.OpenClipboard(None):
            break
        time.sleep(0.03)
    else:
        return ""
    try:
        h = user32.GetClipboardData(13)
        p = h and kernel32.GlobalLock(h)
        if not p:
            return ""
        try:
            return ctypes.wstring_at(p)
        finally:
            kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()


def set_clipboard_text(text):
    """把文字放進剪貼簿。"""
    data = ctypes.create_unicode_buffer(text)
    kernel32.GlobalAlloc.argtypes, kernel32.GlobalAlloc.restype = [wt.UINT, ctypes.c_size_t], wt.HANDLE
    kernel32.GlobalLock.argtypes, kernel32.GlobalLock.restype = [wt.HANDLE], ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = kernel32.GlobalFree.argtypes = [wt.HANDLE]
    user32.SetClipboardData.argtypes, user32.SetClipboardData.restype = [wt.UINT, wt.HANDLE], wt.HANDLE
    for _ in range(10):   # 別的程式剛好在用剪貼簿時會打不開，等一下再試
        if user32.OpenClipboard(None):
            break
        time.sleep(0.03)
    else:
        return False
    try:
        user32.EmptyClipboard()
        h = kernel32.GlobalAlloc(2, ctypes.sizeof(data))   # 2：GMEM_MOVEABLE，剪貼簿只收這種
        p = h and kernel32.GlobalLock(h)
        if not p:
            return False
        ctypes.memmove(p, data, ctypes.sizeof(data))
        kernel32.GlobalUnlock(h)
        if user32.SetClipboardData(13, h):   # 成功的話記憶體歸 Windows 管
            return True
        kernel32.GlobalFree(h)
        return False
    finally:
        user32.CloseClipboard()


def refresh_autostart(name="LyricIsland"):
    """已經開了開機啟動、但記的是別的位置的 exe：改成現在這個。"""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            old = winreg.QueryValueEx(k, name)[0]
        if old != f'"{sys.executable}"':
            set_autostart(True, name)
    except OSError:
        pass


def message_box(text, title="歌詞靈動島"):
    user32.MessageBoxW(None, text, title, 0x40)


def ask(text, title="歌詞靈動島"):
    """是／否／取消，一開始停在「否」。回傳 True、False，取消或關掉回 None。"""
    return {6: True, 7: False}.get(user32.MessageBoxW(None, text, title, 0x3 | 0x20 | 0x100 | 0x10000 | 0x40000))   # 問號、跳到最前面


def exclude_from_capture(hwnd, on):
    """截圖、錄影都看不到這個視窗（WDA_EXCLUDEFROMCAPTURE）。毛玻璃要截島後面的畫面，不能截到島自己。"""
    return bool(user32.SetWindowDisplayAffinity(wt.HWND(hwnd), 0x11 if on else 0))
