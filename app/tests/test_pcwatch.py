"""pcwatch.py：開會、專注、藍牙、下載。登錄檔用另外的名字，專注和藍牙用假的；下載真的在暫存資料夾裡改名。"""
import os
import sys
import tempfile
import threading
import time
import unittest
import uuid
import winreg
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pcwatch  # noqa: E402

REAL_WAIT = pcwatch.wait


class Hub:
    """假的 Hub：記下來源送了什麼。"""

    def __init__(self, **cfg):
        self.cfg, self.items, self.said, self.hushed, self.away = cfg, {}, [], [], 0

    def idle(self):
        return self.away

    def put(self, x):
        self.items[x["id"]] = x

    def drop(self, i):
        self.items.pop(i, None)

    def drop_src(self, key):
        self.items = {i: x for i, x in self.items.items() if i.split(":")[0] != key}

    def say(self, what, **kw):
        self.said.append({"what": what, **kw})

    def quiet(self, key, on):
        self.hushed.append((key, on))


def until(fn, sec=5):
    end = time.monotonic() + sec
    while not (v := fn()):
        if time.monotonic() > end:
            raise AssertionError("等不到")
        time.sleep(.005)
    return v


class Case(unittest.TestCase):
    def patch(self, o, k, v):
        p = mock.patch.object(o, k, v)
        p.start()
        self.addCleanup(p.stop)

    def fast(self):
        """本來要等很久的，最多等 0.01 秒。"""
        self.patch(pcwatch, "wait", lambda things, sec=None: REAL_WAIT(things, sec and min(sec, .01)))

    def run_source(self, src):
        """打開，測完關掉並等執行緒真的結束。"""
        self.addCleanup(lambda: until(lambda: src.key not in [t.name for t in threading.enumerate()]))
        self.addCleanup(src.stop)
        src.start()
        return src


class Start(Case):
    def test_error_is_logged_once(self):
        """一直出錯：只記一行，過一陣子再試，不會當掉。"""
        class Bad(pcwatch.Source):
            key, tries = "x", 0

            def _run(self, stop):
                self.tries += 1
                raise OSError("壞了")
        self.fast()
        with self.assertLogs("pc", "WARNING") as logs:
            s = self.run_source(Bad(Hub()))
            until(lambda: s.tries > 5)
        self.assertEqual(len(logs.output), 1)
        self.assertEqual(s.status(), {"on": True, "ok": False, "why": "error"})

    def test_not_on_this_computer(self):
        class No(pcwatch.Source):
            key = "x"

            def _run(self, stop):
                raise pcwatch.Off("none")
        with self.assertNoLogs("pc"):
            s = self.run_source(No(Hub()))
            until(lambda: s.status()["why"])
        self.assertEqual(s.status(), {"on": True, "ok": False, "why": "none"})

    def test_start_twice_and_stop(self):
        """重複開只有一條執行緒；關了又馬上開，舊的結束時不會把新的清掉。"""
        class Slow(pcwatch.Source):
            key = "slow"

            def _run(self, stop):
                self.hub.put({"id": "slow"})
                pcwatch.wait([stop])
                time.sleep(.1)
        s = Slow(Hub())
        s.start()
        s.start()
        until(lambda: s.hub.items)
        self.assertEqual([t.name for t in threading.enumerate()].count("slow"), 1)
        s.stop()
        s.hub.drop_src("slow")
        self.run_source(s)
        until(lambda: s.hub.items)
        until(lambda: [t.name for t in threading.enumerate()].count("slow") == 1)
        self.assertTrue(s.hub.items)
        s.stop()
        until(lambda: not s.hub.items)
        self.assertFalse(s.status()["on"])


# ---------- 開會 ----------
def filetime(t):
    return int((t + 11644473600) * 1e7)


def program(exe, **kw):
    """假的程序；set() 是結束了。"""
    p = pcwatch.Event(True)
    p.exe, p.path = exe, "C:\\x\\" + exe
    return p


ZOOM = {"app": "Zoom", "exe": "Zoom.exe", "use": "mic", "at": 100.0}


class Meeting(unittest.TestCase):
    def test_three_seconds_to_start_five_to_end(self):
        m = pcwatch.Meeting()
        self.assertEqual(m.see(ZOOM, 10), (None, 3))
        self.assertEqual(m.see(ZOOM, 12), (None, 1))
        self.assertEqual(m.see(ZOOM, 13), (ZOOM, None))
        self.assertEqual(m.see(None, 20), (ZOOM, 5))
        self.assertEqual(m.see(None, 24), (ZOOM, 1))
        self.assertEqual(m.see(None, 25), (None, None))

    def test_a_short_beep(self):
        m = pcwatch.Meeting()
        m.see(ZOOM, 10)
        self.assertEqual(m.see(None, 11), (None, None))
        self.assertEqual(m.see(ZOOM, 13), (None, 3))

    def test_reconnect(self):
        """斷線 2 秒又接上：還是同一場，開始的時間不變。換成別的程式就換。"""
        m = pcwatch.Meeting()
        m.see(ZOOM, 10)
        m.see(ZOOM, 13)
        m.see(None, 20)
        self.assertEqual(m.see({**ZOOM, "at": 121.0}, 22), (ZOOM, None))
        self.assertEqual(m.see({**ZOOM, "at": 121.0}, 25), (ZOOM, None))
        teams = {**ZOOM, "app": "Teams", "exe": "ms-teams.exe", "at": 130.0}
        self.assertEqual(m.see(teams, 30), (teams, None))

    def test_long_meeting(self):
        """開了 2 分鐘以上：換耳機停 20 秒不算結束，30 秒才算。程式整個關掉的 5 秒就算。"""
        m, zoom = pcwatch.Meeting(), {**ZOOM, "proc": program("Zoom.exe")}
        m.see(zoom, 10)
        m.see(zoom, 13)
        self.assertEqual(m.see(None, 200), (zoom, 30))
        zoom = {**zoom, "at": 220.0}   # 中間沒有結束，但可能是接著開的下一場：開始的時間重算
        self.assertEqual(m.see(zoom, 220), (zoom, None))
        self.assertEqual(m.see({**zoom, "at": 230.0}, 230), (zoom, None))
        self.assertEqual(m.see(None, 300), (zoom, 30))
        self.assertEqual(m.see(None, 330), (None, None))
        m.see(zoom, 400)
        m.see(zoom, 403)
        zoom["proc"].set()
        self.assertEqual(m.see(None, 900), (zoom, 5))
        self.assertEqual(m.see(None, 905), (None, None))


class Users(Case):
    def setUp(self):
        self.ears = set()
        self.patch(pcwatch.volume, "recording", lambda: self.ears)

    def look(self, *rows, dead=(), skip=()):
        """rows：(mic 或 cam, exe, 開始的時間)；dead：登錄檔說在用、其實沒在跑的。"""
        self.asked = getattr(self, "asked", 0)

        def owner(name, store, start):
            self.asked += 1
            return None if name.split("#")[-1] in dead else program(name.split("#")[-1])
        self.patch(pcwatch, "using", lambda: [(use, "C:#x#" + exe, False, filetime(t)) for use, exe, t in rows])
        self.patch(pcwatch, "owner", owner)
        self.users = getattr(self, "users", None) or pcwatch.Users()
        return [(u["app"], u["use"], round(u["at"])) for u in self.users.now(skip)]

    def test_names_and_both(self):
        self.assertEqual(self.look(), [])
        self.assertEqual(self.look(("mic", "Zoom.exe", 50), ("cam", "Zoom.exe", 60)), [("Zoom", "cam", 50)])
        self.assertEqual(self.look(("mic", "某個會議.exe", 50)), [("某個會議", "mic", 50)])   # 讀不到檔案說明就用檔名

    def test_first_one_first(self):
        self.assertEqual(self.look(("cam", "chrome.exe", 70), ("mic", "Teams.exe", 60)), [("Teams", "mic", 60), ("Chrome", "cam", 70)])

    def test_not_a_meeting(self):
        self.assertEqual(self.look(("mic", "obs64.exe", 50), ("mic", "NVIDIA Broadcast.exe", 50), ("mic", os.path.basename(sys.executable), 50)), [])
        self.assertEqual(self.look(("mic", "Discord.exe", 50), skip={"discord.exe"}), [])

    def test_crashed_program(self):
        """當掉留下的假「使用中」：不算，而且只找一次。"""
        for _ in range(3):
            self.assertEqual(self.look(("mic", "Zoom.exe", 50), dead=("Zoom.exe",)), [])
        self.assertEqual(self.asked, 1)
        self.assertEqual(self.look(("mic", "Zoom.exe", 90)), [("Zoom", "mic", 90)])   # 重新打開的

    def test_registry_not_written(self):
        """有些電腦的 Windows 不再寫登錄檔：聲音服務說誰在錄音就是誰。Teams 用的 WebView2 算 Teams。"""
        a, b, c = 0xFFFFFF00, 0xFFFFFF04, 0xFFFFFF08   # 沒有這種編號，問不到套件名稱
        every, asked = {a: (b, "msedgewebview2.exe"), b: (c, "msedgewebview2.exe"), c: (8, "ms-teams.exe"), 8: (0, "explorer.exe")}, []
        self.patch(pcwatch, "procs", lambda: asked.append(1) or every)
        self.patch(pcwatch.time, "time", lambda: 1000.0)
        self.ears = {a}
        self.assertEqual(self.look(), [("Teams", "mic", 1000)])
        self.patch(pcwatch.time, "time", lambda: 1060.0)
        self.assertEqual(self.look(), [("Teams", "mic", 1000)])   # 一直是同一次
        self.assertEqual(self.look(("cam", "ms-teams.exe", 990)), [("Teams", "cam", 990)])   # 兩邊都有：同一個程式
        self.ears = None
        self.assertEqual(self.look(), [("Teams", "mic", 1000)])   # 剛好問不到：當作沒變
        self.assertEqual(len(asked), 1)
        self.ears = set()
        self.assertEqual(self.look(), [])
        self.ears = {a}   # 一般安裝的程式用 WebView2 收音：登錄檔寫的是 WebView2，不能變成兩個
        every[c] = (8, "VoiceApp.exe")
        web = ("mic", "msedgewebview2.exe", 990)
        self.assertEqual(self.look(web), [("VoiceApp", "mic", 990)])
        self.assertEqual(self.look(web, ("cam", "msedgewebview2.exe", 995)), [("VoiceApp", "cam", 990)])
        self.assertEqual(self.look(web, skip={"voiceapp.exe"}), [])   # 按一次「這個不算」就好
        self.ears = set()
        self.assertEqual(self.look(web), [("msedgewebview2", "mic", 990)])
        every[a] = (8, "obs64.exe")
        self.ears = {a}
        self.assertEqual(self.look(), [])

    def test_store_claude(self):
        """商店版的 Claude 語音輸入也不算開會。"""
        self.patch(pcwatch, "using", lambda: [("mic", "Claude_pzs8sxrjxfjjc", True, filetime(50))])
        self.patch(pcwatch, "owner", lambda name, store, start: program("claude.exe"))
        self.assertEqual(pcwatch.Users().now(), [])

    def test_part_of_windows(self):
        """Windows 自己的（語音輸入、即時輔助字幕）在用麥克風不算開會。遠端桌面算：裡面可能在開會。"""
        for exe, want in (("SpeechRuntime.exe", []), ("LiveCaptions.exe", []), ("mstsc.exe", ["mstsc.exe"])):
            p = program(exe)
            p.path = os.path.expandvars("%SystemRoot%\\System32\\") + exe
            self.patch(pcwatch, "using", lambda: [("mic", "C:#x#" + exe, False, filetime(50))])
            self.patch(pcwatch, "owner", lambda name, store, start: p)
            self.assertEqual([u["exe"] for u in pcwatch.Users().now()], want)

    def test_host_on_this_computer(self):
        self.assertEqual(pcwatch.host(os.getpid(), pcwatch.procs()), (os.path.basename(sys.executable), False))
        self.assertEqual(pcwatch.host(0xFFFFFF00, {}), ("", False))

    def test_owner_not_runtime_broker(self):
        """商店的程式：Windows 幫它開的 RuntimeBroker 也掛著同一個套件名稱，早開也不是它。"""
        paths = {4: r"C:\Windows\System32\RuntimeBroker.exe", 8: r"C:\Program Files\WindowsApps\MSTeams\ms-teams.exe", 12: r"C:\Program Files\WindowsApps\MSTeams\helper.exe"}
        self.patch(pcwatch, "WINDOWS", "c:\\windows\\")
        self.patch(pcwatch, "procs", lambda: {pid: (0, os.path.basename(p)) for pid, p in paths.items()})
        self.patch(pcwatch, "Handle", lambda h: mock.Mock(h=h))
        self.patch(pcwatch, "family", lambda p: "MSTeams_8wekyb3d8bbwe")
        self.patch(pcwatch, "born", lambda p: p.h)

        def path(h, flag, buf, n):
            buf.value = paths[h]
            return 1
        self.patch(pcwatch._k32, "OpenProcess", lambda right, keep, pid: pid)
        self.patch(pcwatch._k32, "QueryFullProcessImageNameW", path)
        self.assertEqual(pcwatch.owner("MSTeams_8wekyb3d8bbwe", True, 99).exe, "ms-teams.exe")

    def test_owner_on_this_computer(self):
        """真的程序：比它早的「開始」不是它。"""
        me = os.path.basename(sys.executable)
        p = pcwatch.owner("C:#x#" + me.upper(), False, filetime(time.time()))
        self.assertEqual((p.exe.lower(), p.on()), (me.lower(), False))
        self.assertTrue(os.path.isabs(p.path))
        self.assertIsNone(pcwatch.owner("C:#x#" + me, False, filetime(1e9)))
        self.assertIsNone(pcwatch.owner("NoSuchApp_8wekyb3d8bbwe", True, filetime(time.time())))

    def test_describe(self):
        self.assertTrue(pcwatch.describe(os.path.expandvars(r"%SystemRoot%\System32\cmd.exe")))
        self.assertEqual(pcwatch.describe(r"C:\沒有這個\某程式.exe"), "某程式")


class Meet(Case):
    def setUp(self):
        key = r"Software\LyricIsland-unittest-" + uuid.uuid4().hex[:8]
        for k, v in (("STORE", key), ("START", .05), ("END", .05)):
            self.patch(pcwatch, k, v)
        self.patch(pcwatch, "owner", lambda name, store, start: self.proc)
        self.patch(pcwatch.volume, "recording", lambda: self.ears)
        self.proc, self.hub, self.ears = program("Zoom.exe"), Hub(), set()
        self.keys = []
        self.addCleanup(lambda: [winreg.DeleteKey(winreg.HKEY_CURRENT_USER, k) for k in sorted(self.keys, key=len, reverse=True)])
        for sub in ("", r"\microphone", r"\webcam", r"\microphone\NonPackaged", r"\webcam\NonPackaged"):
            self.make(key + sub)
        self.use("microphone", time.time() - 99, stop=time.time() - 50)

    def make(self, key):
        if key not in self.keys:
            self.keys.append(key)
        return winreg.CreateKey(winreg.HKEY_CURRENT_USER, key)

    def use(self, cap, start, stop=None, name=r"NonPackaged\C:#x#Zoom.exe"):
        with self.make(f"{pcwatch.STORE}\\{cap}\\{name}") as k:
            winreg.SetValueEx(k, "LastUsedTimeStart", 0, winreg.REG_QWORD, filetime(start))
            winreg.SetValueEx(k, "LastUsedTimeStop", 0, winreg.REG_QWORD, filetime(stop) if stop else 0)

    def test_from_start_to_end(self):
        s, at = self.run_source(pcwatch.Meet(self.hub)), time.time()
        time.sleep(.1)
        self.assertEqual((s.status(), self.hub.items), ({"on": True, "ok": True, "why": "", "now": None, "skip": []}, {}))
        self.use("microphone", at)
        x = dict(until(lambda: self.hub.items.get("meet")))
        self.assertAlmostEqual(x.pop("at"), at, delta=.01)
        self.assertEqual(x, {"id": "meet", "src": "Zoom", "kind": "meet", "icon": "mic", "title": "Zoom", "text": "", "go": False})
        until(lambda: self.hub.hushed == [("meet", True)])
        self.assertEqual({**s.status()["now"], "at": 0}, {"app": "Zoom", "exe": "Zoom.exe", "use": "mic", "at": 0})
        self.use("webcam", at + 1)
        until(lambda: self.hub.items["meet"]["icon"] == "cam")
        self.use("microphone", at, stop=at + 5)
        self.use("webcam", at + 1, stop=at + 5)
        until(lambda: not self.hub.items)
        until(lambda: self.hub.hushed == [("meet", True), ("meet", False)])

    def test_program_killed(self):
        """會議程式當掉，登錄檔還寫著使用中：一樣要結束，不能讓島永遠安靜。"""
        self.use("microphone", time.time())
        self.run_source(pcwatch.Meet(self.hub))
        until(lambda: self.hub.items)
        p, self.proc = self.proc, None
        p.set()
        until(lambda: not self.hub.items)
        until(lambda: self.hub.hushed[-1] == ("meet", False))

    def test_skip(self):
        """使用者說這個不算開會：馬上結束，不用像真的停了那樣等。"""
        self.patch(pcwatch, "END", 60)
        self.patch(pcwatch, "LATE", 60)
        self.use("microphone", time.time())
        s = self.run_source(pcwatch.Meet(self.hub))
        until(lambda: self.hub.items)
        self.hub.cfg["linkSkip"] = ["ZOOM.exe"]
        self.assertEqual((s.status()["now"], s.status()["skip"]), (None, ["ZOOM.exe"]))
        until(lambda: not self.hub.items)
        until(lambda: self.hub.hushed == [("meet", True), ("meet", False)])

    def test_too_long(self):
        """麥克風占了 6 小時：不再安靜，但設定裡看得到是誰。"""
        self.patch(pcwatch, "TOO_LONG", .6)
        self.use("microphone", time.time())
        s = self.run_source(pcwatch.Meet(self.hub))
        until(lambda: self.hub.items)
        until(lambda: not self.hub.items)
        until(lambda: self.hub.hushed[-1] == ("meet", False))
        self.assertEqual(s.status()["now"]["app"], "Zoom")

    def test_behind_a_resident_program(self):
        """常駐的程式早就占著麥克風：後來真的開會還是要看到。"""
        self.patch(pcwatch, "owner", lambda name, store, start: program(name.split("#")[-1]))
        self.use("microphone", time.time() - 7 * 3600, name=r"NonPackaged\C:#x#常駐.exe")
        s = self.run_source(pcwatch.Meet(self.hub))
        self.assertEqual(until(lambda: s.status()["now"])["exe"], "常駐.exe")
        time.sleep(.1)
        self.assertEqual(self.hub.items, {})
        self.use("microphone", time.time())
        until(lambda: self.hub.items.get("meet", {}).get("title") == "Zoom")
        self.assertEqual(s.status()["now"]["app"], "Zoom")

    def test_store_app(self):
        """商店的程式：設定、錄音機、語音輸入不算，Teams 算。"""
        self.proc = program("ms-teams.exe")
        for name in ("windows.immersivecontrolpanel_cw5n1h2txyewy", "Microsoft.WindowsSoundRecorder_8wekyb3d8bbwe", "MicrosoftWindows.Client.CBS_cw5n1h2txyewy"):
            self.use("microphone", time.time(), name=name)
        s = self.run_source(pcwatch.Meet(self.hub))
        time.sleep(.2)
        self.assertIsNone(s.status()["now"])
        self.use("microphone", time.time(), name="MSTeams_8wekyb3d8bbwe")
        self.assertEqual(until(lambda: self.hub.items.get("meet"))["title"], "Teams")

    def test_registry_not_written(self):
        """登錄檔一直沒變，只有聲音服務知道：一樣從開始到結束。"""
        self.patch(pcwatch, "EAR", .02)
        self.patch(pcwatch, "EAR_ON", .02)
        s = self.run_source(pcwatch.Meet(self.hub))
        time.sleep(.1)
        self.assertEqual(self.hub.items, {})
        self.ears = {0xFFFFFF00}
        self.assertEqual(until(lambda: self.hub.items.get("meet"))["title"], "Zoom")
        until(lambda: self.hub.hushed == [("meet", True)])
        self.assertAlmostEqual(s.status()["now"]["at"], time.time(), delta=2)
        self.ears = set()
        until(lambda: not self.hub.items)
        until(lambda: self.hub.hushed == [("meet", True), ("meet", False)])

    def test_no_such_registry(self):
        """登錄檔沒有那一塊、聲音服務也問不到，才是沒辦法用。"""
        self.patch(pcwatch, "STORE", r"Software\LyricIsland-unittest-沒有")
        s = self.run_source(pcwatch.Meet(self.hub))
        time.sleep(.1)
        self.assertEqual(s.status()["why"], "")
        s.stop()
        self.ears = None
        s = self.run_source(pcwatch.Meet(Hub()))
        self.assertEqual(until(lambda: s.status()["why"]), "none")


# ---------- 專注、勿擾 ----------
class Switch:
    """假的專注模式、勿擾：改了就通知。"""
    is_focus_active, notification_mode = False, 0

    def __init__(self):
        self.fns = []

    def add(self, fn):
        self.fns.append(fn)
        return fn

    def remove(self, fn):
        self.fns.remove(fn)
    add_is_focus_active_changed = add_notification_mode_changed = add
    remove_is_focus_active_changed = remove_notification_mode_changed = remove

    def turn(self, **v):
        self.__dict__.update(v)
        for f in self.fns:
            f(self, None)


class Focus(Case):
    def setUp(self):
        self.foc, self.dnd, self.hub = Switch(), Switch(), Hub()
        self.patch(pcwatch, "focus_api", lambda: (self.foc, self.dnd))

    def start(self):
        """打開，等它看完第一輪。"""
        waits = []
        self.patch(pcwatch, "wait", lambda things, sec=None: waits.append(1) or REAL_WAIT(things, sec))
        self.src = self.run_source(pcwatch.Focus(self.hub))
        until(lambda: waits)

    def test_focus_then_do_not_disturb(self):
        self.start()
        self.foc.turn(is_focus_active=True)
        x = until(lambda: self.hub.items.get("focus"))
        self.assertEqual((x["kind"], x["icon"], x["why"], x["go"]), ("focus", "moon", "focus", False))
        until(lambda: self.hub.hushed == [("focus", True)])
        self.dnd.turn(notification_mode=1)   # 專注時 Windows 會自己開勿擾
        time.sleep(.05)
        self.assertEqual((self.src.status(), self.hub.items["focus"]["why"]), ({"on": True, "ok": True, "why": "", "now": True, "usual": False}, "focus"))
        self.foc.turn(is_focus_active=False)
        until(lambda: self.hub.items["focus"]["why"] == "dnd")
        self.dnd.turn(notification_mode=0)
        until(lambda: not self.hub.items)
        until(lambda: self.hub.hushed[-1] == ("focus", False))
        self.src.stop()
        until(lambda: not self.foc.fns and not self.dnd.fns)   # 登記的都取消

    def test_do_not_disturb_already_on(self):
        """一開始就開著的勿擾不算；關掉再開的才算。專注模式不受影響。"""
        self.dnd.notification_mode = 1
        self.start()
        self.assertEqual((self.hub.items, self.src.status()["now"], self.src.status()["usual"]), ({}, False, True))   # 設定裡要說「不算」，不能說沒開
        self.foc.turn(is_focus_active=True)
        until(lambda: self.hub.items)
        self.foc.turn(is_focus_active=False)
        until(lambda: not self.hub.items)
        self.dnd.turn(notification_mode=0)
        time.sleep(.05)
        self.dnd.turn(notification_mode=2)
        self.assertEqual(until(lambda: self.hub.items.get("focus"))["why"], "dnd")
        self.assertFalse(self.src.status()["usual"])

    def test_do_not_disturb_too_long(self):
        self.start()
        self.patch(pcwatch, "TOO_LONG", .1)
        self.dnd.turn(notification_mode=1)
        until(lambda: self.hub.hushed == [("focus", True)])
        time.sleep(.15)
        self.dnd.turn()   # 60 秒才看一次，這裡直接叫它看
        until(lambda: self.hub.hushed == [("focus", True), ("focus", False)])
        self.assertEqual(self.hub.items, {})

    def test_off_while_focusing(self):
        self.start()
        self.foc.turn(is_focus_active=True)
        until(lambda: self.hub.hushed)
        self.src.stop()
        until(lambda: self.hub.hushed[-1] == ("focus", False) and not self.hub.items)


class OldWindows(Case):
    def test_no_focus_at_all(self):
        self.patch(pcwatch, "focus_api", lambda: (None, None))
        s = self.run_source(pcwatch.Focus(Hub()))
        self.assertEqual(until(lambda: s.status()["why"]), "none")

    def test_real_api(self):
        """真的問 Windows：不管支不支援都不能出錯。"""
        self.assertEqual(len(pcwatch.focus_api()), 2)


# ---------- 藍牙 ----------
def dev(name="假耳機", on=True, pct=None, head=True):
    return {"name": name, "on": on, "pct": pct, "head": head}


class Devices(unittest.TestCase):
    def setUp(self):
        self.d = pcwatch.Devices()

    def see(self, t, **boxes):
        return self.d.see(boxes, t)

    def test_already_connected(self):
        self.assertEqual(self.see(0, a=dev(pct=80), b=dev("假滑鼠", pct=15, head=False)), ([], False))
        self.assertEqual(self.see(300, a=dev(pct=79), b=dev("假滑鼠", pct=15, head=False)), ([], False))

    def test_connect_and_wait_for_battery(self):
        self.see(0, a=dev(on=False, pct=80))
        self.assertEqual(self.see(10, a=dev(pct=80)), ([], True))   # 80 是上次的
        self.assertEqual(self.see(12, a=dev(pct=55)), ([("head", "假耳機", 55)], False))
        self.assertEqual(self.see(20, a=dev(pct=55)), ([], False))

    def test_battery_never_comes(self):
        self.see(0)
        self.assertEqual(self.see(10, a=dev()), ([], True))
        self.assertEqual(self.see(14, a=dev()), ([], True))
        self.assertEqual(self.see(15, a=dev()), ([("head", "假耳機", None)], False))

    def test_low_once(self):
        self.see(0, a=dev(pct=25))
        says = [self.see(t, a=dev(pct=p))[0] for t, p in ((300, 20), (600, 15), (900, 25), (1200, 18), (1500, 30), (1800, 20))]
        self.assertEqual(says, [[("low", "假耳機", 20)], [], [], [], [], [("low", "假耳機", 20)]])

    def test_connected_with_low_battery(self):
        """接上時已經說了 15%，不用再說一次快沒電。"""
        self.see(0, a=dev(on=False, pct=40))
        self.see(10, a=dev(pct=40))
        self.assertEqual(self.see(11, a=dev(pct=15))[0], [("head", "假耳機", 15)])
        self.assertEqual(self.see(400, a=dev(pct=10))[0], [])

    def test_mouse_only_when_low(self):
        mouse = dict(name="假滑鼠", head=False)
        self.see(0, a=dev(on=False, pct=40, **mouse))
        self.see(10, a=dev(pct=40, **mouse))
        self.assertEqual(self.see(12, a=dev(pct=38, **mouse)), ([], False))
        self.assertEqual(self.see(300, a=dev(pct=19, **mouse))[0], [("low", "假滑鼠", 19)])
        self.see(301, a=dev(on=False, pct=19, **mouse))   # 滑鼠睡著又醒來
        self.assertEqual([self.see(t, a=dev(pct=19, **mouse))[0] for t in (400, 406, 410)], [[], [], []])

    def test_bad_signal(self):
        """一分鐘內斷了又接：只說一次。"""
        self.see(0)
        self.assertEqual(len(self.see(10, a=dev(pct=50))[0]), 1)
        self.see(20, a=dev(on=False, pct=50))
        self.see(30, a=dev(pct=50))
        self.assertEqual(self.see(35, a=dev(pct=50)), ([], False))
        self.see(100, a=dev(on=False, pct=50))
        self.see(110, a=dev(pct=50))
        self.assertEqual(self.see(115, a=dev(pct=50))[0], [("head", "假耳機", 50)])

    def test_bluetooth_off_and_on(self):
        """關掉再打開：連著的是剛接上的，電量要等它更新；說過快沒電的不要再說。"""
        self.see(0, a=dev(pct=80), b=dev("假鍵盤", pct=25, head=False))
        self.assertEqual(self.see(9, a=dev(pct=80), b=dev("假鍵盤", pct=20, head=False))[0], [("low", "假鍵盤", 20)])
        self.d.back()
        keys = dev("假鍵盤", pct=20, head=False)
        self.assertEqual(self.see(100, a=dev(pct=80), b=keys), ([], True))
        self.assertEqual(self.see(102, a=dev(pct=40), b=keys), ([("head", "假耳機", 40)], True))
        self.assertEqual(self.see(106, a=dev(pct=40), b=keys), ([], False))
        self.d.back()   # 一分鐘內又關又開：不再說接上了，但這時才更新成快沒電要說，之後不重複
        self.assertEqual(self.see(140, a=dev(pct=40), b=keys), ([], True))
        self.assertEqual(self.see(142, a=dev(pct=15), b=keys), ([("low", "假耳機", 15)], True))
        self.assertEqual(self.see(150, a=dev(pct=10), b=keys), ([], False))
        d = pcwatch.Devices()   # 打開時還沒有藍牙
        d.back()
        self.assertEqual(d.see({"a": dev(pct=80)}, 0), ([("head", "假耳機", 80)], False))

    def test_unpaired(self):
        self.see(0, a=dev(pct=50))
        self.see(10)
        self.assertEqual(self.d.all, {})


NODES = [(r"BTHENUM\Dev_AABBCCDDEEFF\7&1", "假耳機", True, None, b"A"),
         (r"BTHENUM\{0000110b-0000-1000-8000-00805f9b34fb}_VID&1\7&2", "假耳機 Stereo", True, None, b"A"),
         (r"BTHENUM\{0000111e-0000-1000-8000-00805f9b34fb}_VID&1\7&3", "假耳機 Hands-Free", True, 80, b"A"),
         (r"BTHLE\Dev_112233445566\8&1", "假滑鼠", False, 40, b"B"),
         (r"BTHLEDEVICE\{00001812-0000-1000-8000-00805f9b34fb}\9&1", "", False, None, b"B"),
         (r"BTH\MS_BTHBRB\6&3", "Microsoft Bluetooth Enumerator", False, None, b"\0" * 8 + b"\xff" * 8)]


class Bluetooth(Case):
    def test_one_headset_many_nodes(self):
        self.assertEqual(pcwatch.paired(NODES), {b"A": dev(pct=80), b"B": dev("假滑鼠", False, 40, False)})
        le = (r"BTHLE\Dev_AABBCCDDEEFF\8&2", "", True, None, b"A")   # 同一副還有 LE 的那一組，沒有名稱
        self.assertEqual(pcwatch.paired([*NODES, le])[b"A"], dev(pct=80))

    def test_phone_is_not_a_headset(self):
        """用電腦接電話的手機：聲音的節點跟耳機一樣，走近不要說「已連線」。"""
        phone = [(r"BTHENUM\Dev_AABBCCDDEE00\7&9", "假手機", True, 40, b"C"), (r"BTHHFENUM\BthHFPAudio\8&9", "", True, None, b"C"),
                 (r"BTHENUM\{0000111f-0000-1000-8000-00805f9b34fb}_VID&1\7&8", "", True, None, b"C")]
        self.assertEqual(pcwatch.paired(phone), {b"C": dev("假手機", pct=40, head=False)})

    def test_real_nodes(self):
        """真的問 Windows：沒有藍牙的電腦是空的，不能出錯。"""
        self.assertTrue(all(len(x) == 5 for x in pcwatch.bt_nodes()))

    def test_connect(self):
        self.fast()
        nodes = [NODES[3]]
        self.patch(pcwatch, "bt_radio", lambda: pcwatch.Event())   # 不是藍牙晶片，登記不了通知：改成一直看
        self.patch(pcwatch, "bt_nodes", lambda: list(nodes))
        hub = Hub()
        s = self.run_source(pcwatch.Bluetooth(hub))
        until(lambda: s.status()["list"])
        nodes[:] = NODES
        until(lambda: hub.said)
        self.assertEqual(hub.said, [{"what": "head", "id": "bt:假耳機", "src": "Bluetooth", "title": "假耳機", "pct": 80}])
        self.assertEqual(s.status()["list"], [{"name": "假耳機", "pct": 80, "on": True}, {"name": "假滑鼠", "pct": 40, "on": False}])

    def test_turned_off_and_on(self):
        """關掉藍牙：說沒有；再打開，接上的耳機要說。"""
        self.fast()
        radio = [None]
        self.patch(pcwatch, "bt_radio", lambda: radio[0])
        self.patch(pcwatch, "bt_nodes", lambda: NODES)
        s = self.run_source(pcwatch.Bluetooth(Hub()))
        until(lambda: s.status()["why"])
        self.assertEqual(s.status(), {"on": True, "ok": False, "why": "none", "list": []})
        radio[0] = pcwatch.Event()
        until(lambda: s.hub.said)
        self.assertEqual((s.status()["ok"], len(s.status()["list"]), s.hub.said[0]["title"]), (True, 2, "假耳機"))
        radio[0] = None
        self.assertEqual(until(lambda: s.status()["why"]), "none")


# ---------- 下載 ----------
GUID = "3f2504e0-4f89-41d3-9a0c-0305e82c3301.tmp"


class Names(unittest.TestCase):
    def feed(self, *pairs):
        r = pcwatch.Renames()
        return [n for old, new in pairs for n in r.feed([(4, old), (5, new)])]

    def test_browser_names(self):
        self.assertEqual(self.feed((GUID, "Unconfirmed 1234.crdownload"), ("Unconfirmed 1234.crdownload", "報告.pdf")), ["報告.pdf"])
        self.assertEqual(self.feed((GUID, "小檔.png")), ["小檔.png"])
        self.assertEqual(self.feed(("AbCdEf12.zip.part", "資料.zip"), ("x.partial", "x.msi")), ["資料.zip", "x.msi"])

    def test_not_a_download(self):
        """Word 存檔、解壓縮、自己改名。"""
        self.assertEqual(self.feed(("~WRD0001.tmp", "報告.docx"), ("報告.docx", "~WRL0002.tmp"), ("a.txt", "b.txt"), ("new.tmp", "設定.json")), [])

    def test_two_batches(self):
        """改名前、後分兩批送來也認得。"""
        r = pcwatch.Renames()
        self.assertEqual(r.feed([(1, "x.crdownload"), (3, "x.crdownload"), (4, "x.crdownload")]), [])
        self.assertEqual(r.feed([(5, "x.zip"), (3, "x.zip")]), ["x.zip"])
        self.assertEqual(r.feed([(5, "y.zip")]), [])

    def test_shorten(self):
        self.assertEqual(pcwatch.shorten("報告.pdf"), "報告.pdf")
        self.assertEqual(pcwatch.shorten("2026_annual_report_final_version_3.pdf"), "2026_annual_report_fi…on_3.pdf")
        x = pcwatch.shorten("一二三四五六七八九十一二三四五六七八九十.docx")
        self.assertTrue(x.startswith("一二三四五") and x.endswith("…七八九十.docx") and len(x) < 20, x)
        self.assertLess(len(pcwatch.shorten("a." + "b" * 200)), 31)


class Downloads(Case):
    def setUp(self):
        d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(d.cleanup)
        self.dir, self.hub, self.shown = d.name, Hub(), []
        self.patch(pcwatch, "downloads_dir", lambda: self.dir)
        self.patch(pcwatch, "reveal", lambda p: self.shown.append(p) or True)
        self.src = self.run_source(pcwatch.Downloads(self.hub))
        time.sleep(.1)

    def file(self, name):
        p = os.path.join(self.dir, name)
        with open(p, "wb") as f:
            f.write(b"x")
        return p

    def download(self, name):
        os.replace(self.file(name + ".crdownload"), os.path.join(self.dir, name))

    def test_download(self):
        self.download("報告.pdf")
        until(lambda: self.hub.said)
        self.assertEqual(self.hub.said, [{"what": "dl", "id": "dl:1", "src": "Downloads", "title": "報告.pdf"}])
        self.assertTrue(self.src.open("dl:1"))
        self.assertEqual(self.shown, [os.path.join(self.dir, "報告.pdf")])
        self.assertFalse(self.src.open("dl:2") or self.src.open(r"dl:C:\Windows\notepad.exe") or self.src.open(None))
        os.remove(self.shown[0])
        self.assertFalse(self.src.open("dl:1"))   # 刪掉了

    def test_several_at_once(self):
        for n in ("a.zip", "b.zip", "c.zip"):
            self.download(n)
        until(lambda: self.hub.said)
        self.assertEqual([x["title"] for x in self.hub.said], ["a.zip +2"])

    def test_not_downloads(self):
        """自己存的、改名的、下載到一半取消的都不說。"""
        os.replace(self.file("a.txt"), os.path.join(self.dir, "b.txt"))
        os.remove(self.file("c.zip.crdownload"))
        time.sleep(1.3)
        self.assertEqual(self.hub.said, [])

    def test_folder_gone(self):
        self.src.stop()
        until(lambda: "dl" not in [t.name for t in threading.enumerate()])
        self.dir = os.path.join(self.dir, "沒有")
        self.src.start()
        self.assertEqual(until(lambda: self.src.status()["why"]), "none")


class RealFolder(unittest.TestCase):
    def test_gone_while_watching(self):
        """剛有變動、資料夾接著整個不見（搬走「下載」）：登記不了下一次，close() 不能一直等。"""
        d = tempfile.mkdtemp()
        f = pcwatch.Folder(d)
        os.rmdir(d)
        self.assertRaises(OSError, f._ask)
        t = threading.Thread(target=f.close, daemon=True)
        t.start()
        t.join(3)
        self.assertFalse(t.is_alive())

    def test_where(self):
        self.assertRegex(pcwatch.downloads_dir(), r"^([A-Z]:\\.+|\\\\.+|)$")


if __name__ == "__main__":
    unittest.main()
