"""volume.py：好幾條時看哪一條、沒有 Spotify、超出範圍。用假的音量介面，不動電腦真的音量。"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import volume  # noqa: E402


class Fake:
    def __init__(self, vol=1.0, mute=0, on=False):
        self.vol, self.mute, self.on = vol, mute, on

    def out(self, i, kind=None):
        return {4: self.vol, 6: self.mute}[i]

    def call(self, i, _types, value, _ctx):
        setattr(self, {3: "vol", 5: "mute"}[i], value)


def use(*bars):
    return mock.patch.object(volume, "_spotify", lambda fn: [fn(b, b.on) for b in bars])


class Volume(unittest.TestCase):
    def test_no_spotify(self):
        with use():
            self.assertIsNone(volume.get())
            self.assertIsNone(volume.put(0.5))

    def test_playing_one_wins(self):
        with use(Fake(0.2), Fake(0.7, on=True), Fake(0.9)):
            self.assertEqual(volume.get(), {"vol": 0.7, "mute": False})

    def test_put_changes_every_bar(self):
        a, b = Fake(0.2, 1), Fake(0.7, 1, True)
        with use(a, b):
            self.assertEqual(volume.put(0.4, False), {"vol": 0.4, "mute": False})
        self.assertEqual((a.vol, a.mute, b.vol, b.mute), (0.4, 0, 0.4, 0))

    def test_only_given_fields_change(self):
        a = Fake(0.6)
        with use(a):
            volume.put(mute=True)
            self.assertEqual((a.vol, a.mute), (0.6, 1))
            volume.put(0.3)
            self.assertEqual((a.vol, a.mute), (0.3, 1))

    def test_out_of_range(self):
        a = Fake(0.6)
        with use(a):
            volume.put(5)
            self.assertEqual(a.vol, 1.0)
            volume.put(-1)
            self.assertEqual(a.vol, 0.0)

    def test_audio_service_down(self):
        with mock.patch.object(volume, "_each", side_effect=OSError("COM")):
            self.assertIsNone(volume.get())
            self.assertIsNone(volume.recording())

    def test_recording(self):
        """正在用的才算；0 是系統自己的。"""
        def each(fn, flow):
            self.assertEqual(flow, 1)
            for pid, on in ((5, True), (6, False), (0, True), (5, True)):
                fn(None, pid, on)
        with mock.patch.object(volume, "_each", each):
            self.assertEqual(volume.recording(), {5})

    def test_real(self):
        """真的問一次這台電腦：沒有聲音服務（打包的機器）是 None。"""
        self.assertIsInstance(volume.recording() or set(), set)


if __name__ == "__main__":
    unittest.main()
