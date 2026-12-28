"""選幾個程式的 Windows 通知放到島上。給 link.py 的 Hub 用，打開那個開關才載入。

「有新通知」的事件一般程式收不到，所以每秒看一次通知中心那個檔案的時間（4 微秒），變了才去讀（約 20 毫秒）。
內容只交給島顯示，不存檔、不寫進紀錄；沒選的程式只讀名稱。
"""
import os

from pcwatch import Off, Source, clean, wait

FILES = [os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Notifications", "wpndatabase.db" + x) for x in ("-wal", "")]


def stamp():
    """通知中心的檔案最後什麼時候寫的：有新通知、清掉通知都會變。沒有這個檔的是 0。"""
    out = []
    for p in FILES:
        try:
            out.append(os.stat(p).st_mtime_ns)
        except OSError:
            out.append(0)
    return out


class Center:
    """Windows 的通知中心。"""

    def __init__(self):
        try:
            import winrt.windows.applicationmodel  # noqa: F401  有它才問得到程式名稱
            from winrt.windows.ui.notifications import KnownNotificationBindings, NotificationKinds
            from winrt.windows.ui.notifications.management import UserNotificationListener
        except ImportError:
            raise Off("none") from None
        self._me, self._kind, self._look = UserNotificationListener.current, NotificationKinds.TOAST, KnownNotificationBindings.toast_generic
        ok = int(self._me.get_access_status())
        if ok == 0:   # 還沒問過
            self._me.request_access_async()
        if ok != 1:
            raise Off("denied")

    def all(self):
        return {n.id: n for n in self._me.get_notifications_async(self._kind).get()}

    def app(self, n):
        """(程式的編號, 名稱)；程式已經移除的問不到。"""
        try:
            a = n.app_info
            return a.app_user_model_id, clean(a.display_info.display_name, 24)
        except OSError:
            return "", ""

    def text(self, n):
        b = n.notification.visual.get_binding(self._look)
        return [t for t in (clean(x.text, 200) for x in (b.get_text_elements() if b else ())) if t]


class Toasts(Source):
    key, again = "toast", 10   # 沒有允許：十秒後再看一次

    def __init__(self, hub):
        super().__init__(hub)
        self._apps, self._from = {}, {}   # 看過的程式 {編號: 名稱}；放上島的 {item 編號: 程式編號}

    def _picked(self):
        return {a["id"]: a["name"] for a in self.hub.cfg.get("linkToast") or []}

    def status(self):
        on = self._picked()
        return {**super().status(), "apps": sorted(({"id": i, "name": n, "on": i in on} for i, n in {**self._apps, **on}.items()), key=lambda a: a["name"].lower())}

    def open(self, item_id):
        """打開送通知的那個程式。"""
        app = self._from.get(item_id)
        if app:
            os.startfile("shell:AppsFolder\\" + app)
        return bool(app)

    def _clear(self):
        self._from = {}
        super()._clear()

    def _run(self, stop):
        center, was, old = Center(), None, None
        self._why = ""
        while True:
            now = stamp()
            if now != was or not any(now):
                was, have = now, center.all()
                for i in sorted(have.keys() - (old or ())):
                    app, name = center.app(have[i])
                    if app:
                        self._apps[app] = name or app
                    if old is not None and app in self._picked() and not stop.on():   # 打開之前就有的不說
                        self._show(i, app, name, center.text(have[i]))
                for k in [k for k in self._from if int(k[6:]) not in have]:   # 在 Windows 那邊點開、清掉了
                    del self._from[k]
                    self.hub.drop(k)
                old = set(have)
            if wait([stop], 1) == 0:
                return

    def _show(self, i, app, name, text):
        if text:
            x = {"id": f"toast:{i}", "src": name, "title": text[0], "text": " ".join(text[1:])}
            self._from[x["id"]] = app
            self.hub.put({**x, "kind": "note", "icon": "bell", "go": True})
            self.hub.say("note", **x)
