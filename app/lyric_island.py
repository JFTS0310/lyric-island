"""歌詞靈動島 電腦版。

開一個透明、永遠在最上層的視窗，載入網站（加 ?app）只顯示島；歌曲和播放位置讀 Windows 媒體控制，
節奏聽電腦正在播的聲音。右下角系統匣的圖示可以開設定、切換選項、結束。

開發時：python lyric_island.py [--local]（--local 用 repo 裡的 index.html，不用網站上的）
"""
import ctypes
import functools
import http.server
import json
import logging
import os
import sys
import threading
import time
import urllib.request

# 一開始就讓整個程式用實際像素（每個螢幕各自的縮放），視窗大小、位置和滑鼠範圍才會對得上
try:
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except (AttributeError, OSError):
    pass

import webview
import pystray
from PIL import Image, ImageDraw

import winutil
from backdrop import Backdrop
from beat import BeatDetector
from media import MediaWatcher

SITE = "https://jfts0310.github.io/lyric-island/"
WIN_W, WIN_H = 760, 400          # 視窗大小（未縮放的像素）；要裝得下展開後最大的島和節奏效果
DATA = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "LyricIsland")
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


class Api:
    """網頁透過 window.pywebview.api 呼叫的函式。屬性名稱前面加 _，pywebview 才不會把它們也開放給網頁。"""

    def __init__(self, media):
        self._media, self._beat = media, None
        self._hwnd = None
        self._ratio = 1.0          # 一個網頁像素是幾個螢幕像素（系統縮放 × 文字大小設定）
        self._last_region = None
        self._last_glass = None
        self._bd = Backdrop()
        self._dragging = False

    def media(self):
        return {"cfg": cfg, "track": self._media.snapshot()}

    def beat(self):
        # 網頁第一次要節奏時才開始擷取聲音（節奏效果關掉時就完全不擷取）
        if self._beat is None:
            self._beat = BeatDetector()
        return self._beat.snapshot()

    def control(self, cmd):
        return self._media.control(str(cmd))

    def seek(self, sec):
        return self._media.seek(sec)

    def glass(self, shape):
        """shape：[x0, y0, x1, y1, 模糊]（網頁像素）；None＝不用毛玻璃（實色背景或島藏起來）。"""
        self._last_glass = shape
        if self._hwnd and shape and cfg["glass"]:
            px = [int(round(v * self._ratio)) for v in shape[:4]]
            self._bd.set_target((self._hwnd, px, shape[4] * self._ratio, self._ratio))
        else:
            self._bd.set_target(None)
        return True

    def drag(self, box):
        """網頁按住島拖曳超過一點點時呼叫：之後由程式讓視窗跟著游標，放開左鍵才回傳。
        box：島展開後在視窗裡的範圍（網頁像素），用來讓島展開後也整個在螢幕裡。"""
        if not self._hwnd or self._dragging:
            return False
        self._dragging = True
        try:
            px = [int(round(v * self._ratio)) for v in box]
            x, y = winutil.follow_cursor(self._hwnd, px, int(48 * self._ratio))
            cfg["pos"] = [x, y]
            save_cfg()
        finally:
            self._dragging = False
        return True

    def backdrop(self, have):
        # pywebview 每次呼叫各開一條執行緒，這裡等一下不會卡住別的呼叫
        return self._bd.get(have)

    def _apply_glass_cfg(self):
        if self._hwnd:
            winutil.exclude_from_capture(self._hwnd, cfg["glass"])
        self.glass(self._last_glass)

    def region(self, rect, dpr):
        self._last_region = (rect, dpr)
        if self._hwnd:
            px = [int(round(v * self._ratio)) for v in rect] if rect else None
            winutil.set_region(self._hwnd, px)
        return True


def share_qt_profile():
    """pywebview 的 Qt 版每個視窗都開一個同名、同資料夾的瀏覽器設定檔，第二個視窗（設定）會整個空白。
    改成同名的共用一個，設定視窗和島也才會讀到同一份 localStorage。"""
    import qtpy.QtWebEngineWidgets as qw
    orig, cache = qw.QWebEngineProfile, {}

    def profile(*args):
        if not args:
            return orig()
        if args[0] not in cache:
            cache[args[0]] = orig(*args)
        return cache[args[0]]
    qw.QWebEngineProfile = profile


def tray_image():
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((4, 20, 60, 44), radius=12, fill=(20, 20, 22, 255), outline=(255, 255, 255, 200), width=2)
    for i, h in enumerate((6, 12, 8)):
        d.rectangle((40 + i * 5, 32 - h // 2, 42 + i * 5, 32 + h // 2), fill=(255, 255, 255, 255))
    d.rounded_rectangle((12, 28, 34, 36), radius=4, fill=(255, 255, 255, 230))
    return img


def main():
    if not winutil.single_instance():
        winutil.message_box("歌詞靈動島已經開著了，右下角系統匣找得到它的圖示。")
        return
    base = base_url()
    log.info("start, page %s", base)
    api = Api(MediaWatcher())
    sep = "&" if "?" in base else "?"

    def island_url():
        # 每次加不同的 v，才不會拿到快取裡的舊網頁（設定存在 localStorage，跟網址參數無關）
        return f"{base}{sep}app=1&v={int(time.time())}"

    island = webview.create_window("歌詞靈動島", island_url(), js_api=api, width=WIN_W, height=WIN_H,
                                   frameless=True, transparent=True, on_top=True, focus=False, resizable=False,
                                   easy_drag=False, shadow=False)
    settings = {"win": None}

    def on_loaded():
        try:
            hwnd = winutil.find_window("歌詞靈動島")
            if not hwnd:
                log.warning("island window not found")
                return
            api._hwnd = hwnd
            winutil.make_overlay(hwnd)
            # 網頁一個像素是幾個螢幕像素，用網頁實際的寬度換算
            iw = float(island.evaluate_js("innerWidth") or 0)
            if iw > 0:
                api._ratio = winutil.window_width(hwnd) / iw
            pos = cfg.get("pos")
            if not (pos and winutil.place_at(hwnd, *pos)):
                winutil.place_top_center(hwnd)
            log.info("ratio %.3f", api._ratio)
            if api._last_region:
                api.region(*api._last_region)
            api._apply_glass_cfg()
        except Exception:  # noqa: BLE001
            log.exception("overlay setup failed")

    island.events.loaded += on_loaded

    if os.environ.get("LYRIC_DEBUG"):
        # 開發用：每 3 秒把網頁的狀態寫進 log.txt
        def dump():
            js = ("JSON.stringify({idle, playing, cls: island.className, cfg: appCfg, paused: spPausedSince, cur, t: +t.toFixed(1),"
                  " track: spTrack && spTrack.name, lyr: spTrack && spTrack.lyrics, live: LIVE.on, e: LIVE.e, bd: BD.v, bdOn: BD.on, bins: BD.on && BD.img ? bdBins().map(c => c.map(Math.round).join(',')).join(' ') : '', reg: regKey, err: window.__err || ''})")
            while True:
                time.sleep(3)
                try:
                    log.info("page %s", island.evaluate_js(js))
                except Exception as e:  # noqa: BLE001
                    log.info("page ? %s", e)
        threading.Thread(target=dump, daemon=True).start()

    def open_settings(*_):
        w = settings["win"]
        if w is not None:
            try:
                w.restore(); w.show()
                return
            except Exception:  # noqa: BLE001
                settings["win"] = None
        w = webview.create_window("歌詞靈動島 設定", base, width=1100, height=860)
        w.events.closed += lambda: settings.update(win=None)
        settings["win"] = w

    if os.environ.get("LYRIC_DEBUG") == "settings":
        threading.Timer(8, open_settings).start()

    def toggle_glass(icon, item):
        cfg["glass"] = not cfg["glass"]
        save_cfg()
        api._apply_glass_cfg()

    if os.environ.get("LYRIC_DEBUG"):
        # 開發用：%APPDATA%\LyricIsland\shot 這個檔案存在時，暫時讓截圖看得到島（毛玻璃停在最後一張），方便檢查畫面
        def shot_watch():
            flag = os.path.join(DATA, "shot")
            while True:
                time.sleep(0.2)
                if os.path.exists(flag) and api._hwnd:
                    api._bd.paused = True
                    winutil.exclude_from_capture(api._hwnd, False)
                    while os.path.exists(flag):
                        time.sleep(0.2)
                    winutil.exclude_from_capture(api._hwnd, cfg["glass"])
                    api._bd.paused = False
        threading.Thread(target=shot_watch, daemon=True).start()

        # 開發用：%APPDATA%\LyricIsland\perf 存在時展開再收起一次，量網頁每格畫面的間隔寫進 log
        def perf_watch():
            flag = os.path.join(DATA, "perf")
            js = ("(async()=>{const ts=[];let run=true;const f=t=>{ts.push(t);if(run)requestAnimationFrame(f)};requestAnimationFrame(f);"
                  "setOpen(true);await new Promise(r=>setTimeout(r,900));setOpen(false);await new Promise(r=>setTimeout(r,900));run=false;"
                  "const d=ts.slice(1).map((t,i)=>t-ts[i]);window.__perf=JSON.stringify({n:d.length,avg:+(d.reduce((a,b)=>a+b,0)/d.length).toFixed(1),"
                  "max:Math.round(Math.max(...d)),over25:d.filter(x=>x>25).length})})();1")
            while True:
                time.sleep(0.2)
                if os.path.exists(flag):
                    island.evaluate_js("window.__perf=null;" + js)
                    time.sleep(2.2)
                    log.info("perf %s", island.evaluate_js("window.__perf"))
                    os.remove(flag)
        threading.Thread(target=perf_watch, daemon=True).start()

        # 開發用：%APPDATA%\LyricIsland\eval 檔的內容當 JS 在島上跑一次（做實驗用）
        def eval_watch():
            flag = os.path.join(DATA, "eval")
            while True:
                time.sleep(0.3)
                if os.path.exists(flag):
                    with open(flag, encoding="utf-8") as f:
                        code = f.read()
                    os.remove(flag)
                    log.info("eval %s", island.evaluate_js(code))
        threading.Thread(target=eval_watch, daemon=True).start()

    def to_top_center(icon, item):
        cfg.pop("pos", None)
        save_cfg()
        if api._hwnd:
            winutil.place_top_center(api._hwnd)

    def toggle_hide(icon, item):
        cfg["hideIdle"] = not cfg["hideIdle"]
        save_cfg()

    def toggle_auto(icon, item):
        winutil.set_autostart(not winutil.autostart_enabled())

    def reload(*_):
        island.load_url(island_url())

    def quit_app(icon, item):
        icon.stop()
        for w in list(webview.windows):
            try:
                w.destroy()
            except Exception:  # noqa: BLE001
                pass

    menu = pystray.Menu(
        pystray.MenuItem("開啟設定（換樣式、字體、效果）", open_settings, default=True),
        pystray.MenuItem("島回到螢幕正上方", to_top_center),
        pystray.MenuItem("沒在播放時隱藏島", toggle_hide, checked=lambda i: cfg["hideIdle"]),
        pystray.MenuItem("毛玻璃（開著時截圖、錄影看不到島）", toggle_glass, checked=lambda i: cfg["glass"]),
        pystray.MenuItem("開機自動啟動", toggle_auto, checked=lambda i: winutil.autostart_enabled(), enabled=FROZEN),
        pystray.MenuItem("重新載入", reload),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("結束", quit_app),
    )
    icon = pystray.Icon("LyricIsland", tray_image(), "歌詞靈動島", menu)
    threading.Thread(target=icon.run, name="tray", daemon=True).start()

    share_qt_profile()
    # 用 Qt 的瀏覽器：WinForms＋WebView2 的透明只是假的（底下會畫一塊深灰），Qt 的半透明視窗才真的看得到後面
    webview.start(private_mode=False, storage_path=os.path.join(DATA, "webview"), gui="qt")
    try:
        icon.stop()
    except Exception:  # noqa: BLE001
        pass
    log.info("exit")
    os._exit(0)   # 聲音擷取的執行緒可能還卡在等資料，直接結束


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log.exception("crash")
        winutil.message_box("歌詞靈動島發生錯誤，詳細內容在\n" + os.path.join(DATA, "log.txt"))
        raise
