"""歌詞靈動島 電腦版。

開一個透明、永遠在最上層的視窗，載入網站（加 ?app）只顯示島和兩顆小圓；歌曲和播放位置讀 Windows 媒體控制。右下角系統匣的圖示可以開設定、切換選項、結束。

開發時：python lyric_island.py [--local]（--local 用 repo 裡的 index.html，不用網站上的）
"""
import ctypes
import concurrent.futures
import hashlib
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
import qrc
from PIL import Image, ImageDraw

import gcal
import updater
import volume
import winutil
import wvhost
from backdrop import Backdrop, grab
from media import MediaWatcher

SITE = "https://jfts0310.github.io/lyric-island/"
# LYRIC_DATA：開發用，換一個資料夾就可以跟平常開著的那個同時跑
DATA = os.environ.get("LYRIC_DATA") or os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "LyricIsland")
os.makedirs(DATA, exist_ok=True)
CFG_PATH = os.path.join(DATA, "config.json")
APP_VERSION = 13   # 改到 app/ 的程式、要同學重新下載 exe 時加 1，repo 根目錄的 app-version.json 一起改（有測試會檢查）
FROZEN = getattr(sys, "frozen", False)
RES = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

logging.basicConfig(filename=os.path.join(DATA, "log.txt"), level=logging.INFO, encoding="utf-8",
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")

cfg = {"hideIdle": False, "glass": True}
try:
    with open(CFG_PATH, encoding="utf-8") as f:
        cfg.update(json.load(f))
except (OSError, ValueError):
    pass


def save_cfg():
    with open(CFG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


HOST = "jfts0310.github.io"
FONT_HOST = "fonts.lyricisland.example"     # 存到電腦的字體用這個網址供應（見 Api.fonts）
FONT_DIR = os.path.join(DATA, "fonts")
WL_PATH = os.path.join(DATA, "wordlyrics.json")   # 逐字歌詞的快取
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
OFFLINE = f"https://{HOST}/index.html"   # 沒網路時：同一個網域，內容改由 exe 附的 index.html 供應（見 wvhost.map_folder）


def site_up(timeout=4):
    try:
        urllib.request.urlopen(SITE, timeout=timeout).close()
        return True
    except OSError as e:
        log.warning("site unreachable: %s", e)
        return False


def _fetch(url):
    for i in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=20) as r:
                return r.read()
        except OSError:
            if i == 2:
                raise
            time.sleep(1 + i)


def _save(url, path):
    if not os.path.exists(path):
        data = _fetch(url)
        with open(path + ".tmp", "wb") as fh:
            fh.write(data)
        os.replace(path + ".tmp", path)


# 捷徑可以開的網址種類；其他的（例如 file:、會執行程式的）不開
LINK_OK = re.compile(r"^(https?|mailto|spotify|discord|obsidian|notion|vscode|line|msteams|zoommtg|slack|steam|onenote"
                     r"|ms-(word|excel|powerpoint|outlook|todo|settings)):", re.I)


def tr(zh, en):
    """系統匣和訊息的語言跟著設定視窗的「中文／English」；還沒選過就看 Windows 的語言。"""
    return en if (cfg.get("lang") or ("zh" if winutil.is_zh() else "en")) == "en" else zh


def open_external(url):
    if not LINK_OK.match(str(url)):
        log.warning("link refused: %s", str(url)[:80])
        return False
    return webbrowser.open(url)


class Api:
    """網頁透過 window.pywebview.api 呼叫的函式，每次呼叫在各自的執行緒跑。名字前面有 _ 的網頁叫不到。"""

    def __init__(self, media):
        self._media, self._beat = media, None
        self._host = self._win = None
        self._rects, self._shape = [], None    # 網頁最後一次回報的範圍（網頁像素）
        self._passive, self._active_px, self._watching = [], [], False   # 見 zones()
        self._bd = Backdrop()
        self._area = None                      # 視窗現在蓋住的範圍（某個螢幕扣掉工作列，實際像素）
        self._panel_lock = threading.Lock()
        self._seq = 0                          # 面板開關的順序編號，晚到的舊呼叫不理
        self._prev = None                      # 開面板前在用的視窗
        self._open_settings = self._tray = None
        self._hidden = False                   # 使用者按了「先藏起來」
        self._excl, self._glass_lock = None, threading.Lock()   # 現在有沒有從截圖裡消失
        self._font_lock = threading.Lock()
        self._wl, self._wl_lock = None, threading.Lock()
        self._gcal = gcal.Calendar(DATA)
        self._gcal.start()
        self._upd = updater.Updater(APP_VERSION, lambda: self._leave())
        self._leave = lambda: None

    def _px(self, v):
        return int(round(v * self._win.ratio))

    def media(self):
        return {"cfg": cfg, "track": self._media.snapshot(), "hidden": self._hidden}

    def now(self, have=""):
        """跟 media() 一樣，但封面跟網頁手上那首（have）同一首就不再送，改給 same。"""
        r = self.media()
        if r["track"] and have and r["track"]["id"] == have:
            r["track"].update(thumb="", same=True)
        return r

    def hide(self, on=True):
        """「先藏起來」：只記在這裡、不存檔，重開程式一定看得到。網頁每 0.5 秒從 media() 讀到。"""
        self._hidden = bool(on)
        if self._tray:
            self._tray.update_menu()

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

    def volume(self):
        """Spotify 自己的音量；它很久沒出聲時是 None。"""
        return volume.get()

    def set_volume(self, vol=None, mute=None):
        return volume.put(vol, mute)

    def regions(self, rects):
        """島、小圓、面板現在各佔哪一塊（網頁像素）；空的＝整個藏起來。"""
        self.zones(rects, [])

    def zones(self, rects, passive):
        """rects：島、小圓、面板，收滑鼠的；passive：只給看的（兩側的歌詞），滑鼠直接點到底下的視窗。都是網頁像素。"""
        px = lambda rs: [[self._px(v) for v in r] for r in rs or []]
        self._rects, self._passive = rects or [], passive or []
        self._active_px = px(self._rects)
        winutil.set_region(self._win.hwnd, self._active_px + px(self._passive))
        if self._passive and not self._watching:
            self._watching = True
            threading.Thread(target=self._watch_mouse, name="through", daemon=True).start()

    def _watch_mouse(self):
        """有「只給看的」範圍時跑：滑鼠不在島、小圓、面板上，整個視窗就不收滑鼠；移到島上才收。
        按著滑鼠時不換，從別的視窗拖東西經過、或正在拖島都不會中斷。"""
        through = False
        while self._passive:
            if not winutil.mouse_down():
                x, y = winutil.cursor()
                x, y = x - self._area[0], y - self._area[1]
                want = not any(a <= x < c and b <= y < d for a, b, c, d in self._active_px)
                if want != through:
                    through = want
                    winutil.set_through(self._win.hwnd, through)
            time.sleep(0.008)
        if through:
            winutil.set_through(self._win.hwnd, False)
        self._watching = False
        if self._passive:   # 剛要停又有了
            self.zones(self._rects, self._passive)

    def glass(self, shape):
        """shape：[x0, y0, x1, y1, 模糊, 飽和度]（網頁像素）；None＝不用毛玻璃（實色背景或島藏起來）。"""
        with self._glass_lock:
            self._shape = shape
            use = bool(shape and cfg["glass"])
            # 真的要截島後面的畫面時，島才要從截圖裡消失（不然會截到自己）；不透明的樣式截圖、錄影拍得到。
            # 打開時先消失、等畫面更新再開始截，關掉時先停止截
            if use and not self._excl:
                winutil.exclude_from_capture(self._win.hwnd, True)
                self._excl = True
                time.sleep(0.06)
            self._bd.set_target((self._win.hwnd, [self._px(v) for v in shape[:4]], shape[4] * self._win.ratio, shape[5],
                                 self._win.ratio) if use else None)
            if not use and self._excl is not False:
                winutil.exclude_from_capture(self._win.hwnd, False)
                self._excl = False

    def backdrop(self, have):
        return self._bd.get(have)

    def _refresh(self):
        """毛玻璃開關或螢幕縮放變了：照最後一次回報的範圍重設一次。"""
        self.glass(self._shape)
        self.zones(self._rects, self._passive)

    def _cover(self):
        """把視窗蓋在上次放島的那個螢幕（沒有就主螢幕）。在主執行緒跑。"""
        x, y = cfg.get("mon") or (0, 0)
        left, top, right, bottom = self._area = winutil.work_area(x, y)
        # 下緣少 1 px：剛好蓋滿整個螢幕的話，Windows 會當成全螢幕程式而影響工作列
        self._win.place(left, top, right, bottom - 1)

    def hop(self):
        """放開拖曳時呼叫：游標在另一個螢幕就把視窗換過去，回傳游標在新視窗裡的位置（網頁像素）；同一個螢幕回 None。"""
        x, y = winutil.cursor()
        if winutil.work_area(x, y) == self._area:
            return None
        cfg["mon"] = [x, y]
        save_cfg()
        self._host.call(self._cover).result(3)
        self._refresh()
        return [(x - self._area[0]) / self._win.ratio, (y - self._area[1]) / self._win.ratio]

    def cursor(self):
        """游標在視窗裡的位置（網頁像素）。兩側的歌詞不收滑鼠，網頁看不到滑鼠在哪，要靠這個讓開。"""
        x, y = winutil.cursor()
        return [(x - self._area[0]) / self._win.ratio, (y - self._area[1]) / self._win.ratio]

    def side_lum(self, rects):
        """兩側歌詞那兩塊（網頁像素）後面的平均亮度 0～1。島沒有從截圖裡消失時會截到自己的字，回 None（固定白字黑暈）。"""
        if not self._excl:
            return None
        out = []
        for r in rects:
            x0, y0 = self._area[0] + int(r[0] * self._win.ratio), self._area[1] + int(r[1] * self._win.ratio)
            w, h = max(1, int((r[2] - r[0]) * self._win.ratio)), max(1, int((r[3] - r[1]) * self._win.ratio))
            img = grab(x0, y0, w, h).resize((max(1, w // 16), max(1, h // 16)))
            px = list(img.getdata())
            lin = lambda v: v / 3294.6 if v <= 10.0164 else ((v / 255 + .055) / 1.055) ** 2.4   # sRGB 轉線性（跟網頁的 lum 一樣）
            out.append(sum(.2126 * lin(a) + .7152 * lin(b) + .0722 * lin(c) for a, b, c in px) / len(px))
        return out

    def panel(self, seq, on):
        """小圓的面板開了或關了。開著時視窗拿得到鍵盤焦點（行程要打字）；
        一直等到使用者去點別的視窗才回傳 "outside"，網頁就把面板關掉。"""
        hwnd = self._win.hwnd
        with self._panel_lock:
            if seq <= self._seq:
                return None
            self._seq = seq
            if on and not self._win.focusable:
                self._prev, self._win.focusable = winutil.foreground(), True
                winutil.set_focusable(hwnd, True)
            elif not on:
                # 使用者沒有跑去別的視窗的話，把焦點還給開面板前在用的那個
                if self._prev and winutil.foreground() == hwnd:
                    winutil.user32.SetForegroundWindow(self._prev)
                winutil.set_focusable(hwnd, False)
                self._prev, self._win.focusable = None, False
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

    def fonts(self, specs):
        """把 Google Fonts 的字體（例如 "Noto+Sans+TC:wght@400;500"）存到 FONT_DIR，回傳存好的有哪些。
        每個字體一個 css，裡面的網址改成同資料夾的檔案；字體檔已經有的就不再下載。"""
        with self._font_lock:
            os.makedirs(os.path.join(FONT_DIR, "f"), exist_ok=True)
            ready, failed = [], False
            for spec in specs:
                name = spec.split(":")[0].replace("+", " ")
                css_path = os.path.join(FONT_DIR, name + ".css")
                if os.path.exists(css_path):
                    ready.append(name)
                    continue
                try:
                    css = _fetch("https://fonts.googleapis.com/css2?family=" + spec.replace(" ", "+") + "&display=swap").decode("utf-8")
                    urls = sorted(set(re.findall(r"url\((https://fonts\.gstatic\.com/[^)]+)\)", css)))
                    local = {u: "f/" + hashlib.sha1(u.encode()).hexdigest()[:20] + os.path.splitext(u)[1] for u in urls}
                    with concurrent.futures.ThreadPoolExecutor(8) as ex:
                        list(ex.map(lambda u: _save(u, os.path.join(FONT_DIR, local[u])), urls))
                    for u, f in local.items():
                        css = css.replace(u, f)
                    with open(css_path + ".tmp", "w", encoding="utf-8") as fh:
                        fh.write(css)
                    os.replace(css_path + ".tmp", css_path)
                    ready.append(name)
                except Exception as e:  # noqa: BLE001
                    log.warning("font %s failed: %s", name, e)
                    failed = True
            size = sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(FONT_DIR) for f in fs)
            n = sum(1 for f in os.listdir(FONT_DIR) if f.endswith(".css"))
            return {"ready": ready, "failed": failed, "count": n, "mb": round(size / 2 ** 20, 1)}

    def word_lyrics(self, info):
        """逐字時間的歌詞（QQ 音樂的 QRC，使用者 12-10 同意用）。info：{title, artist, dur, stitle, sartist}。
        回傳 {lrc, source} 或 None。結果（找不到也算）存在 wordlyrics.json，同一首不再查；QQ 擋的時候等一下再試。"""
        key = f'{info.get("title")}|{info.get("artist")}|{round(float(info.get("dur") or 0))}'
        with self._wl_lock:
            if self._wl is None:
                try:
                    with open(WL_PATH, encoding="utf-8") as f:
                        self._wl = json.load(f)
                except (OSError, ValueError):
                    self._wl = {}
            hit = self._wl.get(key)
        # 找不到的一週後再找一次（QQ 可能之後才有）
        # v2：搜尋會去掉「 - Remaster」之類的版本說明，舊版找不到的要重找
        if hit and (hit.get("lrc") or (hit.get("v") == 2 and time.time() - hit.get("at", 0) < 7 * 86400)):
            return hit if hit.get("lrc") else None
        res = None
        for wait in (0, 5, 15, 30):   # QQ 一下查太多次會擋，通常等 5～15 秒就好
            time.sleep(wait)
            try:
                res = qrc.find(info.get("title", ""), info.get("artist", ""), float(info.get("dur") or 0),
                               (info.get("stitle", ""), info.get("sartist", "")))
                break
            except qrc.RateLimited:
                log.info("qq rate limited, retry")
        else:
            return None   # 一直被擋：這次先不記，下次再試
        with self._wl_lock:
            self._wl[key] = dict(res or {}, at=time.time(), v=2)
            if len(self._wl) > 2000:
                for k in sorted(self._wl, key=lambda k: self._wl[k].get("at", 0))[:500]:
                    del self._wl[k]
            try:
                with open(WL_PATH, "w", encoding="utf-8") as f:
                    json.dump(self._wl, f, ensure_ascii=False)
            except OSError:
                pass
        log.info("word lyrics %s: %s", info.get("title"), "found" if res else "none")
        return res

    def version(self):
        return APP_VERSION

    def latest(self):
        """已經打包好、可以更新的最新版本；連不到回 None。"""
        try:
            return updater.latest()["version"]
        except Exception as e:  # noqa: BLE001
            log.warning("latest: %s", e)
            return None

    def update(self):
        """下載新版、換掉、重開。進度問 update_state()。"""
        self._upd.start()

    def update_state(self):
        return self._upd.state()

    def gcal(self, have=None):
        """Google 行事曆的行程和連動狀態；have＝網頁手上的版本，沒變回 None。網址不會給網頁。"""
        return self._gcal.get(have)

    def away(self):
        """多久沒有動電腦（秒）。提早提醒等人在電腦前再跳，不然 8 秒就過了沒看到。"""
        return winutil.idle_seconds()

    def busy(self):
        """正在全螢幕簡報、遊戲：提醒先不要跳。"""
        return winutil.presenting()

    def gcal_paste(self):
        """把剪貼簿裡的 iCal 網址加進設定檔。網址由程式直接讀剪貼簿，不經過網頁。回傳 ok／same／bad。"""
        return self._gcal.add(winutil.clipboard_text())

    def gcal_open(self):
        """用記事本打開放網址的設定檔（%APPDATA%\\LyricIsland\\gcal.txt），讓使用者自己貼。"""
        self._gcal.open_file()

    def gcal_clear(self):
        """中斷連動：刪掉存著的網址和行程。"""
        self._gcal.clear()

    def gcal_reload(self):
        self._gcal.reload()

    def gcal_remove(self, cal_id):
        """只中斷其中一個日曆。"""
        return self._gcal.remove(str(cal_id))

    def gcal_watch(self):
        """打開 Google 日曆的設定頁，接下來幾分鐘複製到 iCal 私人網址就自動連上。"""
        self._prev = None
        self._gcal.watch(winutil.clipboard_text)
        open_external("https://calendar.google.com/calendar/r/settings")

    def gcal_watching(self, stop=False):
        return self._gcal.watching(bool(stop))

    def prefs(self):
        """系統匣選單裡的三個開關，設定視窗也能調。不能用的回 None（沒打包的程式不能設開機啟動）。"""
        return {"glass": cfg["glass"], "hideIdle": cfg["hideIdle"], "autostart": winutil.autostart_enabled() if FROZEN else None}

    def set_pref(self, key, on):
        on = bool(on)
        if key == "autostart":
            if FROZEN:
                winutil.set_autostart(on)
        elif key in ("glass", "hideIdle"):
            cfg[key] = on
            save_cfg()
            self._refresh()
        if self._tray:
            self._tray.update_menu()
        return self.prefs()

    def lang(self, code):
        """網頁的介面語言換了：系統匣選單跟著換。"""
        if code in ("zh", "en") and cfg.get("lang") != code:
            cfg["lang"] = code
            save_cfg()
            if self._tray:
                self._tray.title = tr("歌詞靈動島", "Lyric Island")
                self._tray.update_menu()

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
    if "--check" in sys.argv:   # 更新時先試開一次：該載入的都載入得了、版本也對就回 0，不開視窗
        import clr  # noqa: F401
        want = int(sys.argv[sys.argv.index("--check") + 1])
        sys.stdout = sys.stderr = None
        os._exit(0 if APP_VERSION >= want and all(os.path.exists(os.path.join(RES, f)) for f in ("index.html", "zh-conv.js", "materials.js")) else 3)
    if "--after" in sys.argv:   # 更新或重開：等舊的完全結束
        winutil.wait_pid(int(sys.argv[sys.argv.index("--after") + 1]), 30)
    began = time.monotonic()
    inst = "LyricIsland.SingleInstance" + (DATA if os.environ.get("LYRIC_DATA") else "").replace("\\", "/")
    again, listening = winutil.open_event(inst + ".Again")
    if not winutil.single_instance(inst):
        if listening:
            winutil.set_event(again)   # 已經開著：請那一個把設定視窗打開，不用去找系統匣的圖示
        else:
            winutil.message_box(tr("舊版的歌詞靈動島還開著。先按系統匣圖示的右鍵 → 結束，再開這一個。",
                                   "An older Lyric Island is still running. Right-click its tray icon, quit it, then open this one again."))
        return
    # 沒網路（或開發時加 --local）就用 exe 附的網頁，網路回來再換成網站上的新版
    online = "--local" not in sys.argv and site_up()
    state = {"base": SITE if online else OFFLINE}
    log.info("start, page %s", state["base"])
    if FROZEN and not os.environ.get("LYRIC_DATA"):
        winutil.refresh_autostart()   # 重新下載、搬了資料夾：開機啟動改成現在這個 exe
    origin = f"https://{HOST}/"
    icon_path = os.path.join(RES if FROZEN else os.path.dirname(os.path.abspath(__file__)), "icon.ico")
    try:
        host = wvhost.Host(os.path.join(DATA, "webview2"), icon_path if os.path.exists(icon_path) else None)
    except Exception:  # noqa: BLE001
        log.exception("webview2 init failed")
        winutil.message_box(tr("開不起來：這台電腦沒有 Microsoft Edge WebView2 執行階段，或是版本太舊。\n"
                               "到 https://developer.microsoft.com/microsoft-edge/webview2/ 下載安裝後再開一次。",
                               "Can't start: the Microsoft Edge WebView2 Runtime is missing or too old.\n"
                               "Install it from https://developer.microsoft.com/microsoft-edge/webview2/ and try again."))
        return

    def island_url():
        # 每次加不同的 v，才不會拿到快取裡的舊網頁（設定存在 localStorage，跟網址參數無關）
        return f"{state['base']}?app=1&v={int(time.time())}"

    api = Api(MediaWatcher())
    def on_screen():
        api._cover()
        host.pool.submit(api._refresh)

    island = wvhost.Window(host, "歌詞靈動島", overlay=True, api=api, trusted=origin, on_external=open_external)
    api._host, api._win = host, island
    winutil.set_region(island.hwnd, [])   # 網頁回報島在哪之前，整個視窗都不收滑鼠
    api._cover()
    island._on_screen = on_screen
    api._refresh()
    api._upd.clean()
    os.makedirs(FONT_DIR, exist_ok=True)
    island.map_folder(FONT_HOST, FONT_DIR)
    if not online:
        island.map_folder(HOST, RES)
    island.load(island_url())

    def island_loaded(sender, args):
        # 斷網時按「重新載入」或網頁當掉重來，會停在瀏覽器的錯誤頁：改用 exe 附的，連得到再換回網站
        if args.IsSuccess or state["base"] != SITE or "Canceled" in str(args.WebErrorStatus):
            return
        log.warning("island page failed: %s", args.WebErrorStatus)
        state["base"] = OFFLINE
        island.map_folder(HOST, RES)
        island.load(island_url())
        later = threading.Timer(60, wait_online)   # 馬上試的話，程式連得到、網頁連不到時會一直來回換
        later.daemon = True
        later.start()
    island.core.NavigationCompleted += island_loaded

    settings = {"win": None, "opening": False}

    def show_settings(section=""):
        # 在主執行緒跑
        w = settings["win"]
        if w is None:
            if settings["opening"]:
                return   # 等 WebView2 準備時會先處理到下一次呼叫，不擋會開出兩個視窗
            settings["opening"] = True
            try:
                w = settings["win"] = wvhost.Window(host, "歌詞靈動島 設定", (840, 640), api=api, trusted=origin,
                                                    on_external=open_external, on_closed=lambda: settings.update(win=None))
            finally:
                settings["opening"] = False
            w.map_folder(FONT_HOST, FONT_DIR)
            # 第一次載入完再捲到指定的區塊
            first = [goto(section)]
            w.core.NavigationCompleted += lambda *_: first and w.js(first.pop())
            if state["base"] == OFFLINE:
                w.map_folder(HOST, RES)
            w.load(f"{state['base']}?appset=1&v={int(time.time())}")
        elif section:
            w.js(goto(section))
        winutil.user32.ShowWindow(w.hwnd, 9)
        winutil.bring_back(w.hwnd)
        winutil.user32.SetForegroundWindow(w.hwnd)

    def goto(section):
        return f"setTimeout(() => window.goSection ? goSection('{section}') : document.getElementById('{section}')?.scrollIntoView({{block:'start'}}), 300)" if section else ""

    api._open_settings = lambda section="": host.call(show_settings, section)

    def wait_again():
        while winutil.wait_event(again):
            api.hide(False)
            api._open_settings()
    threading.Thread(target=wait_again, daemon=True).start()

    def stay_on_top():
        n = 0   # 連續幾次：有些系統畫面蓋不過去，試 5 次就先停 30 秒。全螢幕的遊戲、影片、簡報不去搶
        while True:
            time.sleep(30 if n >= 5 else 1)
            n = n + 1 if not winutil.presenting() and winutil.keep_on_top(island.hwnd) else 0
            if n == 1:
                log.info("back on top")
    threading.Thread(target=stay_on_top, name="top", daemon=True).start()

    def go_online():
        state["base"] = SITE
        island.unmap_folder(HOST)
        island.load(island_url())
        w = settings["win"]
        if w:
            w.unmap_folder(HOST)
            w.load(f"{SITE}?appset=1&v={int(time.time())}")
        log.info("site reachable again, switched to %s", SITE)

    def wait_online():
        while not site_up(8):
            time.sleep(60)
        host.call(go_online)
    if not online and "--local" not in sys.argv:
        threading.Thread(target=wait_online, daemon=True).start()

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
                    winutil.exclude_from_capture(island.hwnd, bool(api._excl) and not on)
        threading.Thread(target=debug_watch, daemon=True).start()

    def toggle_glass(icon, item):
        cfg["glass"] = not cfg["glass"]
        save_cfg()
        api._refresh()

    def to_top_center(icon, item):
        cfg.pop("mon", None)
        save_cfg()
        host.call(on_screen)
        island.js("movePos({ ...POS_PRESETS.tc }); 1")

    def toggle_hide(icon, item):
        cfg["hideIdle"] = not cfg["hideIdle"]
        save_cfg()

    def toggle_auto(icon, item):
        winutil.set_autostart(not winutil.autostart_enabled())

    def quit_app(icon, item):
        icon.stop()
        host.quit()

    def leave():
        # 更新、重開用：新的那個在等這個結束，5 秒內一定要走
        timer = threading.Timer(5, os._exit, (0,))
        timer.daemon = True
        timer.start()
        quit_app(api._tray, None)
    api._leave = leave

    def browser_gone():
        # WebView2 整個當掉：手上的視窗都不能用了，自己重開一次。剛開就當掉的不重開，不然會一直循環
        if time.monotonic() - began < 60:
            log.error("webview2 died right after start")
            return
        log.warning("webview2 died, restarting")
        updater.spawn(updater.again_cmd())
        leave()
    host.on_dead = lambda: threading.Thread(target=browser_gone, daemon=True).start()

    # 藏起來時，點一下圖示（預設動作）是叫回來；平常是打開設定
    menu = pystray.Menu(
        pystray.MenuItem(lambda i: tr("顯示島", "Show the island"), lambda *_: api.hide(False),
                         default=lambda i: api._hidden, visible=lambda i: api._hidden),
        pystray.MenuItem(lambda i: tr("開啟設定（換樣式、字體、行程、捷徑）", "Settings (styles, fonts, schedule, shortcuts)"), lambda *_: api._open_settings(),
                         default=lambda i: not api._hidden),
        pystray.MenuItem(lambda i: tr("先藏起來", "Hide for now"), lambda *_: api.hide(True), visible=lambda i: not api._hidden),
        pystray.MenuItem(lambda i: tr("島回到螢幕正上方", "Move the island back to the top center"), to_top_center),
        pystray.MenuItem(lambda i: tr("沒在播放時隱藏島", "Hide the island when nothing is playing"), toggle_hide, checked=lambda i: cfg["hideIdle"]),
        pystray.MenuItem(lambda i: tr("毛玻璃（玻璃類的樣式，開著時截圖看不到島）", "Frosted glass (glass styles are hidden in screenshots)"), toggle_glass, checked=lambda i: cfg["glass"]),
        pystray.MenuItem(lambda i: tr("開機自動啟動", "Start with Windows"), toggle_auto, checked=lambda i: winutil.autostart_enabled(), enabled=FROZEN),
        pystray.MenuItem(lambda i: tr("重新載入（畫面怪怪的時候按）", "Reload (if something looks wrong)"), lambda *_: host.call(island.load, island_url())),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(lambda i: tr("結束", "Quit"), quit_app),
    )
    icon = api._tray = pystray.Icon("LyricIsland", tray_image(), tr("歌詞靈動島", "Lyric Island"), menu)

    def tray_ready(icon):
        icon.visible = True
        # Windows 11 會把新圖示收進「^」，第一次開的人看不到，跳一則通知說明在哪
        if not cfg.get("hello") and not os.environ.get("LYRIC_DATA"):
            cfg["hello"] = True
            save_cfg()
            try:
                icon.notify(tr("用 Spotify 播歌，歌詞就會出現在螢幕上方。\n要換樣式：再開一次程式，或按工作列右下角「^」裡的圖示。",
                               "Play a song on Spotify and the lyrics show up at the top of your screen.\nTo change styles, open the app again or click its icon under ^ on the taskbar."),
                            tr("歌詞靈動島開好了", "Lyric Island is running"))
            except Exception:  # noqa: BLE001
                log.exception("notify failed")
    threading.Thread(target=icon.run, args=(tray_ready,), name="tray", daemon=True).start()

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
        if "--check" in sys.argv:
            os._exit(4)   # 更新時試開：不跳視窗，直接說不行
        try:
            if "--after" in sys.argv and updater.Updater(APP_VERSION, None).undo():
                log.warning("back to the old version")
                os._exit(5)
        except Exception:  # noqa: BLE001
            log.exception("undo failed")
        winutil.message_box("歌詞靈動島發生錯誤，詳細內容在\n" + os.path.join(DATA, "log.txt"))
        raise
