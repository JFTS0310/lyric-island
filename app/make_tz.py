"""把時區資料包成 build\\tzdata.zip（打包時用）。拆開是 600 個小檔，每次開程式都要一個一個解開、給防毒掃過。"""
import os
import zipfile

import tzdata

root = os.path.dirname(os.path.dirname(os.path.abspath(tzdata.__file__)))
os.makedirs("build", exist_ok=True)
with zipfile.ZipFile(os.path.join("build", "tzdata.zip"), "w", zipfile.ZIP_DEFLATED) as z:
    for d, _, fs in os.walk(os.path.join(root, "tzdata")):
        for f in fs:
            if not f.endswith(".pyc"):
                z.write(os.path.join(d, f), os.path.relpath(os.path.join(d, f), root))
