"""exe 的版本號和網站上的 app-version.json 要一樣，不然新版提示會一直跳或永遠不跳。"""
import json
import os
import re
import unittest

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class VersionTest(unittest.TestCase):
    def test_same(self):
        src = open(os.path.join(APP, "lyric_island.py"), encoding="utf-8").read()
        site = json.load(open(os.path.join(APP, "..", "app-version.json"), encoding="utf-8"))["version"]
        self.assertEqual(int(re.search(r"^APP_VERSION = (\d+)", src, re.M).group(1)), site)


if __name__ == "__main__":
    unittest.main()
