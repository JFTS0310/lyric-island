"""claudewatch.py：狀態變化、時間、找 claude、找視窗。工作階段都是假的，不會真的去問 claude，也不會動到真的視窗。"""
import datetime as dt
import json
import os
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import claudewatch  # noqa: E402
import pcwatch  # noqa: E402
from tests.test_pcwatch import Case, Hub, until  # noqa: E402

BASE = 1_800_000_000


def row(i="a", status="idle", name="寫報告", **kw):
    return {"pid": 100, "cwd": r"C:\某處\期末", "kind": "interactive", "startedAt": 0, "sessionId": i, "name": name, "status": status, **kw}


def waiting(i="a", why="permission prompt", **kw):
    return row(i, "waiting", waitingFor=why, **kw)


class Seen(Case):
    """每次 see() 是問到一次，中間隔 after 秒。"""

    def setUp(self):
        self.hub, self.t, self.slept, self.look = Hub(), 1000.0, 0, False
        self.src = claudewatch.Claude(self.hub)
        self.patch(claudewatch, "awake", lambda: self.t)
        self.patch(claudewatch, "time", types.SimpleNamespace(time=lambda: BASE + self.t + self.slept))
        self.patch(claudewatch, "window", lambda pid, folder: 77 if pid == 100 else 0)
        self.patch(claudewatch, "looking", lambda win, name: self.look)
        self.patch(claudewatch._u32, "IsWindow", lambda h: True)
        self.patch(claudewatch, "CHATS", os.path.join(tempfile.gettempdir(), "no-such-chats"))   # 不看這台電腦真的對話

    def see(self, *rows, after=4):
        self.t += after
        return self.src._see(claudewatch.tidy(rows))

    def kinds(self):
        return {i.split(":")[1]: x["kind"] for i, x in self.hub.items.items()}

    def run_for(self, sec, *rows, then=()):
        """跑 sec 秒，再換成 then，連看兩次。"""
        self.see(*rows)
        self.see(*rows, after=sec)
        self.see(*then)
        self.see(*then, after=2)


class Turns(Seen):
    def test_already_waiting_when_we_start(self):
        self.see(waiting(), row("b"))
        self.see(waiting(), row("b"), after=2)
        self.assertEqual((self.kinds(), self.hub.said), ({"a": "wait"}, []))

    def test_wait_is_said_once(self):
        self.see(row(status="busy"))
        self.assertEqual(self.see(waiting()), (True, True))   # 2 秒後再看一次
        self.assertEqual((self.kinds(), self.hub.said), ({"a": "run"}, []))
        self.assertEqual(self.see(waiting(), after=2), (False, False))
        for _ in range(3):
            self.see(waiting())
        self.assertEqual(self.hub.said, [{"what": "wait", "id": "claude:a", "src": "Claude", "title": "寫報告"}])
        self.assertEqual(self.hub.items["claude:a"], {"id": "claude:a", "src": "Claude", "kind": "wait", "icon": "chat", "title": "寫報告", "text": "",
                                                      "go": True, "at": BASE + 1008, "why": "permission"})
        self.see(row(status="busy"))
        self.see(waiting(why="input needed"))
        self.see(waiting(why="input needed"), after=2)
        self.assertEqual((len(self.hub.said), self.hub.items["claude:a"]["why"]), (2, "input"))

    def test_listed_before_said(self):
        """先放進清單再說：網頁收到「在等你」時要找得到那一件。"""
        listed = []
        self.hub.say = lambda what, **kw: listed.append((what, self.hub.items[kw["id"]]["kind"]))
        self.run_for(130, row(status="busy"), then=[waiting()])
        self.run_for(10, row(status="busy"), then=[row()])
        self.assertEqual(listed, [("wait", "wait"), ("done", "end")])

    def test_answered_right_away(self):
        self.see(row(status="busy"))
        self.see(waiting())
        self.see(row(status="busy"), after=2)
        self.assertEqual((self.kinds(), self.hub.said), ({"a": "run"}, []))

    def test_done_after_two_minutes(self):
        self.run_for(130, row(status="busy"), then=[row()])
        self.assertEqual(self.hub.said, [{"what": "done", "id": "claude:a", "src": "Claude", "title": "寫報告", "secs": 136}])
        self.assertEqual((self.kinds(), self.hub.items["claude:a"]["ok"], self.hub.items["claude:a"]["secs"]), ({"a": "end"}, True, 136))
        self.see(row(), after=60)
        self.assertEqual(self.kinds(), {"a": "end"})
        self.see(row(status="busy"))   # 又開始跑
        self.assertEqual((self.kinds(), len(self.hub.said)), ({"a": "run"}, 1))
        self.assertEqual(self.hub.items["claude:a"]["at"], BASE + self.t)

    def test_short_run(self):
        self.see(row(status="busy"))
        self.see(row(status="busy"), after=100)
        self.see(row())
        self.assertEqual((self.kinds(), self.hub.said), ({}, []))

    def test_pause_between_steps(self):
        """停一下又接著跑：不是做完。"""
        self.see(row(status="busy"))
        self.see(row(status="busy"), after=200)
        self.see(row())
        self.see(row(status="busy"), after=2)
        self.assertEqual((self.kinds(), self.hub.said), ({"a": "run"}, []))

    def test_answering_is_not_a_new_run(self):
        """跑 100 秒、等了 5 分鐘、再跑 40 秒：算跑 2 分多鐘，等的時間不算。"""
        self.see(row(status="busy"))
        self.see(row(status="busy"), after=100)
        self.see(waiting())
        self.see(waiting(), after=2)
        self.see(waiting(), after=300)
        self.run_for(40, row(status="busy"), then=[row()])
        self.assertEqual([(x["what"], x.get("secs")) for x in self.hub.said], [("wait", None), ("done", 152)])

    def test_user_is_looking(self):
        self.look = True
        self.run_for(130, row(status="busy"), then=[waiting()])
        self.assertEqual((self.kinds(), self.hub.said), ({"a": "wait"}, []))
        self.run_for(130, row(status="busy"), then=[row()])
        self.assertEqual((self.kinds(), self.hub.said), ({}, []))

    def test_closed(self):
        self.see(row(status="busy"), waiting("b"))
        self.see(row(status="busy"), waiting("b"), after=200)
        self.assertEqual(self.kinds(), {"a": "run", "b": "wait"})
        self.see()
        self.assertEqual((self.kinds(), self.hub.said, self.src.status()["n"]), ({}, [], 0))

    def test_computer_slept(self):
        """跑到一半電腦睡了 8 小時：睡的時間不算，也不會因此說做完了。"""
        self.see(row(status="busy"))
        self.see(row(status="busy"), after=30)
        self.slept = 8 * 3600
        self.see(row(status="busy"), after=10)
        self.assertEqual(BASE + self.t + self.slept - self.hub.items["claude:a"]["at"], 40)
        self.see(row())
        self.assertEqual((self.kinds(), self.hub.said), ({}, []))

    def test_same_name_and_rename(self):
        self.see(row("a", "busy"), row("b", "busy"))
        self.see(row("a", "busy"), waiting("b"))
        self.see(row("a", "busy", name="改過的名字"), waiting("b"), after=2)
        self.assertEqual((self.kinds(), self.hub.items["claude:a"]["title"]), ({"a": "run", "b": "wait"}, "改過的名字"))
        self.assertEqual([x["id"] for x in self.hub.said], ["claude:b"])

    def test_own_menu(self):
        """閒著時自己打開的選單不算等；跑到一半跳出來的要算。"""
        menu = waiting(why="dialog open")
        self.see(row())
        self.see(menu)
        self.see(menu, after=2)
        self.assertEqual((self.kinds(), self.hub.said, self.src.status()["wait"]), ({}, [], 0))
        self.see(row(status="busy"))
        self.see(menu)
        self.see(menu, after=2)
        self.assertEqual((self.kinds(), self.hub.items["claude:a"]["why"], len(self.hub.said)), ({"a": "wait"}, "other", 1))

    def test_background(self):
        """背景的工作階段沒有視窗；失敗了說停了，自己停掉的當作關掉。"""
        bg = {"id": "7f", "cwd": "C:\\x", "kind": "background", "startedAt": 0, "name": "跑測試"}
        self.see({**bg, "state": "working"})
        self.assertEqual((self.kinds(), self.hub.items["claude:7f"]["go"]), ({"7f": "run"}, False))
        self.see({**bg, "state": "blocked"})
        self.see({**bg, "state": "blocked"}, after=2)
        self.assertEqual(self.kinds(), {"7f": "wait"})
        self.run_for(130, {**bg, "state": "working"}, then=[{**bg, "state": "failed"}])
        self.assertEqual([x["what"] for x in self.hub.said], ["wait", "fail"])
        self.assertIs(self.hub.items["claude:7f"]["ok"], False)
        self.run_for(130, {**bg, "state": "working"}, then=[{**bg, "state": "stopped"}])
        self.assertEqual((self.kinds(), len(self.hub.said)), ({}, 2))

    def test_strange_data(self):
        """看不懂的狀態當成閒著，不是工作階段的跳過。"""
        self.see(row("a", "dreaming"), row("b", ["busy"]), {"cwd": "C:\\x"}, None, "x", {"pid": 5, "status": "busy", "waitingFor": {}})
        self.assertEqual(self.src.status(), {"on": False, "ok": True, "why": "", "n": 3, "run": 1, "wait": 0})
        self.assertEqual(self.hub.items["claude:5"]["title"], "Claude")

    def test_no_path_in_what_we_send(self):
        self.run_for(130, row(status="busy", name=None), then=[row(name=None)])
        self.assertEqual(self.hub.said[0]["title"], "期末")
        self.assertNotIn("某處", json.dumps([self.hub.said, self.hub.items], ensure_ascii=False))


class Limit(Seen):
    """額度用完停下來的：不是做完，說幾點恢復。對話檔是假的。"""

    def setUp(self):
        super().setUp()
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        os.mkdir(os.path.join(self.dir.name, "C--x"))
        self.patch(claudewatch, "CHATS", self.dir.name)
        self.n = 0

    def reply(self, i="a", text="好了", error=None, ago=0, **more):
        """i 這個工作階段多一則回覆。"""
        at = dt.datetime.fromtimestamp(BASE + self.t + self.slept - ago, dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        row = {"type": "assistant", "timestamp": at, "message": {"content": [{"type": "text", "text": text}]}, **({"isApiErrorMessage": True, "error": error} if error else {}), **more}
        path = os.path.join(self.dir.name, "C--x", i + ".jsonl")
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, separators=(",", ":"), ensure_ascii=False) + "\n" + json.dumps({"type": "system", "subtype": "turn_duration"}) + "\n")
        self.n += 1
        os.utime(path, ns=(self.n * 10**9, self.n * 10**9))   # 假的時鐘：確定每次的時間都不一樣

    def hit(self, i="a", mins=60, **kw):
        """撞到額度，mins 分鐘後恢復。回傳恢復的時間（整分）。"""
        t = dt.datetime.fromtimestamp(BASE + self.t + self.slept + mins * 60).replace(second=0, microsecond=0)
        self.reply(i, f"You've hit your 5-hour limit · resets {t:%I:%M%p} (Asia/Taipei)".lower().replace("resets 0", "resets "), "rate_limit", **kw)
        return t.timestamp()

    def says(self):
        return [x["what"] for x in self.hub.said]

    def test_limit_is_not_done(self):
        self.see(row(status="busy"))
        self.see(row(status="busy"), after=200)
        till = self.hit()
        self.see(row())
        self.see(row(), after=2)
        self.assertEqual(self.hub.said, [{"what": "limit", "id": "claude:limit", "src": "Claude", "title": "Claude", "till": till}])
        self.assertEqual((self.kinds(), self.hub.items["claude:limit"]["till"]), ({"limit": "limit"}, till))
        self.see(row(), after=600)
        self.assertEqual(self.says(), ["limit"])
        self.see(row(), after=3600)   # 時間到了
        self.assertEqual((self.kinds(), self.says()), ({}, ["limit", "back"]))

    def test_short_run_too(self):
        """才跑幾秒就撞到的也要說。"""
        self.see(row(status="busy"))
        self.hit()
        self.see(row())
        self.assertEqual(self.says(), ["limit"])

    def test_several_at_once(self):
        self.see(row("a", "busy"), row("b", "busy"))
        self.hit("a")
        self.see(row("a"), row("b", "busy"))
        self.hit("b")
        self.see(row("a"), row("b"))
        self.assertEqual((self.kinds(), self.says()), ({"limit": "limit"}, ["limit"]))

    def test_other_account(self):
        """換了帳號接著用：有新的回覆就拿掉，也不說恢復了。同一瞬間別人剛好回完的不算。"""
        self.see(row("a", "busy"), row("b", "busy"))
        self.hit("a")
        self.see(row("a"), row("b", "busy"))
        self.t += 10
        self.reply("b")
        self.see(row("a"), row("b", "busy"))
        self.assertEqual(self.kinds(), {"limit": "limit", "b": "run"})
        self.t += 120
        self.reply("b")
        self.see(row("a"), row("b", "busy"))
        self.assertEqual((self.kinds(), self.says()), ({"b": "run"}, ["limit"]))
        self.see(row("a"), row("b", "busy"), after=7200)
        self.assertEqual(self.says(), ["limit"])

    def test_already_out_when_we_start(self):
        """島剛打開時就用完了：放清單，不說；已經過了的不放。"""
        self.hit("b", mins=-30, ago=3600)
        self.see(row("b"))
        self.assertEqual(self.kinds(), {})
        self.hit()
        self.see(row(), row("b"), after=2)
        self.assertEqual((self.kinds(), len(self.says())), ({"limit": "limit"}, 1))
        src = claudewatch.Claude(self.hub)
        self.hub.said.clear()
        src._see(claudewatch.tidy([row(), row("b")]))
        self.assertEqual((self.kinds(), self.says()), ({"limit": "limit"}, []))

    def test_all_closed(self):
        """Claude 都關掉了，時間到還是要說。"""
        self.see(row(status="busy"))
        self.hit()
        self.see(row())
        self.see()
        self.assertEqual(self.kinds(), {"limit": "limit"})
        self.t += 3700
        self.src._limit(BASE + self.t)
        self.assertEqual((self.kinds(), self.says()), ({}, ["limit", "back"]))

    def test_other_errors(self):
        """連線錯誤停掉的說停了；上一次的錯誤跟這次無關；看不懂幾點的也當成停了。"""
        self.reply(text="API Error: 500", error="server_error")
        self.run_for(130, row(status="busy"), then=[row()])
        self.assertEqual(self.says(), ["done"])
        self.see(row(status="busy"))
        self.see(row(status="busy"), after=200)
        self.reply(text="API Error: 500", error="server_error")
        self.see(row())
        self.see(row(), after=2)
        self.assertEqual((self.says(), self.hub.items["claude:a"]["ok"]), (["done", "fail"], False))
        self.see(row(status="busy"))
        self.see(row(status="busy"), after=200)
        self.reply(text="You've hit your limit", error="rate_limit")
        self.see(row())
        self.see(row(), after=2)
        self.assertEqual(self.says(), ["done", "fail", "fail"])

    def test_resets(self):
        at = dt.datetime(2026, 12, 24, 22, 5).timestamp()
        for text, want in (("resets 2:20am (Asia/Taipei)", (2026, 12, 25, 2, 20)), ("resets 11pm", (2026, 12, 24, 23, 0)), ("resets 12am", (2026, 12, 25, 0, 0)), ("resets 12:30pm", (2026, 12, 25, 12, 30)),
                           ("resets Dec 28, 9am", (2026, 12, 28, 9, 0)), ("resets Jan 2 at 5:30pm", (2027, 1, 2, 17, 30)), ("will reset at 11pm", (2026, 12, 24, 23, 0)), ("resets 10:05pm", (2026, 12, 24, 22, 5))):
            self.assertEqual(claudewatch.resets(text, at), dt.datetime(*want).timestamp(), text)
        for text in ("", "resets soon", "resets Feb 31, 9am", "resets Foo 3, 9am"):
            self.assertEqual(claudewatch.resets(text, at), 0, text)

    def test_last(self):
        """從檔尾找：後面接了很長的東西、子代理的、壞掉的半行都不影響；沒有檔、沒有回覆是 None。"""
        path = os.path.join(self.dir.name, "C--x", "a.jsonl")
        self.assertIsNone(self.src._last("a"))
        till = self.hit()
        self.reply(isSidechain=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"type": "user", "message": {"content": '說 "assistant" 的話' + "x" * 300000}}) + '\n{"type":"assistant","time')
        self.assertEqual(claudewatch.last(path)[1:], ("limit", till))
        with open(path, "w", encoding="utf-8") as f:
            f.write('{"type":"user"}\n')
        self.assertIsNone(claudewatch.last(path))


class Schedule(Case):
    """多久問一次：假的時鐘，等待時時間直接往前跳。"""

    def setUp(self):
        self.t, self.waits, self.hub, self.asked = 0.0, [], Hub(), 0
        self.patch(claudewatch, "time", types.SimpleNamespace(time=lambda: BASE + self.t, monotonic=lambda: self.t))
        self.patch(claudewatch, "awake", lambda: self.t)
        self.patch(claudewatch, "find", lambda: "claude.exe")
        self.patch(claudewatch, "running", lambda exe: self.alive)
        self.patch(claudewatch, "window", lambda pid, folder: 0)
        self.patch(claudewatch, "Folder", lambda path, what: self.folder or self.fail_folder())
        self.patch(claudewatch, "wait", self.wait)
        self.alive, self.folder, self.changes = True, mock.Mock(ring=pcwatch.Event(True)), []

    @staticmethod
    def fail_folder():
        raise OSError("沒有這個資料夾")

    def wait(self, things, sec):
        """changes：資料夾在這些時間有變動。"""
        if self.changes and self.changes[0] <= self.t + sec:
            self.t = max(self.t, self.changes.pop(0))
            return 1
        self.waits.append(round(sec, 1))
        self.t += max(0, sec)

    def go(self, *answers):
        """照順序回答，問完就停。"""
        stop, answers = pcwatch.Event(True), list(answers)

        def ask(exe):
            self.asked += 1
            a = answers.pop(0)
            if not answers:
                stop.set()
            if isinstance(a, Exception):
                raise a
            return a
        self.patch(claudewatch, "ask", ask)
        self.src = claudewatch.Claude(self.hub)
        self.src._run(stop)

    def test_folder_tells_us(self):
        """有資料夾通知：平常很少問，2 秒後的再確認還是準時。"""
        self.go([row(status="busy")], [row(status="busy")], [waiting()], [waiting()], [row()], [row()], [])
        self.assertEqual(self.waits, [20, 20, 2, 20, 60, 60])

    def test_folder_changed(self):
        """變動後 0.3 秒就問，但兩次至少隔 4 秒，一連串的合成一次。"""
        self.changes = [10, 10.1, 11, 12]
        self.go([row()], [row(status="busy")], [row(status="busy")], [])
        self.assertEqual([round(w, 1) for w in self.waits], [.2, 2.3, 20])

    def test_no_folder(self):
        self.folder = None
        self.go([row(status="busy")], [row()], [row()], [])
        self.assertEqual(self.waits, [4, 8, 8])
        self.hub.away, self.waits = 400, []
        self.go([row(status="busy")], [row()], [])
        self.assertEqual(self.waits, [4, 60])

    def test_folder_went_silent(self):
        """狀態變了三次資料夾都沒動：不再靠它。"""
        self.go(*([[row(status="busy")], [row()]] * 2), [row()], [])
        self.assertEqual(self.waits, [20, 60, 20, 8, 8])
        self.folder.close.assert_called_once()

    def test_no_claude_running(self):
        """電腦上沒有 claude 在跑：完全不叫它。"""
        self.alive = False
        stop = pcwatch.Event(True)
        self.patch(claudewatch, "wait", lambda things, sec: self.waits.append(sec) or (0 if len(self.waits) > 2 else None))
        self.patch(claudewatch, "ask", mock.Mock(side_effect=AssertionError))
        claudewatch.Claude(self.hub)._run(stop)
        self.assertEqual(len(self.waits), 3)
        self.assertGreaterEqual(min(self.waits), 30)

    def test_broken_for_a_moment(self):
        """剛好在更新：當作沒變；連續三次才算出錯。"""
        self.go([row(status="busy")], OSError(), ValueError(), [row(status="busy")], [row(status="busy")])
        self.assertEqual(len(self.hub.items), 1)
        with self.assertRaises(OSError):
            self.go([row()], OSError(), OSError(), OSError(), [])

    def test_too_old_or_missing(self):
        with self.assertRaises(pcwatch.Off) as e:
            self.go(pcwatch.Off("old"), [])
        self.assertEqual(str(e.exception), "old")
        self.patch(claudewatch, "find", lambda: "")
        with self.assertRaises(pcwatch.Off) as e:
            self.go([])
        self.assertEqual(str(e.exception), "none")


class Program(Case):
    """找執行檔、讀它印出來的東西。用假的 claude.cmd。"""

    def setUp(self):
        d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(d.cleanup)
        self.dir = d.name
        p = mock.patch.dict(os.environ, {"PATH": "", "USERPROFILE": d.name, "APPDATA": os.path.join(d.name, "漫遊")})
        p.start()
        self.addCleanup(p.stop)

    def file(self, *name, body=""):
        p = os.path.join(self.dir, *name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="") as f:
            f.write(body)
        return p

    def test_find(self):
        self.assertEqual(claudewatch.find(), "")
        npm = self.file("漫遊", "npm", "claude.cmd")
        self.assertEqual(claudewatch.find(), npm)
        native = self.file(".local", "bin", "claude.exe")
        self.assertEqual(claudewatch.find(), native)
        store, path = self.file("WindowsApps", "claude.exe"), self.file("工具", "claude.exe")
        os.environ["PATH"] = f'.;;{os.path.dirname(store)};"{os.path.dirname(path)}"'
        self.assertEqual(claudewatch.find(), path)

    def test_ask(self):
        os.environ["PATH"] = os.path.expandvars(r"%SystemRoot%\System32")
        self.file("a.json", body=json.dumps([row()], ensure_ascii=False))
        exe = self.file("claude.cmd", body='@echo off\r\nif not "%1 %2"=="agents --json" exit /b 9\r\ntype "%~dp0a.json"\r\n')
        self.assertEqual(claudewatch.ask(exe), [row()])
        for text, error in (("", ValueError), ('{"error": 1}', ValueError)):
            self.file("a.json", body=text)
            self.assertRaises(error, claudewatch.ask, exe)

    def test_old_version(self):
        os.environ["PATH"] = os.path.expandvars(r"%SystemRoot%\System32")
        exe = self.file("claude.cmd", body="@echo off\r\necho error: unknown option '--json' 1>&2\r\nexit /b 1\r\n")
        with self.assertRaises(pcwatch.Off) as e:
            claudewatch.ask(exe)
        self.assertEqual(str(e.exception), "old")
        self.file("claude.cmd", body="@echo off\r\nexit /b 1\r\n")
        self.assertRaises(OSError, claudewatch.ask, exe)

    def test_stuck(self):
        """10 秒沒回應就停掉它，連 claude.cmd 底下真正在跑的那個一起。"""
        os.environ["PATH"] = os.path.expandvars(r"%SystemRoot%\System32")
        exe = self.file("claude.cmd", body="@ping -n 60 127.0.0.1\r\n")
        pids, real = [], claudewatch.subprocess.Popen.communicate
        self.patch(claudewatch.subprocess.Popen, "communicate", lambda p, input=None, timeout=None: pids.append(p.pid) or real(p, input, timeout and .5))
        self.assertRaises(claudewatch.subprocess.TimeoutExpired, claudewatch.ask, exe)
        until(lambda: pids[0] not in [up for up, _ in claudewatch.procs().values()])


class Windows(Case):
    """假的視窗：{代號: (程序, 標題, 掛在哪個大視窗)}；c1、c2 是終端機分頁的小視窗。"""

    def use(self, wins, chain, front=0):
        self.patch(claudewatch, "line", lambda pid: chain)
        self.patch(claudewatch, "consoles", lambda: [(h, v[0]) for h, v in wins.items() if v[2] is not None and v[1] == ""])
        self.patch(claudewatch, "_windows", lambda cls=None: iter(wins))
        self.patch(claudewatch, "_pid", lambda h: wins[h][0])
        self.patch(claudewatch, "_text", lambda h: wins[h][1])
        self.patch(claudewatch, "top", lambda h: wins[h][2] or h)
        self.patch(claudewatch._u32, "IsWindowVisible", lambda h: bool(wins[h][1]))
        self.patch(claudewatch._u32, "GetForegroundWindow", lambda: front)

    def test_terminal(self):
        wins = {11: (20, "", 1), 12: (30, "", 1), 1: (9, "✳ 寫報告", None)}
        self.use(wins, [(21, "claude.exe"), (20, "powershell.exe"), (9, "windowsterminal.exe")], front=1)
        self.assertEqual(claudewatch.window(21), 11)
        self.assertTrue(claudewatch.looking(11, "寫報告"))
        self.assertFalse(claudewatch.looking(12, "另一個分頁"))
        del wins[11]
        self.assertTrue(claudewatch.looking(12, "標題沒寫名稱"))   # 只有一個分頁
        self.use(wins, [], front=5)
        self.assertFalse(claudewatch.looking(12, "寫報告"))

    def test_vs_code(self):
        """整合終端機的小視窗沒有掛在看得到的視窗底下：找父程序的，挑標題有資料夾名稱的。"""
        wins = {11: (20, "", 11), 1: (9, "a.py - 別的 - Visual Studio Code", None), 2: (9, "b.py - 期末 - Visual Studio Code", None), 3: (8, "桌面", None)}
        self.use(wins, [(21, "claude.exe"), (20, "pwsh.exe"), (10, "code.exe"), (9, "code.exe"), (8, "explorer.exe")])
        self.assertEqual((claudewatch.window(21, "期末"), claudewatch.window(21, "沒有")), (2, 1))

    def test_no_window(self):
        """別的程式在背景開的：不要指到那個程式所在的終端機或桌面。"""
        wins = {11: (20, "", 11), 1: (9, "別的分頁", None), 3: (8, "桌面", None)}
        self.use(wins, [(21, "claude.exe"), (20, "python.exe"), (9, "windowsterminal.exe"), (8, "explorer.exe")])
        self.assertEqual(claudewatch.window(21), 0)
        self.use(wins, [(21, "claude.exe"), (8, "explorer.exe")])
        self.assertEqual(claudewatch.window(21), 0)

    def test_real_parents(self):
        """真的程序：第一個是自己。"""
        out = claudewatch.line(os.getpid())
        self.assertEqual(out[0], (os.getpid(), os.path.basename(sys.executable).lower()))
        self.assertEqual(claudewatch.line(0xFFFFFFF0), [])

    def test_open(self):
        did, tab = [], [True]
        self.patch(claudewatch, "front", lambda h: did.append(("front", h)) or True)
        self.patch(claudewatch, "pick_tab", lambda h, name: did.append(("tab", h, name)) or tab[0])
        self.patch(claudewatch, "window", lambda pid, folder: {1: 11, 2: 5, 3: 0}[pid])
        self.patch(claudewatch, "top", lambda h: {11: 1, 5: 5}[h])
        self.patch(claudewatch, "looking", lambda win, name: False)
        self.patch(claudewatch._u32, "IsWindow", lambda h: True)
        s = claudewatch.Claude(Hub())
        s._see(claudewatch.tidy([row("a", pid=1), row("b", pid=2), row("c", pid=3)]))
        self.assertEqual([s.open("claude:" + i) for i in "abcd"], [True, True, False, False])
        self.assertEqual(did, [("tab", 1, "寫報告"), ("front", 1), ("front", 5)])   # 只有終端機要選分頁，選好才叫出來
        self.assertEqual(s.hub.said, [])
        tab[0] = False   # 分頁改過名，不知道是哪個：視窗照樣叫出來，但要說
        self.assertTrue(s.open("claude:a"))
        self.assertEqual([(x["what"], x["id"], x["title"]) for x in s.hub.said], [("tab", "claude", "寫報告")])

    def test_front(self):
        """剛換過去時 Windows 會說「現在沒有最前面的視窗」：等它一下，不能當成沒成功（會打開面板，把焦點搶回島上）。"""
        def go(said):
            left, did = list(said), []
            for k, v in (("IsIconic", lambda h: False), ("GetForegroundWindow", lambda: left.pop(0) if len(left) > 1 else left[0]), ("GetWindowThreadProcessId", lambda h, p: 99),
                         ("SetForegroundWindow", lambda h: did.append("set")), ("BringWindowToTop", lambda h: None), ("AttachThreadInput", lambda a, b, on: did.append(on) or True)):
                self.patch(claudewatch._u32, k, v)
            return claudewatch.front(5), did
        self.assertEqual(go([5]), (True, ["set"]))
        self.assertEqual(go([None, None, None, 5]), (True, ["set"]))
        self.assertEqual(go([7, None, 5]), (True, ["set"]))
        self.assertEqual(go([7]), (False, ["set", True, "set", False]))      # Windows 不讓換
        self.assertEqual(go([7] * 12 + [None, 5]), (True, ["set", True, "set", False]))   # 第二次才讓


class Live(Case):
    """真的開執行緒：資料夾有變動就會再問。"""

    def test_folder_change_asks_again(self):
        d = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(d.cleanup)
        rows, asked = [row()], []
        for k, v in (("SESSIONS", d.name), ("find", lambda: "claude.exe"), ("running", lambda exe: True), ("window", lambda pid, folder: 0),
                     ("ask", lambda exe: asked.append(1) or list(rows))):
            self.patch(claudewatch, k, v)
        s = self.run_source(claudewatch.Claude(Hub()))
        until(lambda: asked)
        rows[0] = row(status="busy")
        with open(os.path.join(d.name, "1.json"), "w") as f:
            f.write("x")
        t = time.monotonic()
        until(lambda: s.hub.items, 6)
        self.assertLess(time.monotonic() - t, 5)
        self.assertEqual(s.status(), {"on": True, "ok": True, "why": "", "n": 1, "run": 1, "wait": 0})
        s.stop()
        until(lambda: not s.hub.items)


if __name__ == "__main__":
    unittest.main()
