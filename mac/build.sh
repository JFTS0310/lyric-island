#!/bin/bash
# 產生「歌詞靈動島.app」。用法：mac/build.sh [放到哪個資料夾，預設 ~/Applications]
# 只要 Xcode Command Line Tools。先在本機暫存資料夾做好再搬：外接碟（ExFAT）會多出 ._ 檔，簽章會失敗
set -euo pipefail
cd "$(dirname "$0")/.."
out="${1:-$HOME/Applications}"; tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
app="$tmp/LyricIsland.app"; mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources/web"
swiftc -O -swift-version 5 -target arm64-apple-macos14.0 mac/Sources/*.swift -o "$app/Contents/MacOS/LyricIsland"
for f in index.html materials.js zh-conv.js; do cat "$f" > "$app/Contents/Resources/web/$f"; done
cat mac/mac.js > "$app/Contents/Resources/mac.js"
cat mac/gcal.js > "$app/Contents/Resources/gcal.js"
cat mac/vendor/ical.js > "$app/Contents/Resources/ical.js"
cat mac/Info.plist > "$app/Contents/Info.plist"
# 簽章是臨時的，沒寫條件的話每一版都算不同的程式，更新完會再問一次能不能控制 Spotify；所以指定只認識別碼
id=io.github.jfts0310.lyric-island
codesign --force --sign - --identifier "$id" -r="designated => identifier \"$id\"" "$app"
codesign --verify --strict "$app"
mkdir -p "$out"; rm -rf "$out/LyricIsland.app"; ditto "$app" "$out/LyricIsland.app"
echo "$out/LyricIsland.app"
