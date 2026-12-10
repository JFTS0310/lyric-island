"""讀 Windows 媒體控制（音量鍵旁邊跳出來的那個播放資訊）：現在在播哪首歌、播到哪、封面，以及播放控制。

Spotify 電腦版、瀏覽器、其他播放器只要有接 Windows 媒體控制都讀得到，不用登入 Spotify。
"""
import asyncio
import base64
import datetime as dt
import logging
import threading
import time

from winsdk.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionManager as SessionManager,
    GlobalSystemMediaTransportControlsSessionPlaybackStatus as Status,
)
from winsdk.windows.storage.streams import Buffer, DataReader, InputStreamOptions

log = logging.getLogger(__name__)


def _sec(td):
    return td.total_seconds() if td is not None else 0.0


class MediaWatcher:
    def __init__(self, interval=0.5):
        self.interval = interval
        self.lock = threading.Lock()
        self.track = None          # 給網頁的資料：id、title、artist、album、dur、pos、playing、thumb
        self._timeline = None      # (position 秒, 更新時間, 是否在播, 長度)
        self._thumbs = {}          # 歌曲 id → 封面 data URL
        self._session = None
        self._cur_app = None       # 現在顯示的是哪個播放器（source_app_user_model_id）
        self._cur_idle_since = 0.0 # 它從什麼時候開始沒在播
        self.loop = asyncio.new_event_loop()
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
        mgr = None
        while True:
            try:
                if mgr is None:
                    mgr = await SessionManager.request_async()
                await self._poll(mgr)
            except Exception as e:  # noqa: BLE001
                log.warning("media poll failed: %s", e)
                mgr = None
                await asyncio.sleep(2)
            await asyncio.sleep(self.interval)

    def _pick(self, mgr):
        """選要顯示哪個播放器。
        平常照順序：Spotify 在播 → 任何在播的 → Spotify → Windows 認為的「目前」。
        但已經在顯示的那個會黏住：YouTube 換影片、緩衝、廣告時會有一兩秒回報沒在播，
        這時不要跳去別的暫停中的播放器（不然歌詞會在兩首歌之間來回換）。
        只有別的播放器真的在播、而且現在這個已經停了 3 秒以上，才換過去。"""
        sessions = list(mgr.get_sessions())
        def playing(s):
            info = s.get_playback_info()
            return info is not None and info.playback_status == Status.PLAYING
        def spotify(s):
            return "spotify" in (s.source_app_user_model_id or "").lower()
        cur = next((x for x in sessions if x.source_app_user_model_id == self._cur_app), None)
        if cur is not None:
            if playing(cur):
                self._cur_idle_since = 0.0
                return cur
            now = time.monotonic()
            self._cur_idle_since = self._cur_idle_since or now
            others = [x for x in sessions if x is not cur and playing(x)]
            if not others or now - self._cur_idle_since < 3:
                return cur
        pick = None
        for test in (lambda s: spotify(s) and playing(s), playing, spotify):
            pick = next((x for x in sessions if test(x)), None)
            if pick:
                break
        pick = pick or mgr.get_current_session()
        self._cur_app = pick.source_app_user_model_id if pick else None
        self._cur_idle_since = 0.0
        return pick

    async def _poll(self, mgr):
        s = self._pick(mgr)
        self._session = s
        if s is None:
            with self.lock:
                self.track = None
            return
        p = await s.try_get_media_properties_async()
        if p is None or not (p.title or "").strip():
            with self.lock:
                self.track = None
            return
        tl = s.get_timeline_properties()
        info = s.get_playback_info()
        playing = info is not None and info.playback_status == Status.PLAYING
        dur = max(0.0, _sec(tl.end_time) - _sec(tl.start_time))
        tid = f"{p.title}|{p.artist}|{p.album_title}"
        if tid not in self._thumbs and p.thumbnail is not None:
            self._thumbs[tid] = await self._read_thumb(p.thumbnail)
            if len(self._thumbs) > 30:
                self._thumbs.pop(next(iter(self._thumbs)))
        at = tl.last_updated_time
        if at is None or at.year < 2000:
            at = dt.datetime.now(dt.timezone.utc)
        with self.lock:
            self.track = {
                "id": tid, "title": p.title or "", "artist": p.artist or "", "album": p.album_title or "",
                "dur": dur, "playing": playing, "thumb": self._thumbs.get(tid, ""),
                "app": s.source_app_user_model_id or "",
            }
            self._timeline = (_sec(tl.position), at, playing, dur)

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
