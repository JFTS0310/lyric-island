"""media.py 選播放器的規則（_pick）。用假的媒體工作階段，不需要真的在播東西。"""
import os
import sys
import time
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


pick = media.MediaWatcher._pick


class PickTest(unittest.TestCase):
    def setUp(self):
        self.spotify = Session("Spotify.exe", PAUSE)
        self.chrome = Session("Chrome", PLAY)

    def test_ignores_youtube_even_when_playing(self):
        self.assertIs(pick(Mgr(self.chrome, self.spotify, current=self.chrome)), self.spotify)

    def test_only_other_players(self):
        self.assertIsNone(pick(Mgr(self.chrome, current=self.chrome)))

    def test_store_version(self):
        s = Session("SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify", PLAY)
        self.assertIs(pick(Mgr(self.chrome, s)), s)

    def test_playing_one_first(self):
        s = Session("SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify", PLAY)
        self.assertIs(pick(Mgr(self.spotify, s)), s)

    def test_no_sessions(self):
        self.assertIsNone(pick(Mgr()))


class RetryTest(unittest.TestCase):
    def test_player_just_opened(self):
        """播放器剛打開時前幾次常讀不到，要很快再試，不能呆等 2 秒。"""
        tries = []

        class NotReady(Mgr):
            def get_sessions(self):
                tries.append(1)
                if len(tries) < 3:
                    raise OSError("not ready")
                return []

        async def request():
            return NotReady()
        with mock.patch.object(media, "SessionManager", SimpleNamespace(request_async=request)), self.assertLogs(media.log, "WARNING"):
            media.MediaWatcher()
            end = time.monotonic() + 1
            while len(tries) < 3 and time.monotonic() < end:
                time.sleep(.01)
        self.assertGreaterEqual(len(tries), 3)


if __name__ == "__main__":
    unittest.main()
