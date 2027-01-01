"""讀 Windows 媒體控制（音量鍵旁邊跳出來的那個播放資訊）：現在在播哪首歌、播到哪、封面，以及播放控制。

只跟 Spotify 電腦版，不用登入。
"""
import asyncio
import base64
import datetime as dt
import logging
import threading
import time
import zlib

from winrt.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionManager as SessionManager,
    GlobalSystemMediaTransportControlsSessionPlaybackStatus as Status,
)
from winrt.windows.storage.streams import Buffer, DataReader, InputStreamOptions

log = logging.getLogger(__name__)


def _sec(td):
    return td.total_seconds() if td is not None else 0.0


class MediaWatcher:
    """播放器有變化時 Windows 會通知（見 _hook），馬上重讀；每 interval 秒也看一次，漏掉通知時還跟得上。"""

    def __init__(self, interval=0.5):
        self.interval = interval
        self.lock = threading.Lock()
        self.ver = 0               # 歌、播放或暫停、位置有變就加 1，網頁用 wait() 等它變
        self._changed = threading.Condition(self.lock)
        self.track = None          # 給網頁的資料：id、title、artist、album、dur、pos、playing、thumb
        self._timeline = None      # (position 秒, 更新時間, 是否在播, 長度)
        self._thumbs = {}          # 歌曲 id → (封面的記號, 封面 data URL)
        self._tid, self._since = "", 0.0        # 現在這首、從什麼時候開始
        self._session = None
        self._hooks, self._hooked = [], None    # 登記過的通知和登記時有哪些播放器
        self.loop = asyncio.new_event_loop()
        self._wake = asyncio.Event()
        threading.Thread(target=self._run, name="media", daemon=True).start()

    # ---------- 給網頁 ----------
    def snapshot(self):
        with self.lock:
            if not self.track:
                return None
            t = dict(self.track)
            pos, at, playing, dur = self._timeline
        # Spotify 只在播放、暫停、跳轉時才更新位置，中間用經過的時間補上
        if playing:
            pos += (dt.datetime.now(dt.timezone.utc) - at).total_seconds()
        t["pos"] = max(0.0, min(pos, dur - 0.05)) if dur > 1 else max(0.0, pos)
        return t

    def wait(self, have, sec=1.0):
        """等到跟網頁手上那版（have）不一樣，最多等 sec 秒；回傳現在是第幾版。"""
        with self._changed:
            self._changed.wait_for(lambda: self.ver != have, sec)
            return self.ver

    def poke(self):
        """不是歌變了、但要網頁馬上來拿一次（例如從系統匣藏起來）。"""
        with self._changed:
            self.ver += 1
            self._changed.notify_all()

    def control(self, cmd):
        return self._call(self._control(cmd))

    def seek(self, sec):
        return self._call(self._seek(float(sec)))

    # ---------- 內部 ----------
    def _call(self, coro):
        try:
            return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout=3)
        except Exception as e:  # noqa: BLE001
            log.warning("media control failed: %s", e)
            return False

    def _run(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_until_complete(self._poll_forever())

    async def _poll_forever(self):
        mgr, bad = None, 0
        while True:
            try:
                if mgr is None:
                    mgr = await SessionManager.request_async()
                    self._hooked = None
                self._wake.clear()
                self._hook(mgr)
                await self._poll(mgr)
                bad = 0
            except Exception as e:  # noqa: BLE001
                # 播放器剛開、正在關時常讀不到：很快再試，一直讀不到才放慢到 2 秒
                bad += 1
                if bad == 1 or bad % 100 == 0:
                    log.warning("media poll failed: %s", e)
                mgr = None
                await asyncio.sleep(min(2, .05 * 2 ** min(bad, 6)))
                continue
            try:
                await asyncio.wait_for(self._wake.wait(), self.interval)
            except asyncio.TimeoutError:
                pass

    def _hook(self, mgr):
        """跟 Windows 登記：播放器開了關了、換歌、播放暫停、跳轉時叫醒 _poll_forever。播放器換了一批才重新登記。"""
        ss = self._ours(mgr)
        key = [s.source_app_user_model_id for s in ss]
        if key == self._hooked:
            return
        for off, token in self._hooks:
            try:
                off(token)
            except Exception:  # noqa: BLE001
                pass
        wake = lambda *_: self.loop.call_soon_threadsafe(self._wake.set)
        self._hooks, self._hooked = [], key
        try:
            self._hooks.append((mgr.remove_sessions_changed, mgr.add_sessions_changed(wake)))
            for s in ss:
                self._hooks += [(s.remove_media_properties_changed, s.add_media_properties_changed(wake)),
                                (s.remove_playback_info_changed, s.add_playback_info_changed(wake)),
                                (s.remove_timeline_properties_changed, s.add_timeline_properties_changed(wake))]
        except Exception as e:  # noqa: BLE001
            log.warning("no media events, asking every %.1f s: %s", self.interval, e)   # 這台電腦登記不了：照舊隔一段時間看一次

    @staticmethod
    def _ours(mgr):
        """只跟 Spotify（使用者 12-11 決定：YouTube 和其他播放器先不做）。"""
        return [s for s in mgr.get_sessions() if "spotify" in (s.source_app_user_model_id or "").lower()]

    @staticmethod
    def _pick(mgr):
        """開了不只一個時，在播的優先。"""
        ss = MediaWatcher._ours(mgr)
        def playing(s):
            info = s.get_playback_info()
            return info is not None and info.playback_status == Status.PLAYING
        return next((s for s in ss if playing(s)), ss[0] if ss else None)

    async def _poll(self, mgr):
        s = self._pick(mgr)
        self._session = s
        if s is None:
            self._set(None, None)
            return
        p = await s.try_get_media_properties_async()
        if p is None or not (p.title or "").strip():
            self._set(None, None)
            return
        tl = s.get_timeline_properties()
        if tl is None:   # 播放程式正在關、正在換歌的一瞬間：留著上次的，下一次再讀
            return
        info = s.get_playback_info()
        playing = info is not None and info.playback_status == Status.PLAYING
        dur = max(0.0, _sec(tl.end_time) - _sec(tl.start_time))
        tid = f"{p.title}|{p.artist}|{p.album_title}"
        if tid != self._tid:
            self._tid, self._since = tid, time.monotonic()
        # 歌名常比封面早到，剛換歌的 3 秒內每次都重讀，免得留到上一首的封面
        if p.thumbnail is not None and (tid not in self._thumbs or time.monotonic() - self._since < 3):
            url = await self._read_thumb(p.thumbnail)
            self._thumbs[tid] = (f"{tid}#{zlib.crc32(url.encode())}", url) if url else self._thumbs.get(tid, ("", ""))
            if len(self._thumbs) > 30:
                self._thumbs.pop(next(iter(self._thumbs)))
        at = tl.last_updated_time
        if at is None or at.year < 2000:
            at = dt.datetime.now(dt.timezone.utc)
        cover, thumb = self._thumbs.get(tid, ("", ""))
        self._set({
            "id": tid, "title": p.title or "", "artist": p.artist or "", "album": p.album_title or "",
            "dur": dur, "playing": playing, "thumb": thumb, "cover": cover,
            "app": s.source_app_user_model_id or "",
        }, (_sec(tl.position), at, playing, dur))

    def _set(self, track, timeline):
        with self._changed:
            if track == self.track and (track is None or timeline == self._timeline):
                return
            self.track, self._timeline = track, timeline or self._timeline
            self.ver += 1
            self._changed.notify_all()

    @staticmethod
    async def _read_thumb(ref):
        try:
            stream = await ref.open_read_async()
            size = int(stream.size)
            if not size or size > 3_000_000:
                return ""
            buf = Buffer(size)
            await stream.read_async(buf, size, InputStreamOptions.READ_AHEAD)
            reader = DataReader.from_buffer(buf)
            data = bytearray(buf.length)
            reader.read_bytes(data)
            mime = "image/png" if data[:4] == b"\x89PNG" else "image/jpeg" if data[:2] == b"\xff\xd8" else "image/bmp" if data[:2] == b"BM" else ""
            return f"data:{mime};base64,{base64.b64encode(bytes(data)).decode()}" if mime else ""
        except Exception as e:  # noqa: BLE001
            log.info("thumbnail failed: %s", e)
            return ""

    async def _control(self, cmd):
        s = self._session
        if s is None:
            return False
        fn = {"play": s.try_play_async, "pause": s.try_pause_async, "toggle": s.try_toggle_play_pause_async,
              "next": s.try_skip_next_async, "prev": s.try_skip_previous_async}.get(cmd)
        return bool(await fn()) if fn else False

    async def _seek(self, sec):
        s = self._session
        if s is None:
            return False
        ok = bool(await s.try_change_playback_position_async(int(max(0.0, sec) * 10_000_000)))
        if ok:
            with self.lock:
                if self._timeline:
                    _, _, playing, dur = self._timeline
                    self._timeline = (sec, dt.datetime.now(dt.timezone.utc), playing, dur)
        return ok


if __name__ == "__main__":
    w = MediaWatcher()
    for _ in range(6):
        time.sleep(1)
        t = w.snapshot()
        print({k: (v[:40] + "…" if isinstance(v, str) and len(v) > 40 else v) for k, v in t.items()} if t else None)
