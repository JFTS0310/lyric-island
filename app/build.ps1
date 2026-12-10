# 打包成 dist\LyricIsland\LyricIsland.exe（整個資料夾一起帶走），再壓成 dist\LyricIsland.zip。
# 需要的套件見 requirements.txt（建議開一個 conda 環境：conda create -n lyric python=3.12）
# 用資料夾不用單一 exe：Qt 的瀏覽器很大，單一 exe 每次開都要先解壓好幾百 MB，會開很久
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
# conda 的 Python 把 ffi、ssl 等 DLL 放在 Library\bin；沒啟動環境時 PyInstaller 找不到，要自己加進 PATH
$pyDir = Split-Path (Get-Command python).Source
$lib = Join-Path $pyDir "Library\bin"
if (Test-Path $lib) { $env:Path = "$lib;$env:Path" }
python make_icon.py
$skip = @("clr", "pythonnet", "clr_loader", "webview.platforms.winforms", "webview.platforms.edgechromium",
  "webview.platforms.cef", "webview.platforms.mshtml", "webview.platforms.gtk", "webview.platforms.cocoa",
  "webview.platforms.android", "tkinter", "PySide6.Qt3DCore", "PySide6.QtCharts", "PySide6.QtDataVisualization",
  "PySide6.QtMultimedia", "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtQuick3D", "PySide6.QtSql", "PySide6.QtTest",
  "PySide6.QtBluetooth", "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtDesigner", "PySide6.QtGraphs")
$ex = $skip | ForEach-Object { "--exclude-module"; $_ }
python -m PyInstaller --noconfirm --clean --onedir --windowed --name LyricIsland --icon icon.ico `
  --add-data "..\index.html;." `
  --add-data "..\zh-conv.js;." `
  --hidden-import pystray._win32 `
  --hidden-import webview.platforms.qt `
  --collect-submodules winsdk.windows.media `
  --collect-submodules winsdk.windows.storage `
  --collect-submodules winsdk.windows.foundation `
  @ex lyric_island.py
# 刪掉用不到的：除錯版資源、開發者工具、QML、介面翻譯；網頁引擎的語系只留英文和中文
$qt = "dist\LyricIsland\_internal\PySide6"
Remove-Item "$qt\resources\*.debug.*", "$qt\resources\qtwebengine_devtools_resources.pak", "$qt\qml", "$qt\translations\*.qm" -Recurse -Force -ErrorAction SilentlyContinue
Get-ChildItem "$qt\translations\qtwebengine_locales" | Where-Object { $_.Name -notin @("en-US.pak", "zh-TW.pak", "zh-CN.pak") } | Remove-Item -Force
Compress-Archive -Path dist\LyricIsland -DestinationPath dist\LyricIsland.zip -Force
