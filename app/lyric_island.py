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
import ssl
import sys
import threading
import time
import types
import urllib.request
import webbrowser

# 一開始就讓整個程式用實際像素（每個螢幕各自的縮放），視窗大小、位置和滑鼠範圍才會對得上
try:
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except (AttributeError, OSError):
    pass

if getattr(sys, "frozen", False):
    sys.path.append(os.path.join(sys._MEIPASS, "tzdata.zip"))   # 時區資料（build.ps1 包的）

import certifi
import pystray
import qrc
from PIL import Image, ImageDraw

import gcal
import install
import link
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
APP_VERSION = 18   # 改到 app/ 的程式、要同學重新下載 exe 時加 1，repo 根目錄的 app-version.json 一起改（有測試會檢查）
FROZEN = getattr(sys, "frozen", False)
RES = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

logging.basicConfig(filename=os.path.join(DATA, "log.txt"), level=logging.INFO, encoding="utf-8",
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")

FRESH = not os.path.exists(CFG_PATH) and not os.path.isdir(os.path.join(DATA, "webview2"))   # 這台電腦第一次開
cfg = {"hideIdle": False, "glass": True}
try:
    with open(CFG_PATH, encoding="utf-8") as f:
        cfg.update(json.load(f))
except (OSError, ValueError, TypeError):   # 內容壞掉也照開
    pass


_saving = threading.Lock()   # 設定頁、拖曳會在不同的執行緒同時存


def save_cfg():
    try:
        with _saving:
            with open(CFG_PATH + ".tmp", "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
            os.replace(CFG_PATH + ".tmp", CFG_PATH)
    except OSError as e:   # 磁碟滿、被鎖住：這次先不記，不要讓拖曳、選單跟著失敗
        log.warning("config not saved: %s", e)


def _https(*a, **k):
    """Python 只認得 Windows 已經裝好的根憑證，乾淨的電腦不一定有網站和 Google 用的那張：自己再帶一份。"""
    ctx = ssl.create_default_context(*a, **k)
    ctx.load_verify_locations(certifi.where())
    return ctx


ssl._create_default_https_context = _https   # 之後每個 urlopen（網站、字體、日曆）都用這個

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
    except Exception as e:  # noqa: BLE001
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


def lang_now():
    """系統匣和訊息的語言跟著設定視窗的「中文／English」；還沒選過就看 Windows 的語言。"""
    return cfg.get("lang") or ("zh" if winutil.is_zh() else "en")


def tr(zh, en):
    return en if lang_now() == "en" else zh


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
        self._passive, self._active_px, self._passive_px, self._watching = [], [], [], False   # 見 zones()
        self._side_moved, self._by_side = threading.Event(), False   # 滑鼠在兩側歌詞附近動了
        self._bd = Backdrop()
        self._area = None                      # 視窗現在蓋住的範圍（某個螢幕扣掉工作列，實際像素）
        self._full = False                     # 待機畫面開著：連工作列一起蓋住
        self._guard = False                    # 收起來之前要先鎖住電腦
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
        self._leave = self._menu = lambda: None
        self._link = link.Hub(DATA, cfg, save_cfg, types.SimpleNamespace(
            version=APP_VERSION, idle=winutil.idle_seconds, open=open_external, song=media.snapshot, act=self._act,
            events=lambda: (self._gcal.get() or {}).get("events", []), mine=self._gcal.mine, tr=tr))
        self._link.start()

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

    def media_wait(self, ver=-1, have=""):
        """歌、播放或暫停、位置有變就馬上回，沒變最多等 1 秒；網頁一收到就再叫一次。
        ver：網頁手上是第幾版。have：網頁手上的封面（track 的 cover，同一首的封面可能晚一點才換成對的）。"""
        ver = self._media.wait(ver)
        r = self.media()
        if r["track"] and have and have == r["track"].get("cover"):
            r["track"].update(thumb="", same=True)
        return {**r, "ver": ver, "now": time.time()}   # now：網頁卡住、晚收到時用來補上路上的時間

    def hide(self, on=True):
        """「先藏起來」：只記在這裡、不存檔，重開程式一定看得到。網頁從 media()、media_wait() 讀到。"""
        self._hidden = bool(on)
        self._media.poke()
        if self._tray:
            self._tray.update_menu()

    def menu(self):
        """島上按右鍵：開右下角圖示的那個選單。"""
        self._menu()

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
        self._active_px, self._passive_px = px(self._rects), px(self._passive)
        winutil.set_region(self._win.hwnd, self._active_px + self._passive_px)
        if self._passive and not self._watching:
            self._watching = True
            threading.Thread(target=self._watch_mouse, name="through", daemon=True).start()

    def _watch_mouse(self):
        """有「只給看的」範圍時跑：滑鼠不在島、小圓、面板上，整個視窗就不收滑鼠；移到島上才收。
        按著滑鼠時不換，從別的視窗拖東西經過、或正在拖島都不會中斷。"""
        through, last, moved = False, None, 0.0
        while self._passive:
            p, now = winutil.cursor(), time.monotonic()
            x, y = p[0] - self._area[0], p[1] - self._area[1]
            want = not any(a <= x < c and b <= y < d for a, b, c, d in self._active_px)
            if want != through and not winutil.mouse_down():
                through = want
                winutil.set_through(self._win.hwnd, through)
            if p != last:
                last, moved = p, now
                near = 100 * self._win.ratio
                if any(a - near <= x < c + near and b - near <= y < d + near for a, b, c, d in self._passive_px):
                    self._by_side = True
                    self._side_moved.set()
                elif self._by_side:   # 剛離開附近：再說一次，字才會回來
                    self._by_side = False
                    self._side_moved.set()
            time.sleep(0.008 if now - moved < 0.5 else 0.03)   # 滑鼠沒在動就看慢一點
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
        left, top, right, bottom = self._area = winutil.work_area(x, y, self._full)
        # 下緣少 1 px：剛好蓋滿整個螢幕的話，Windows 會當成全螢幕程式而影響工作列
        self._win.place(left, top, right, bottom if self._full else bottom - 1)

    def full(self, on, guard=False):
        """待機畫面：on＝連工作列一起蓋住，off＝回到平常的範圍。guard：收起來之前要先鎖住電腦，網頁自己重新載入、當掉也一樣。"""
        if not on:
            self._locked_first()
        self._guard = bool(on and guard)
        if bool(on) != self._full:
            self._full = bool(on)
            self._host.call(self._cover).result(3)
            self._refresh()

    def lock(self):
        """鎖住電腦，等真的鎖好才回來（最多 2 秒）。用遠端桌面連進來時不鎖，回 False。"""
        self._guard = False
        if not winutil.secured():
            if not winutil.lock():
                return False
            end = time.monotonic() + 2
            while time.monotonic() < end and not winutil.secured():
                time.sleep(.05)
        return True

    def _locked_first(self):
        if self._guard:
            self.lock()

    def screen(self):
        """待機畫面要不要出現、要不要畫。need：有程式要螢幕一直亮著（影片、視訊會議）；off：螢幕關了、鎖住了；locked：鎖住了。"""
        return {"need": winutil.display_needed(), "off": self._win.dark or winutil.locked(), "locked": winutil.secured()}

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

    def cursor_wait(self):
        """跟 cursor() 一樣，但滑鼠在兩側歌詞附近動了才回，不然最多等 0.5 秒。"""
        self._side_moved.wait(0.5)
        self._side_moved.clear()
        return self.cursor()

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

    def install_state(self):
        """裝進電腦了沒：in＝現在就是裝好的那份，out＝還放在下載的地方，空字串＝不能裝。"""
        return "in" if install.here() else "out" if CAN_INSTALL else ""

    def install(self):
        """裝進電腦（見 install.py），好了島會關掉、換裝好的那份打開。回傳空字串＝好了；folder、bad＝沒裝成，照舊用。"""
        try:
            install.put(APP_VERSION, lang_now())
            install.hand_over()
        except (updater.Fail, OSError) as e:
            log.warning("install failed: %s", e)
            return getattr(e, "kind", "bad")
        threading.Timer(.8, self._leave).start()   # 讓網頁來得及說「裝好了」
        return ""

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
        """把剪貼簿裡的 iCal 網址加進設定檔。網址由程式直接讀剪貼簿，不經過網頁。回傳 ok／same／bad／net（網路不通，沒辦法確認是不是行事曆）。"""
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

    def gcal_watch(self, page=True):
        """接下來幾分鐘複製到 iCal 網址就自動連上。page：順便打開 Google 日曆的設定頁（加學校或別家的不用）。"""
        self._gcal.watch(winutil.clipboard_text)
        if page:
            self._prev = None
            open_external("https://calendar.google.com/calendar/r/settings")

    def gcal_watching(self, stop=False):
        return self._gcal.watching(bool(stop))

    # ---------- 連動（link.py；別的程式怎麼送東西進來見 docs/api.md） ----------
    def link_wait(self, ver=-1, seen=0):
        """連動的事有變就回，沒變最多等 10 秒。只有島在叫。ver：網頁手上是第幾版；seen：說過的最後一則的編號。"""
        return self._link.wait(ver, seen or 0)

    def link_act(self, item_id, what, arg=None):
        if what == "open":
            self._prev = None   # 焦點要給打開的那個視窗，關面板時不要搶回來
        return self._link.act(item_id, what, arg)

    def link_done(self, n, result):
        return self._link.done(n, result)

    def link_tell(self, info):
        self._link.tell(info)

    def link_state(self):
        return self._link.state()

    def link_set(self, key, on):
        return self._link.set(key, on)

    def link_skip(self, exe, on):
        return self._link.skip(exe, on)

    def link_toast(self, app, on):
        return self._link.pick(app, on)

    def link_newkey(self):
        return self._link.new_key()

    def link_copy(self, what):
        """範例或金鑰放進剪貼簿，不經過網頁；file＝把 island.py 存到「下載」。"""
        try:
            if what != "file":
                return winutil.set_clipboard_text(self._link.example(what))
            test = (DATA, False) if os.environ.get("LYRIC_DATA") else ()   # 開發用：不碰真的「下載」，也不開檔案總管
            link.save_script(os.path.join(RES, "scripts", "island.py"), *test)
            return True
        except (OSError, KeyError, ValueError) as e:
            log.warning("link copy: %s", type(e).__name__)
            return False

    def link_test(self):
        self._link.note(tr("測試通知", "Test notification"), tr("看得到這則就是接好了", "If you can see this, it works"), tr("歌詞靈動島", "Lyric Island"))
        return True

    def _act(self, what):
        """接口的 /v1/do。"""
        if what in ("show", "hide"):
            self.hide(what == "hide")
            return True
        return self.control(what)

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
            self._media.poke()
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


# 沒打包的、開發用的不裝；不想裝的人加 --portable 就在原地用
CAN_INSTALL = FROZEN and "--portable" not in sys.argv and (not install.TEST or "LYRIC_INST" in os.environ)


def ask_to_leave(inst, seconds=15):
    """請開著的島結束。本來就沒開、或真的結束了回 True；版本 13 以前的聽不懂，回 False。"""
    if not winutil.running(inst):
        return True
    leave, there = winutil.open_event(inst + ".Leave")
    if there:
        winutil.set_event(leave)
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            time.sleep(.2)
            if not winutil.running(inst):
                return True
    return False


def main():
    if "--check" in sys.argv:   # 更新時先試開一次：該載入的都載入得了、版本也對就回 0，不開視窗
        import clr  # noqa: F401
        import zoneinfo
        zoneinfo.ZoneInfo("Asia/Taipei")
        want = int(sys.argv[sys.argv.index("--check") + 1])
        sys.stdout = sys.stderr = None
        winutil.end(0 if APP_VERSION >= want and all(os.path.exists(os.path.join(RES, f)) for f in ("index.html", "zh-conv.js", "materials.js", "saver/saver.js")) else 3)
    inst = "LyricIsland.SingleInstance" + (DATA if os.environ.get("LYRIC_DATA") else "").replace("\\", "/")
    if "--uninstall" in sys.argv:   # Windows 的「設定 → 應用程式 → 解除安裝」
        winutil.end(0 if install.uninstall(DATA, tr, lambda: ask_to_leave(inst), "--quiet" in sys.argv) else 1)
    if "--after" in sys.argv:   # 更新或重開：等舊的完全結束
        winutil.wait_pid(int(sys.argv[sys.argv.index("--after") + 1]), 30)
    began = time.monotonic()
    again, listening = winutil.open_event(inst + ".Again")
    first, newer = winutil.single_instance(inst), APP_VERSION > cfg.get("run", 0)   # run：上次跑的是版本幾
    mine = f"{inst}.V{APP_VERSION}"   # 有這個事件＝同一版已經開著、正在開或正在裝
    if not first and newer:   # 剛裝好、正在裝的還沒記下 run：連點兩下的第二個不要當成有舊版
        time.sleep(.3)
        newer = not winutil.event_there(mine)
    if not first and newer and CAN_INSTALL and ask_to_leave(inst):   # 下載了新版直接打開：舊的先結束，換成新的
        first = winutil.single_instance(inst)
    if not first:
        if listening and not newer:
            winutil.set_event(again)   # 已經開著：請那一個把設定視窗打開，不用去找系統匣的圖示
        else:
            winutil.message_box(tr("舊版的歌詞靈動島還開著。先按系統匣圖示的右鍵 → 結束，再開這一個。",
                                   "An older Lyric Island is still running. Right-click its tray icon, quit it, then open this one again."))
        return
    winutil.open_event(mine)
    if CAN_INSTALL and install.at_start(APP_VERSION, FRESH or cfg.get("inst"), lang_now()):   # 換成裝好的那份打開，這個就結束
        winutil.end()
    mark = {"run": APP_VERSION, **({"inst": True} if install.here() else {})}   # inst：裝過了，下次再打開下載的檔就直接裝
    if any(cfg.get(k) != v for k, v in mark.items()):
        cfg.update(mark)
        save_cfg()
    # 沒網路（或開發時加 --local）就用 exe 附的網頁，網路回來再換成網站上的新版
    # 問網站通不通要零點幾秒，先放著問，同時準備視窗
    asking = concurrent.futures.ThreadPoolExecutor(1, "ask").submit(lambda: "--local" not in sys.argv and site_up())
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
    try:
        host.pump(asking.done, 6)   # 查網址沒有時限，最多等 6 秒就先當作沒網路
        online = asking.result()
    except TimeoutError:
        online = False
    state = {"base": SITE if online else OFFLINE}
    log.info("start, page %s", state["base"])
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
        api._media.poke()

    def to_top_center(icon, item):
        cfg.pop("mon", None)
        save_cfg()
        host.call(on_screen)
        island.js("movePos({ ...POS_PRESETS.tc }); 1")

    def toggle_hide(icon, item):
        cfg["hideIdle"] = not cfg["hideIdle"]
        save_cfg()
        api._media.poke()

    def toggle_auto(icon, item):
        winutil.set_autostart(not winutil.autostart_enabled())

    def quit_app(icon, item):
        icon.stop()
        host.quit()

    def leave():
        api._locked_first()
        # 更新、重開用：新的那個在等這個結束，5 秒內一定要走
        timer = threading.Timer(5, winutil.end)
        timer.daemon = True
        timer.start()
        quit_app(api._tray, None)
    api._leave = leave
    leaving, _ = winutil.open_event(inst + ".Leave")   # 移除、換成新版時，另外執行的那個 exe 會叫這個結束
    threading.Thread(target=lambda: winutil.wait_event(leaving) and leave(), daemon=True).start()

    def browser_gone():
        # WebView2 整個當掉：手上的視窗都不能用了，自己重開一次。剛開就當掉的不重開，不然會一直循環
        api._locked_first()
        if time.monotonic() - began < 60:
            log.error("webview2 died right after start")
            return
        log.warning("webview2 died, restarting")
        updater.spawn(updater.again_cmd())
        leave()
    host.on_dead = lambda: threading.Thread(target=browser_gone, daemon=True).start()

    def playing():
        t = api._media.snapshot()
        return bool(t and t["playing"])

    def copy_song(*_):
        t = api._media.snapshot()
        if t:
            winutil.set_clipboard_text(" ".join(x for x in (t["title"], t["artist"]) if x))

    on_island = []   # 選單是在島上按右鍵開的：「先藏起來」要跟島上的按鈕一樣，說怎麼叫回來
    # 藏起來時，點一下圖示（預設動作）是叫回來；平常是打開設定
    menu = pystray.Menu(
        pystray.MenuItem(lambda i: tr("暫停", "Pause") if playing() else tr("播放", "Play"),
                         lambda *_: api.control("pause" if playing() else "play"), visible=lambda i: bool(api._media.snapshot())),
        pystray.MenuItem(lambda i: tr("下一首", "Next song"), lambda *_: api.control("next"), visible=lambda i: bool(api._media.snapshot())),
        pystray.MenuItem(lambda i: tr("複製歌名和歌手", "Copy song and artist"), copy_song, visible=lambda i: bool(api._media.snapshot())),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(lambda i: tr("顯示島", "Show the island"), lambda *_: api.hide(False),
                         default=lambda i: api._hidden, visible=lambda i: api._hidden),
        pystray.MenuItem(lambda i: tr("開啟設定（換樣式、字體、行程、捷徑）", "Settings (styles, fonts, schedule, shortcuts)"), lambda *_: api._open_settings(),
                         default=lambda i: not api._hidden),
        pystray.MenuItem(lambda i: tr("先藏起來", "Hide for now"), lambda *_: island.js("$('tHide').click(); 1") if on_island else api.hide(True), visible=lambda i: not api._hidden),
        pystray.MenuItem(lambda i: tr("島回到螢幕正上方", "Move the island back to the top center"), to_top_center),
        pystray.MenuItem(lambda i: tr("沒在播放時隱藏島", "Hide the island when nothing is playing"), toggle_hide, checked=lambda i: cfg["hideIdle"]),
        pystray.MenuItem(lambda i: tr("毛玻璃（玻璃類的樣式，開著時截圖看不到島）", "Frosted glass (glass styles are hidden in screenshots)"), toggle_glass, checked=lambda i: cfg["glass"]),
        pystray.MenuItem(lambda i: tr("開機自動啟動", "Start with Windows"), toggle_auto, checked=lambda i: winutil.autostart_enabled(), enabled=FROZEN),
        pystray.MenuItem(lambda i: tr("重新載入（畫面怪怪的時候按）", "Reload (if something looks wrong)"), lambda *_: host.call(island.load, island_url())),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(lambda i: tr("結束", "Quit"), quit_app),
    )
    icon = api._tray = pystray.Icon("LyricIsland", tray_image(), tr("歌詞靈動島", "Lyric Island"), menu)

    # 選單打開前重做一次，「暫停」還是「播放」才會是現在的；島上按右鍵也開同一個，往滑鼠的右下方展開
    def tray_click(wparam, lparam):
        if lparam == 0x205:   # 右鍵放開
            icon._update_menu()
        icon._on_notify(wparam, lparam)

    def popup(wparam, lparam):
        icon._update_menu()
        handle, items = icon._menu_handle
        before = winutil.foreground()
        winutil.user32.SetForegroundWindow(icon._hwnd)   # 不是前景視窗的話，點別的地方選單不會關
        x, y = winutil.cursor()
        i = winutil.user32.TrackPopupMenuEx(handle, 0x100, x, y, icon._menu_hwnd, None)   # 0x100：選了哪一項用回傳值拿
        if winutil.foreground() == icon._hwnd:
            winutil.user32.SetForegroundWindow(before)   # 還給原本在打字的視窗
        if i > 0:
            on_island.append(1)
            try:
                items[i - 1](icon)
            finally:
                on_island.clear()
    WM_POPUP = 0x8000 + 20
    icon._message_handlers.update({pystray._win32.win32.WM_NOTIFY: tray_click, WM_POPUP: popup})
    api._menu = lambda: winutil.user32.PostMessageW(icon._hwnd, WM_POPUP, 0, 0)

    def tray_ready(icon):
        icon.visible = True
        # Windows 11 會把新圖示收進「^」，第一次開的人看不到，跳一則通知說明在哪
        if not cfg.get("hello") and not os.environ.get("LYRIC_DATA"):
            cfg["hello"] = True
            save_cfg()
            try:
                there = install.here()
                icon.notify(tr("用 Spotify 電腦版播歌，歌詞就會出現在螢幕上。\n要換樣式：" + ("在開始功能表打開「歌詞靈動島」" if there else "再開一次程式") + "，或按工作列右下角「^」裡的圖示。",
                               "Play a song in the Spotify desktop app and the lyrics show up on your screen.\nTo change styles, open "
                               + ("Lyric Island from the Start menu" if there else "the app again") + " or click its icon under ^ on the taskbar."),
                            tr("歌詞靈動島裝好了", "Lyric Island is installed") if there else tr("歌詞靈動島開好了", "Lyric Island is running"))
            except Exception:  # noqa: BLE001
                log.exception("notify failed")
    threading.Thread(target=icon.run, args=(tray_ready,), name="tray", daemon=True).start()

    host.run()
    api._link.close()
    try:
        icon.stop()
    except Exception:  # noqa: BLE001
        pass
    log.info("exit")
    winutil.end()   # 還有執行緒在等（毛玻璃、面板），直接結束


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log.exception("crash")
        if "--check" in sys.argv:
            winutil.end(4)   # 更新時試開：不跳視窗，直接說不行
        try:
            if "--after" in sys.argv and updater.Updater(APP_VERSION, None).undo():
                log.warning("back to the old version")
                winutil.end(5)
        except Exception:  # noqa: BLE001
            log.exception("undo failed")
        winutil.message_box("歌詞靈動島發生錯誤，詳細內容在\n" + os.path.join(DATA, "log.txt"))
        raise
