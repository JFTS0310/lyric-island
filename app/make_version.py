"""產生 build\\version.txt：exe 的名稱和版本，工作管理員、「設定 → 應用程式 → 啟動」、檔案內容看到的就是這個（打包時用）。"""
import json
import os

with open(os.path.join("..", "app-version.json"), encoding="utf-8") as f:
    v = json.load(f)["version"]


def table(code, name):
    items = {"FileDescription": name, "ProductName": name, "FileVersion": str(v), "ProductVersion": str(v),
             "InternalName": "LyricIsland", "OriginalFilename": "LyricIsland.exe", "CompanyName": "lyric-island"}
    return f"StringTable({code!r}, [" + ", ".join(f"StringStruct({k!r}, {x!r})" for k, x in items.items()) + "])"


os.makedirs("build", exist_ok=True)
with open(os.path.join("build", "version.txt"), "w", encoding="utf-8") as f:
    f.write(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers=({v}, 0, 0, 0), prodvers=({v}, 0, 0, 0), mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([{table("040404B0", "歌詞靈動島")}, {table("040904B0", "Lyric Island")}]),
    VarFileInfo([VarStruct("Translation", [1028, 1200, 1033, 1200])])
  ])
""")
