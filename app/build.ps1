# 打包成 dist\LyricIsland.exe。需要的套件見 requirements.txt（建議開一個 conda 環境：conda create -n lyric python=3.12）
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
# conda 的 Python 把 ffi、ssl 等 DLL 放在 Library\bin；沒啟動環境時 PyInstaller 找不到，要自己加進 PATH
$pyDir = Split-Path (Get-Command python).Source
$lib = Join-Path $pyDir "Library\bin"
if (Test-Path $lib) { $env:Path = "$lib;$env:Path" }
python make_icon.py
python -m PyInstaller --noconfirm --clean --onefile --windowed --name LyricIsland --icon icon.ico `
  --add-data "..\index.html;." `
  --hidden-import pystray._win32 `
  --collect-submodules winsdk.windows.media `
  --collect-submodules winsdk.windows.storage `
  --collect-submodules winsdk.windows.foundation `
  lyric_island.py
