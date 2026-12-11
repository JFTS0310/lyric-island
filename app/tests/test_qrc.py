"""qrc.py：解密、QRC 轉 LRC、挑歌。不連網，搜尋和下載用假資料代替。"""
import os
import sys
import unittest
import zlib
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import qrc  # noqa: E402


def encrypt(text):
    # decrypt 是 D(k16)→E(k8)→D(k0)，反過來做就是加密
    sched = [qrc._key_schedule(qrc.KEY, 0, False), qrc._key_schedule(qrc.KEY, 8, True), qrc._key_schedule(qrc.KEY, 16, False)]
    data = zlib.compress(text.encode("utf-8"))
    data += b"\0" * (-len(data) % 8)
    out = bytearray()
    for i in range(0, len(data), 8):
        b = data[i:i + 8]
        for k in sched:
            b = qrc._crypt(b, k)
        out += b
    return out.hex().upper()


SAMPLE = "[1000,2000]我(1000,500)們(1500,500)走(2000,1000)\n[3000,1500]好(3000,700)嗎(3700,800)"


class DecryptTest(unittest.TestCase):
    def test_round_trip(self):
        text = '<Lyric_1 LyricType="1" LyricContent="' + SAMPLE + '"/>'
        self.assertEqual(qrc.decrypt(encrypt(text)), text)

    def test_long_text(self):
        text = "\n".join(f"[{i * 1000},900]字{i}({i * 1000},900)" for i in range(300))
        self.assertEqual(qrc.decrypt(encrypt(text)), text)


class ToLrcTest(unittest.TestCase):
    def test_words(self):
        self.assertEqual(qrc.to_lrc(SAMPLE).splitlines(), [
            "[00:01.00]<00:01.00>我<00:01.50>們<00:02.00>走",
            "[00:03.00]<00:03.00>好<00:03.70>嗎",
        ])

    def test_skips_header_and_empty(self):
        text = "[ti:歌名]\n[ar:歌手]\n[5000,100]\n" + SAMPLE
        self.assertEqual(len(qrc.to_lrc(text).splitlines()), 2)

    def test_minutes(self):
        self.assertEqual(qrc.to_lrc("[61500,1000]啊(61500,1000)"), "[01:01.50]<01:01.50>啊")


LRC_QRC = "\n".join(f"[{i * 1000},900]字(" + f"{i * 1000},900)" for i in range(6))


class FindTest(unittest.TestCase):
    def cands(self, *items):
        return [{"id": i, "name": n, "artists": a, "dur": d, "album": ""} for i, (n, a, d) in enumerate(items, 1)]

    def test_picks_matching_title_artist_duration(self):
        c = self.cands(("嘉賓", ["別人"], 300), ("嘉賓", ["張遠"], 300), ("嘉賓", ["張遠"], 200))
        with mock.patch.object(qrc, "search", return_value=c), mock.patch.object(qrc, "qrc_of", return_value=LRC_QRC) as q:
            r = qrc.find("嘉賓", "張遠", 302)
        q.assert_called_once_with(2)
        self.assertEqual(r["source"], "QQ")
        self.assertIn("<00:01.00>字", r["lrc"])

    def test_duration_too_far(self):
        c = self.cands(("嘉賓", ["張遠"], 200))
        with mock.patch.object(qrc, "search", return_value=c), mock.patch.object(qrc, "qrc_of", return_value=LRC_QRC):
            self.assertIsNone(qrc.find("嘉賓", "張遠", 300))

    def test_tries_simplified_first(self):
        seen = []
        def search(q):
            seen.append(q)
            return self.cands(("一路向北", ["周杰伦"], 295)) if q.startswith("一路向北") else []
        with mock.patch.object(qrc, "search", side_effect=search), mock.patch.object(qrc, "qrc_of", return_value=LRC_QRC):
            r = qrc.find("一路向北", "周杰倫", 295, simp=("一路向北", "周杰伦"))
        self.assertEqual(seen[0], "一路向北 周杰伦")
        self.assertIsNotNone(r)

    def test_rate_limit_passes_through(self):
        with mock.patch.object(qrc, "search", side_effect=qrc.RateLimited()):
            with self.assertRaises(qrc.RateLimited):
                qrc.find("嘉賓", "張遠", 300)

    def test_too_few_lines_is_none(self):
        c = self.cands(("嘉賓", ["張遠"], 300))
        with mock.patch.object(qrc, "search", return_value=c), mock.patch.object(qrc, "qrc_of", return_value="[0,100]啊(0,100)"):
            self.assertIsNone(qrc.find("嘉賓", "張遠", 300))


class BaseTitleTest(unittest.TestCase):
    def test_suffixes(self):
        for t, b in [("Hotel California - 2013 Remaster", "Hotel California"), ("渡口 - Remastered", "渡口"),
                     ("Sparkle - Original Version", "Sparkle"), ("汝、星のごとく -たったひとつの光-", "汝、星のごとく"),
                     ("Love Story (Taylor's Version)", "Love Story"), ("富士山下", "富士山下"), ("A-ha", "A-ha")]:
            self.assertEqual(qrc.base_title(t), b, t)

    def test_retries_without_suffix(self):
        seen = []
        def search(q):
            seen.append(q)
            return [{"id": 9, "name": "Hotel California", "artists": ["Eagles"], "dur": 391, "album": ""}]
        with mock.patch.object(qrc, "search", side_effect=search), mock.patch.object(qrc, "qrc_of", return_value=LRC_QRC):
            r = qrc.find("Hotel California - 2013 Remaster", "Eagles", 391)
        self.assertEqual(seen, ["Hotel California - 2013 Remaster Eagles", "Hotel California Eagles"])
        self.assertIsNotNone(r)


if __name__ == "__main__":
    unittest.main()
