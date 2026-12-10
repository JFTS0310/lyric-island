"""歌詞靈動島 電腦版。

開一個透明、永遠在最上層的視窗，載入網站（加 ?app）只顯示島和兩顆小圓；歌曲和播放位置讀 Windows 媒體控制。右下角系統匣的圖示可以開設定、切換選項、結束。

開發時：python lyric_island.py [--local]（--local 用 repo 裡的 index.html，不用網站上的）
"""
import ctypes
import functools
import http.server
import json
import logging
import os
import re
import sys
import threading
import time
import urllib.request
import webbrowser

# 一開始就讓整個程式用實際像素（每個螢幕各自的縮放），視窗大小、位置和滑鼠範圍才會對得上
try:
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except (AttributeError, OSError):
    pass

import pystray
from PIL import Image, ImageDraw

import winutil
import wvhost
from backdrop import Backdrop
from media import MediaWatcher

SITE = "https://jfts0310.github.io/lyric-island/"
WIN_W, WIN_H = 760, 440          # 視窗大小（網頁像素）；要裝得下最寬的島、兩顆小圓和面板
# LYRIC_DATA：開發用，換一個資料夾就可以跟平常開著的那個同時跑
DATA = os.environ.get("LYRIC_DATA") or os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "LyricIsland")
os.makedirs(DATA, exist_ok=True)
CFG_PATH = os.path.join(DATA, "config.json")
FROZEN = getattr(sys, "frozen", False)
RES = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

logging.basicConfig(filename=os.path.join(DATA, "log.txt"), level=logging.INFO, encoding="utf-8",
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")

cfg = {"hideIdle": True, "glass": True}
try:
    with open(CFG_PATH, encoding="utf-8") as f:
        cfg.update(json.load(f))
except (OSError, ValueError):
    pass


def save_cfg():
    with open(CFG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def local_server():
    """沒網路或加 --local 時，用 repo（或打包進 exe）裡的 index.html。固定 port，設定才會一直存在同一個地方。"""
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=RES)
    handler.log_message = lambda *a: None
    for port in (47893, 0):
        try:
            srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            return f"http://127.0.0.1:{srv.server_address[1]}/index.html"
        except OSError:
            continue
    raise RuntimeError("local server failed")


def base_url():
    if "--local" not in sys.argv:
        try:
            urllib.request.urlopen(SITE, timeout=4).close()
            return SITE
        except OSError as e:
            log.warning("site unreachable, using bundled page: %s", e)
    return local_server()


# 捷徑可以開的網址種類；其他的（例如 file:、會執行程式的）不開
LINK_OK = re.compile(r"^(https?|mailto|spotify|discord|obsidian|notion|vscode|line|msteams|zoommtg):", re.I)


def open_external(url):
    if not LINK_OK.match(str(url)):
        log.warning("link refused: %s", str(url)[:80])
        return False
    return webbrowser.open(url)


class Api:
    """網頁透過 window.pywebview.api 呼叫的函式，每次呼叫在各自的執行緒跑。名字前面有 _ 的網頁叫不到。"""

    def __init__(self, media):
        self._media, self._beat = media, None
        self._win = None
        self._rects, self._shape = [], None    # 網頁最後一次回報的範圍（網頁像素）
        self._bd = Backdrop()
        self._dragging = False
        self._move_lock = threading.Lock()
        self._seq = 0                          # 面板開關的順序編號，晚到的舊呼叫不理
        self._home = self._prev = None         # 面板為了不超出螢幕把視窗移開前的位置；開面板前在用的視窗
        self._open_settings = None

    def _px(self, v):
        return int(round(v * self._win.ratio))

    def media(self):
        return {"cfg": cfg, "track": self._media.snapshot()}

    def beat(self):
        # 網頁第一次要節奏時才開始擷取聲音。節奏效果目前關掉，打包時也沒放 beat.py 和它要的套件（見 build.ps1）
        if self._beat is None:
            from beat import BeatDetector
            self._beat = BeatDetector()
        return self._beat.snapshot()

    def control(self, cmd):
        return self._media.control(str(cmd))

    def seek(self, sec):
        return self._media.seek(sec)

    def regions(self, rects):
        """島、小圓、面板現在各佔哪一塊（網頁像素）；空的＝整個藏起來。"""
        self._rects = rects or []
        winutil.set_region(self._win.hwnd, [[self._px(v) for v in r] for r in self._rects])

    def glass(self, shape):
        """shape：[x0, y0, x1, y1, 模糊, 飽和度]（網頁像素）；None＝不用毛玻璃（實色背景或島藏起來）。"""
        self._shape = shape
        if shape and cfg["glass"]:
            self._bd.set_target((self._win.hwnd, [self._px(v) for v in shape[:4]], shape[4] * self._win.ratio, shape[5],
                                 self._win.ratio))
        else:
            self._bd.set_target(None)

    def backdrop(self, have):
        return self._bd.get(have)

    def _refresh(self):
        """毛玻璃開關或螢幕縮放變了：照最後一次回報的範圍重設一次。"""
        winutil.exclude_from_capture(self._win.hwnd, cfg["glass"])
        self.glass(self._shape)
        self.regions(self._rects)

    def drag(self, box):
        """網頁按住島拖曳超過一點點時呼叫：之後由程式讓視窗跟著游標，放開左鍵才回傳。
        box：島展開後在視窗裡的範圍（網頁像素），用來讓島展開後也整個在螢幕裡。"""
        if self._dragging:
            return False
        self._dragging = True
        try:
            with self._move_lock:
                self._home = None
                x, y = winutil.follow_cursor(self._win.hwnd, lambda: ([self._px(v) for v in box], self._win.ratio),
                                             self._px(48))
            cfg["pos"] = [x, y]
            save_cfg()
        finally:
            self._dragging = False
        return True

    def panel(self, seq, box):
        """小圓的面板開了（box＝面板的範圍，網頁像素）或關了（None）。開著時視窗拿得到鍵盤焦點（行程要打字）；
        一直等到使用者去點別的視窗才回傳 "outside"，網頁就把面板關掉。"""
        hwnd = self._win.hwnd
        with self._move_lock:
            if seq <= self._seq:
                return None
            self._seq = seq
            if box:
                if not self._win.focusable:
                    self._prev, self._win.focusable = winutil.foreground(), True
                    winutil.set_focusable(hwnd, True)
                home = winutil.fit_in_screen(hwnd, [self._px(v) for v in box])
                self._home = self._home or home
            else:
                # 使用者沒有跑去別的視窗的話，把焦點還給開面板前在用的那個
                if self._prev and winutil.foreground() == hwnd:
                    winutil.user32.SetForegroundWindow(self._prev)
                winutil.set_focusable(hwnd, False)
                self._prev, self._win.focusable = None, False
                if self._home:
                    winutil.slide(hwnd, *self._home)
                    self._home = None
                return None
        got = False
        winutil.clicked_outside(hwnd)   # 清掉「剛剛按過」的紀錄
        while self._seq == seq:
            time.sleep(0.03)
            fg = winutil.foreground()
            got = got or fg == hwnd
            # 拿到過焦點：焦點跑掉就算離開；沒拿到（例如被 Windows 擋下）：看滑鼠有沒有點在外面
            if (got and fg and fg != hwnd) or (not got and winutil.clicked_outside(hwnd)):
                return "outside"
        return None

    def open_link(self, url):
        self._prev = None   # 焦點要給瀏覽器，關面板時不要搶回來
        return open_external(url)

    def settings(self, section=""):
        """打開設定視窗，捲到指定的區塊。"""
        self._prev = None
        self._open_settings(section if re.fullmatch(r"[A-Za-z]*", str(section)) else "")


def tray_image():
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((4, 20, 60, 44), radius=12, fill=(20, 20, 22, 255), outline=(255, 255, 255, 200), width=2)
    for i, h in enumerate((6, 12, 8)):
        d.rectangle((40 + i * 5, 32 - h // 2, 42 + i * 5, 32 + h // 2), fill=(255, 255, 255, 255))
    d.rounded_rectangle((12, 28, 34, 36), radius=4, fill=(255, 255, 255, 230))
    return img


def main():
    if not winutil.single_instance("LyricIsland.SingleInstance" + (DATA if os.environ.get("LYRIC_DATA") else "").replace("\\", "/")):
        winutil.message_box("歌詞靈動島已經開著了，右下角系統匣找得到它的圖示。")
        return
    base = base_url()
    log.info("start, page %s", base)
    origin = re.match(r"https?://[^/]+/", base).group(0)
    icon_path = os.path.join(RES if FROZEN else os.path.dirname(os.path.abspath(__file__)), "icon.ico")
    try:
        host = wvhost.Host(os.path.join(DATA, "webview2"), icon_path if os.path.exists(icon_path) else None)
    except Exception:  # noqa: BLE001
        log.exception("webview2 init failed")
        winutil.message_box("開不起來：這台電腦沒有 Microsoft Edge WebView2 執行階段，或是版本太舊。\n"
                            "到 https://developer.microsoft.com/microsoft-edge/webview2/ 下載安裝後再開一次。")
        return

    def island_url():
        # 每次加不同的 v，才不會拿到快取裡的舊網頁（設定存在 localStorage，跟網址參數無關）
        return f"{base}?app=1&v={int(time.time())}"

    api = Api(MediaWatcher())
    island = wvhost.Window(host, "歌詞靈動島", (WIN_W, WIN_H), overlay=True, api=api, trusted=origin,
                           on_external=open_external, on_dpi=lambda: host.pool.submit(api._refresh))
    api._win = island
    winutil.set_region(island.hwnd, [])   # 網頁回報島在哪之前，整個視窗都不收滑鼠
    pos = cfg.get("pos")
    if not (pos and winutil.place_at(island.hwnd, *pos)):
        winutil.place_top_center(island.hwnd)
    api._refresh()
    island.load(island_url())

    settings = {"win": None}

    def show_settings(section=""):
        # 在主執行緒跑
        w = settings["win"]
        if w is None:
            w = settings["win"] = wvhost.Window(host, "歌詞靈動島 設定", (1100, 860), on_external=open_external,
                                                on_closed=lambda: settings.update(win=None))
            # 第一次載入完再捲到指定的區塊
            first = [goto(section)]
            w.core.NavigationCompleted += lambda *_: first and w.js(first.pop())
            w.load(f"{base}?v={int(time.time())}")
        elif section:
            w.js(goto(section))
        winutil.user32.ShowWindow(w.hwnd, 9)
        winutil.user32.SetForegroundWindow(w.hwnd)

    def goto(section):
        return f"setTimeout(() => document.getElementById('{section}')?.scrollIntoView({{block:'start'}}), 300)" if section else ""

    api._open_settings = lambda section="": host.call(show_settings, section)

    if os.environ.get("LYRIC_DEBUG"):
        # 開發用：DATA 底下的檔案當開關。eval＝把內容當 JS 在島上跑一次，結果寫進 eval.out（seteval＝在設定視窗跑）；
        # shot 存在時暫時讓截圖看得到島（毛玻璃停在最後一張）
        def debug_watch():
            shot = False
            while True:
                time.sleep(0.1)
                for name, w in (("eval", island), ("seteval", settings["win"])):
                    f = os.path.join(DATA, name)
                    if w and os.path.exists(f):
                        time.sleep(0.05)
                        with open(f, encoding="utf-8") as fh:
                            code = fh.read()
                        os.remove(f)
                        try:
                            out = json.dumps(w.js(code).result(10), ensure_ascii=False)
                        except Exception as e:  # noqa: BLE001
                            out = f"error {e!r}"
                        with open(f + ".out", "w", encoding="utf-8") as fh:
                            fh.write(out)
                on = os.path.exists(os.path.join(DATA, "shot"))
                if on != shot:
                    shot = api._bd.paused = on
                    winutil.exclude_from_capture(island.hwnd, cfg["glass"] and not on)
        threading.Thread(target=debug_watch, daemon=True).start()

    def toggle_glass(icon, item):
        cfg["glass"] = not cfg["glass"]
        save_cfg()
        api._refresh()

    def to_top_center(icon, item):
        cfg.pop("pos", None)
        save_cfg()
        winutil.place_top_center(island.hwnd)

    def toggle_hide(icon, item):
        cfg["hideIdle"] = not cfg["hideIdle"]
        save_cfg()

    def toggle_auto(icon, item):
        winutil.set_autostart(not winutil.autostart_enabled())

    def quit_app(icon, item):
        icon.stop()
        host.quit()

    menu = pystray.Menu(
        pystray.MenuItem("開啟設定（換樣式、字體、行程、捷徑）", lambda *_: api._open_settings(), default=True),
        pystray.MenuItem("島回到螢幕正上方", to_top_center),
        pystray.MenuItem("沒在播放時隱藏島", toggle_hide, checked=lambda i: cfg["hideIdle"]),
        pystray.MenuItem("毛玻璃（開著時截圖、錄影看不到島）", toggle_glass, checked=lambda i: cfg["glass"]),
        pystray.MenuItem("開機自動啟動", toggle_auto, checked=lambda i: winutil.autostart_enabled(), enabled=FROZEN),
        pystray.MenuItem("重新載入", lambda *_: host.call(island.load, island_url())),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("結束", quit_app),
    )
    icon = pystray.Icon("LyricIsland", tray_image(), "歌詞靈動島", menu)
    threading.Thread(target=icon.run, name="tray", daemon=True).start()

    host.run()
    try:
        icon.stop()
    except Exception:  # noqa: BLE001
        pass
    log.info("exit")
    os._exit(0)   # 還有執行緒在等（毛玻璃、面板），直接結束


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log.exception("crash")
        winutil.message_box("歌詞靈動島發生錯誤，詳細內容在\n" + os.path.join(DATA, "log.txt"))
        raise
