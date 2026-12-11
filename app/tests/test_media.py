"""media.py 選播放器的規則（_pick）。用假的媒體工作階段，不需要真的在播東西。"""
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import media  # noqa: E402

PLAY, PAUSE = media.Status.PLAYING, media.Status.PAUSED


class Session:
    def __init__(self, app, status):
        self.source_app_user_model_id = app
        self.status = status

    def get_playback_info(self):
        return SimpleNamespace(playback_status=self.status)


class Mgr:
    def __init__(self, *sessions, current=None):
        self.sessions = list(sessions)
        self.current = current

    def get_sessions(self):
        return self.sessions

    def get_current_session(self):
        return self.current


def watcher():
    w = media.MediaWatcher.__new__(media.MediaWatcher)   # 不跑 __init__，不開背景執行緒
    w._cur_app, w._cur_idle_since = None, 0.0
    return w


class PickTest(unittest.TestCase):
    def setUp(self):
        self.spotify = Session("Spotify.exe", PAUSE)
        self.chrome = Session("Chrome", PLAY)

    def test_playing_beats_paused_spotify(self):
        w = watcher()
        self.assertIs(w._pick(Mgr(self.spotify, self.chrome)), self.chrome)

    def test_playing_spotify_first(self):
        self.spotify.status = PLAY
        self.assertIs(watcher()._pick(Mgr(self.chrome, self.spotify)), self.spotify)

    def test_nothing_playing_falls_back_to_spotify(self):
        self.chrome.status = PAUSE
        self.assertIs(watcher()._pick(Mgr(self.chrome, self.spotify)), self.spotify)

    def test_youtube_short_pause_does_not_jump(self):
        # YouTube 換影片、緩衝時會回報一兩秒沒在播，不能跳去 Spotify 暫停中的歌
        w = watcher(); mgr = Mgr(self.spotify, self.chrome)
        self.assertIs(w._pick(mgr), self.chrome)
        self.chrome.status = PAUSE
        for _ in range(5):
            self.assertIs(w._pick(mgr), self.chrome)

    def test_switch_when_other_plays_for_3s(self):
        w = watcher(); mgr = Mgr(self.spotify, self.chrome)
        clock = [100.0]
        with mock.patch.object(media.time, "monotonic", lambda: clock[0]):
            w._pick(mgr)
            self.chrome.status, self.spotify.status = PAUSE, PLAY
            self.assertIs(w._pick(mgr), self.chrome)     # 剛停，先不換
            clock[0] += 1.5
            self.assertIs(w._pick(mgr), self.chrome)
            clock[0] += 2
            self.assertIs(w._pick(mgr), self.spotify)    # 停超過 3 秒、Spotify 在播 → 換

    def test_resume_resets_timer(self):
        w = watcher(); mgr = Mgr(self.spotify, self.chrome)
        clock = [0.0]
        with mock.patch.object(media.time, "monotonic", lambda: clock[0]):
            w._pick(mgr)
            self.chrome.status, self.spotify.status = PAUSE, PLAY
            w._pick(mgr); clock[0] += 2
            self.chrome.status = PLAY
            self.assertIs(w._pick(mgr), self.chrome)
            self.chrome.status = PAUSE; clock[0] += 2
            self.assertIs(w._pick(mgr), self.chrome)     # 重新計時，才停 0 秒

    def test_closed_player_is_replaced(self):
        w = watcher(); w._pick(Mgr(self.spotify, self.chrome))
        self.assertIs(w._pick(Mgr(self.spotify)), self.spotify)

    def test_no_sessions(self):
        self.assertIsNone(watcher()._pick(Mgr()))


if __name__ == "__main__":
    unittest.main()
