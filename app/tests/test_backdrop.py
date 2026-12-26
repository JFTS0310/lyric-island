"""毛玻璃：沒變就不重做、改設定要重做、飽和度跟 PIL 原本的一樣。"""
import os
import sys
import unittest

from PIL import Image, ImageChops, ImageEnhance

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import backdrop  # noqa: E402


def picture(w, h, k=0):
    im = Image.new("RGB", (w, h))
    im.putdata([((x * 7 + k) % 256, (y * 5) % 256, (x * y) % 256) for y in range(h) for x in range(w)])
    return im


class FakeShot:
    def __init__(self):
        self.k = 0

    def take(self, x, y, w, h):
        r, g, b = picture(w, h, self.k).split()
        return Image.merge("RGBX", (b, g, r, r)).tobytes()


class BackdropTest(unittest.TestCase):
    def test_saturate(self):
        im = picture(64, 40)
        for s in (1.2, 1.4):
            d = ImageChops.difference(ImageEnhance.Color(im).enhance(s), backdrop.saturate(im, s))
            self.assertLessEqual(max(hi for _, hi in d.getextrema()), 1)
        self.assertIs(backdrop.saturate(im, 1), im)

    def test_only_when_changed(self):
        bd = backdrop.Backdrop()
        bd._shot = FakeShot()
        hwnd = backdrop.u.GetDesktopWindow()
        go = lambda blur=18, sat=1.2: bd._capture(hwnd, [0, 0, 120, 60], blur, sat, 1.5)  # noqa: E731
        self.assertTrue(go())
        v = bd.frame["v"]
        self.assertFalse(go())
        self.assertEqual(bd.frame["v"], v)
        self.assertTrue(go(sat=1))
        self.assertTrue(go(blur=0, sat=1))
        bd._shot.k = 1
        self.assertTrue(go(blur=0, sat=1))
        self.assertEqual(bd.frame["v"], v + 3)
        self.assertEqual(bd.get(bd.frame["v"], 0.01), None)
        bd.set_target(None)
        self.assertIsNone(bd.frame)
        self.assertTrue(go(blur=0, sat=1))


if __name__ == "__main__":
    unittest.main()
