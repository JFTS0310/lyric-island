# 打包成單一個 dist\LyricIsland.exe。
# 需要的套件見 requirements.txt（版本已鎖住；建議開一個 conda 環境：conda create -n lyric python=3.12）。GitHub 上每次改到 app/ 也會自動打包，見 .github/workflows/build-exe.yml
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
# conda 的 Python 把 ffi、ssl 等 DLL 放在 Library\bin；沒啟動環境時 PyInstaller 找不到，要自己加進 PATH
$pyDir = Split-Path (Get-Command python).Source
$lib = Join-Path $pyDir "Library\bin"
if (Test-Path $lib) { $env:Path = "$lib;$env:Path" }
python make_icon.py
# WebView2 的兩個 DLL 借用 pywebview 套件裡附的，套件本身不打包
$wv = python -c "import importlib.util; print(importlib.util.find_spec('webview').submodule_search_locations[0])"
# beat、numpy、pyaudiowpatch：節奏效果目前關掉，要恢復時把這三個拿掉
$skip = @("webview", "PySide6", "qtpy", "PyQt5", "PyQt6", "tkinter", "beat", "numpy", "pyaudiowpatch", "cv2", "dxcam", "psutil", "comtypes")
$ex = $skip | ForEach-Object { "--exclude-module"; $_ }
python -m PyInstaller --noconfirm --clean --onefile --windowed --name LyricIsland --icon icon.ico `
  --add-data "..\index.html;." `
  --add-data "..\zh-conv.js;." `
  --add-data "..\materials.js;." `
  --add-data "..\app-version.json;." `
  --add-data "icon.ico;." `
  --add-data "$wv\lib\Microsoft.Web.WebView2.Core.dll;webview2" `
  --add-data "$wv\lib\runtimes\win-x64\native\WebView2Loader.dll;webview2" `
  --hidden-import pystray._win32 `
  --hidden-import clr `
  --collect-data tzdata `
  --collect-submodules winsdk.windows.media `
  --collect-submodules winsdk.windows.storage `
  --collect-submodules winsdk.windows.foundation `
  @ex lyric_island.py
