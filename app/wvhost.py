"""視窗外殼：自己開 Win32 視窗，裡面放 Windows 內建的 Edge 瀏覽器（WebView2）。

不用現成的 pywebview，因為它的兩種版本都不合用：
- WinForms 版的「透明」底下會墊一塊深灰
- Qt 版真的透明，但網頁鎖死在每秒 60 格（螢幕 100Hz 就會一頓一頓），而且每畫一格都要用 CPU 複製整個視窗
這裡的視窗加上 WS_EX_NOREDIRECTIONBITMAP（沒有底圖），網頁由顯示卡直接合成到桌面，照螢幕的更新率跑。

所有視窗和瀏覽器的操作都要在主執行緒做，其他執行緒用 Host.call() 排隊交過來。
"""
import concurrent.futures
import ctypes
import ctypes.wintypes as wt
import importlib.util
import json
import logging
import os
import queue
import sys
import time

import winutil

log = logging.getLogger(__name__)
user32, kernel32, ole32 = ctypes.windll.user32, ctypes.windll.kernel32, ctypes.windll.ole32

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD] + [ctypes.c_int] * 4 + \
    [wt.HWND, wt.HANDLE, wt.HINSTANCE, ctypes.c_void_p]
user32.CreateWindowExW.restype = wt.HWND
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.LoadCursorW.argtypes = [wt.HINSTANCE, ctypes.c_void_p]
user32.LoadCursorW.restype = wt.HANDLE
user32.LoadImageW.argtypes = [wt.HINSTANCE, wt.LPCWSTR, wt.UINT, ctypes.c_int, ctypes.c_int, wt.UINT]
user32.LoadImageW.restype = wt.HANDLE
user32.SendMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.GetDpiForWindow.argtypes = [wt.HWND]
user32.GetClientRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
user32.DestroyWindow.argtypes = [wt.HWND]
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND] + [ctypes.c_int] * 4 + [wt.UINT]

WM_MOVE, WM_SIZE, WM_SETFOCUS, WM_CLOSE, WM_ERASEBKGND = 0x3, 0x5, 0x7, 0x10, 0x14
WM_MOUSEACTIVATE, WM_DPICHANGED, WM_APP = 0x21, 0x2E0, 0x8000
WM_SETTINGCHANGE, WM_DISPLAYCHANGE, SPI_SETWORKAREA = 0x1A, 0x7E, 0x2F
WM_POWERBROADCAST, PBT_POWERSETTINGCHANGE = 0x218, 0x8013
WS_POPUP, WS_OVERLAPPEDWINDOW = 0x80000000, 0xCF0000
EX_TOPMOST, EX_TOOLWINDOW, EX_NOREDIRECTIONBITMAP, EX_NOACTIVATE = 0x8, 0x80, 0x200000, 0x8000000
# 島藏起來或被全螢幕視窗蓋住時，瀏覽器會以為沒人在看而停住，之後就叫不回來，所以關掉這個判斷
# AsyncDns：WebView2 自己查網址時，電腦的第一台 DNS 不回要等滿 1 秒才換第二台；關掉就用 Windows 的，開機快 1 秒
BROWSER_ARGS = ("--disable-features=CalculateNativeWinOcclusion,AsyncDns --disable-backgrounding-occluded-windows "
                "--disable-renderer-backgrounding --disable-background-timer-throttling")

PAGE_BG = (244, 245, 247), (27, 30, 37)   # 設定頁的底色，淺和深（index.html 的 html.appset --panel），標題列跟它一樣

# 網頁裡的 window.pywebview.api（名稱沿用舊版，網頁不用管是哪一種外殼）
BRIDGE = """(() => {
  if (window.top !== window) return;
  const wait = new Map(); let n = 0;
  const api = {};
  for (const name of %s) api[name] = (...args) => new Promise((ok, no) => {
    wait.set(++n, [ok, no]); chrome.webview.postMessage(JSON.stringify({ id: n, name, args }));
  });
  chrome.webview.addEventListener("message", e => {
    const w = wait.get(e.data.id); if (!w) return;
    wait.delete(e.data.id); e.data.err ? w[1](new Error(e.data.err)) : w[0](e.data.value);
  });
  window.pywebview = { api };
})()"""


class _WNDCLASS(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("style", wt.UINT), ("proc", WNDPROC), ("clsExtra", ctypes.c_int), ("wndExtra", ctypes.c_int),
                ("inst", wt.HINSTANCE), ("icon", wt.HICON), ("cursor", wt.HANDLE), ("bg", wt.HBRUSH), ("menu", wt.LPCWSTR),
                ("name", wt.LPCWSTR), ("iconSm", wt.HICON)]


def _lib_dir():
    """WebView2 的 DLL：打包後在 webview2 資料夾，開發時借用 pywebview 套件裡附的。"""
    if getattr(sys, "frozen", False):
        return os.path.join(sys._MEIPASS, "webview2")
    return os.path.join(importlib.util.find_spec("webview").submodule_search_locations[0], "lib")


class Host:
    def __init__(self, data_dir, icon=None):
        self._queue, self._windows, self._icon = queue.SimpleQueue(), {}, icon
        self.pool = concurrent.futures.ThreadPoolExecutor(16, "api")
        self.slow = concurrent.futures.ThreadPoolExecutor(1, "slow")   # 下載字體很久，自己排隊，不要占住換歌、設定、日曆的執行緒
        self.on_dead = None   # WebView2 整個當掉時叫一次
        ole32.OleInitialize(None)   # WebView2 要求主執行緒是 STA，要在載入 .NET 之前設
        self._proc = WNDPROC(self._wndproc)
        wc = _WNDCLASS(ctypes.sizeof(_WNDCLASS), 0, self._proc, 0, 0, None, None, user32.LoadCursorW(None, 32512), None, None,
                       "LyricIslandWindow", None)
        user32.RegisterClassExW(ctypes.byref(wc))
        # 收「排隊的工作」用的隱形視窗
        self._msg = user32.CreateWindowExW(0, "LyricIslandWindow", "", 0, 0, 0, 0, 0, wt.HWND(-3), None, None, None)

        import clr
        lib = _lib_dir()
        clr.AddReference(os.path.join(lib, "Microsoft.Web.WebView2.Core.dll"))
        clr.AddReference("System.Drawing")
        from Microsoft.Web.WebView2.Core import CoreWebView2Environment, CoreWebView2EnvironmentOptions
        native = os.path.join(lib, "runtimes", "win-x64", "native")
        CoreWebView2Environment.SetLoaderDllFolderPath(native if os.path.isdir(native) else lib)
        args = BROWSER_ARGS + (" --force-prefers-no-reduced-motion" if winutil.wants_motion() else "")
        self.env = self.wait(CoreWebView2Environment.CreateAsync(
            None, data_dir, CoreWebView2EnvironmentOptions(args, "zh-TW" if winutil.is_zh() else "en-US", None, False)))

    def wait(self, task):
        """在主執行緒等 .NET 的非同步工作做完。"""
        self.pump(lambda: task.IsCompleted)
        return task.Result

    def controller(self, parent):
        """建立網頁。上一次開的 WebView2 還沒關完、啟動參數又不同時會回 0x8007139F，最多等 15 秒。"""
        end = time.monotonic() + 15
        while True:
            try:
                return self.wait(self.env.CreateCoreWebView2ControllerAsync(parent))
            except Exception as e:  # noqa: BLE001
                if "0x8007139F" not in str(e) or time.monotonic() > end:
                    raise
                log.info("old webview2 still closing, retry")
                time.sleep(0.3)

    def pump(self, done, seconds=60):
        """在主執行緒等到 done() 是真的，等的時候照樣處理視窗訊息。一直沒好就放棄，不要卡住整個程式。"""
        msg, end = wt.MSG(), time.monotonic() + seconds
        while not done():
            if time.monotonic() > end:
                raise TimeoutError("no answer")
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
            time.sleep(0.001)

    def call(self, fn, *args):
        """從別的執行緒請主執行緒執行 fn，回傳 Future。"""
        fut = concurrent.futures.Future()
        self._queue.put((fut, fn, args))
        user32.PostMessageW(self._msg, WM_APP, 0, 0)
        return fut

    def run(self):
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def quit(self):
        def close():
            for w in list(self._windows.values()):
                try:
                    w.close()
                except Exception as e:  # noqa: BLE001
                    log.warning("close: %s", e)   # WebView2 已經當掉就關不了，還是要結束
            user32.PostQuitMessage(0)
        self.call(close)

    def _wndproc(self, hwnd, msg, wp, lp):
        try:
            if msg == WM_APP:
                while True:
                    try:
                        fut, fn, args = self._queue.get_nowait()
                    except queue.Empty:
                        return 0
                    try:
                        fut.set_result(fn(*args))
                    except Exception as e:  # noqa: BLE001
                        log.warning("ui call failed: %s", e)
                        fut.set_exception(e)
            win = self._windows.get(hwnd)
            if win:
                r = win.on_message(msg, wp, lp)
                if r is not None:
                    return r
        except Exception:  # noqa: BLE001
            log.exception("wndproc")
        return user32.DefWindowProcW(hwnd, msg, wp, lp)


class Window:
    """一個視窗＋一個網頁。overlay＝透明、置頂、不出現在工作列、點了不搶焦點（島）；否則是一般視窗（設定）。
    要在主執行緒建立。ratio 是一個網頁像素等於幾個螢幕像素。
    size 是網頁像素；overlay 不用給，由外面用 place() 指定要蓋住螢幕的哪一塊。on_screen：解析度、縮放或工作列變了。"""

    def __init__(self, host, title, size=None, overlay=False, api=None, trusted="", on_external=None, on_closed=None, on_screen=None):
        self.host, self.overlay, self.size = host, overlay, size
        self._api, self._trusted, self._on_external, self._on_closed, self._on_screen = api, trusted, on_external, on_closed, on_screen
        self.ctrl, self.focusable, self.dark = None, False, False   # dark：螢幕關著
        ex = EX_TOPMOST | EX_TOOLWINDOW | EX_NOREDIRECTIONBITMAP | EX_NOACTIVATE if overlay else 0
        cw = -0x80000000   # 一般視窗的位置交給 Windows 決定
        pos = (0, 0, 10, 10) if overlay else (cw, 0, 1100, 800)
        self.hwnd = user32.CreateWindowExW(ex, "LyricIslandWindow", title, WS_POPUP if overlay else WS_OVERLAPPEDWINDOW, *pos,
                                           None, None, None, None)
        host._windows[self.hwnd] = self
        if overlay:
            winutil.watch_display(self.hwnd)
        self._resize()
        if not overlay:
            winutil.keep_inside(self.hwnd)
        if host._icon and not overlay:
            for which, px in ((0, 16), (1, 32)):
                user32.SendMessageW(self.hwnd, 0x80, which, user32.LoadImageW(None, host._icon, 1, px, px, 0x10) or 0)

        from System import IntPtr
        from System.Drawing import Color
        self.ctrl = host.controller(IntPtr(self.hwnd))
        # 只照螢幕的縮放，不再乘上 Windows 的「文字大小」，不然島會比視窗大
        self.ctrl.ShouldDetectMonitorScaleChanges = False
        self.ctrl.RasterizationScale = self.ratio
        if overlay:
            self.ctrl.DefaultBackgroundColor = Color.Transparent
        else:
            winutil.paint_title(self.hwnd, *PAGE_BG)
        self._fit()
        self.ctrl.IsVisible = True
        self.core = self.ctrl.CoreWebView2
        s = self.core.Settings
        s.IsStatusBarEnabled = False
        s.AreDevToolsEnabled = bool(os.environ.get("LYRIC_DEBUG"))
        if overlay:
            s.AreDefaultContextMenusEnabled = s.IsZoomControlEnabled = s.AreBrowserAcceleratorKeysEnabled = False
        if api is not None:
            names = [n for n in dir(api) if not n.startswith("_") and callable(getattr(api, n))]
            self.core.WebMessageReceived += self._on_web_message
            host.wait(self.core.AddScriptToExecuteOnDocumentCreatedAsync(BRIDGE % json.dumps(names)))
        self.core.NewWindowRequested += self._on_new_window
        self.core.NavigationStarting += self._on_navigation
        self.core.ProcessFailed += self._on_process_failed

    # ---------- 給外面用的 ----------
    def load(self, url):
        self.core.Navigate(url)

    def map_folder(self, host, folder):
        """https://host/… 改由電腦上的資料夾供應（沒網路時用 exe 附的網頁，網址的網域不變，存的設定才會是同一份）。"""
        from Microsoft.Web.WebView2.Core import CoreWebView2HostResourceAccessKind
        self.core.SetVirtualHostNameToFolderMapping(host, folder, CoreWebView2HostResourceAccessKind.Allow)

    def unmap_folder(self, host):
        self.core.ClearVirtualHostNameToFolderMapping(host)

    def js(self, code):
        """在網頁裡執行（任何執行緒都可以呼叫），回傳 Future，結果是 JSON 解開後的值。"""
        out = concurrent.futures.Future()

        def start():
            from System import Action
            task = self.core.ExecuteScriptAsync(code)

            def done():
                try:
                    out.set_result(json.loads(task.Result or "null"))
                except Exception as e:  # noqa: BLE001
                    out.set_exception(e)
            task.GetAwaiter().OnCompleted(Action(done))
        self.host.call(start)
        return out

    def close(self):
        self.host._windows.pop(self.hwnd, None)
        if self.ctrl:
            self.ctrl.Close()
            self.ctrl = None
        user32.DestroyWindow(self.hwnd)
        if self._on_closed:
            self._on_closed()

    def place(self, left, top, right, bottom):
        """蓋住螢幕上的這一塊（實際像素）。要在主執行緒呼叫。"""
        user32.SetWindowPos(wt.HWND(self.hwnd), wt.HWND(-1), left, top, right - left, bottom - top, 0x10 | 0x40)
        self._rescale()

    # ---------- 視窗 ----------
    def _rescale(self):
        self.ratio = user32.GetDpiForWindow(self.hwnd) / 96
        if self.ctrl:
            self.ctrl.RasterizationScale = self.ratio
        self._fit()

    def _resize(self):
        self.ratio = user32.GetDpiForWindow(self.hwnd) / 96
        if not self.size:
            return
        w, h = (round(v * self.ratio) for v in self.size)
        user32.SetWindowPos(wt.HWND(self.hwnd), None, 0, 0, w, h, 0x2 | 0x4 | 0x10)   # 不動位置、前後順序、焦點

    def _fit(self):
        from System.Drawing import Rectangle
        r = wt.RECT()
        user32.GetClientRect(self.hwnd, ctypes.byref(r))
        if self.ctrl and r.right and r.bottom:
            self.ctrl.Bounds = Rectangle(0, 0, r.right, r.bottom)

    def on_message(self, msg, wp, lp):
        if msg == WM_SIZE:
            self._fit()
        elif msg == WM_MOVE and self.ctrl:
            self.ctrl.NotifyParentWindowPositionChanged()
        elif msg == WM_SETFOCUS and self.ctrl:
            from Microsoft.Web.WebView2.Core import CoreWebView2MoveFocusReason
            self.ctrl.MoveFocus(CoreWebView2MoveFocusReason.Programmatic)
        elif msg == WM_MOUSEACTIVATE and self.overlay and not self.focusable:
            return 3   # MA_NOACTIVATE
        elif msg == WM_DPICHANGED:
            if self.size and lp:   # 設定視窗：Windows 算好的位置和大小。自己改大小的話，在兩個螢幕交界會來回跳
                r = wt.RECT.from_address(lp)
                user32.SetWindowPos(wt.HWND(self.hwnd), None, r.left, r.top, r.right - r.left, r.bottom - r.top, 0x4 | 0x10)
            self._rescale()
            if self._on_screen:
                self._on_screen()
            return 0
        elif msg == WM_DISPLAYCHANGE or (msg == WM_SETTINGCHANGE and wp == SPI_SETWORKAREA):
            if self._on_screen:
                self._on_screen()
        elif msg == WM_POWERBROADCAST and wp == PBT_POWERSETTINGCHANGE and lp:
            off = winutil.display_off(lp)
            self.dark = self.dark if off is None else off
        elif msg == WM_SETTINGCHANGE and not self.overlay:   # 使用者在 Windows 換了深淺色
            winutil.paint_title(self.hwnd, *PAGE_BG)
        elif msg == WM_CLOSE:
            if not self.overlay and self.ctrl:   # 還沒建好就先不理，不然 WebView2 會一直等不到
                self.close()
            return 0
        elif msg == WM_ERASEBKGND and self.overlay:
            return 1

    # ---------- 瀏覽器事件 ----------
    def _on_web_message(self, sender, args):
        # 只理自己的網頁送來的
        if not str(args.Source).startswith(self._trusted):
            return
        m = json.loads(args.TryGetWebMessageAsString())

        def work():
            r = {"id": m["id"]}
            try:
                name = m["name"]
                if name.startswith("_"):
                    raise AttributeError(name)
                r["value"] = getattr(self._api, name)(*m["args"])
            except Exception as e:  # noqa: BLE001
                log.warning("api %s failed: %s", m.get("name"), e)
                r["err"] = str(e) or type(e).__name__
            body = json.dumps(r)
            self.host.call(lambda: self.ctrl and self.core.PostWebMessageAsJson(body))
        (self.host.slow if m.get("name") == "fonts" else self.host.pool).submit(work)

    def _on_new_window(self, sender, args):
        args.Handled = True
        if self._on_external:
            self._on_external(str(args.Uri))

    def _on_navigation(self, sender, args):
        # 島永遠只顯示自己的網頁，其他網址都不進去
        if self.overlay and not str(args.Uri).startswith(self._trusted):
            args.Cancel = True

    def _on_process_failed(self, sender, args):
        log.warning("webview process failed: %s", args.ProcessFailedKind)
        if "Browser" in str(args.ProcessFailedKind):
            dead, self.host.on_dead = self.host.on_dead, None   # 每個視窗都會通知，只處理一次
            if dead:
                dead()
        elif "Render" in str(args.ProcessFailedKind) and self.ctrl:
            self.core.Reload()
