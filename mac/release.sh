#!/bin/bash
# 發布 Mac 版：打包、放到 GitHub 的 mac-latest Release，裝過的人就會收到更新。
# 發布前先把 Info.plist 的兩個版本加一（CFBundleVersion 3 ＝ 0.3）。要先 gh auth login。加 --dry 只打包不上傳
set -euo pipefail
cd "$(dirname "$0")/.."
repo=jfts0310/lyric-island; plist=mac/Info.plist
v=$(/usr/libexec/PlistBuddy -c 'Print CFBundleVersion' $plist); s=$(/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' $plist)
[ "$s" = "0.$v" ] || { echo "版本對不起來：$s 和 $v"; exit 1; }
[ -z "$(git status --porcelain mac index.html materials.js zh-conv.js)" ] || { echo "還有沒存進 git 的修改"; exit 1; }
out="$(mktemp -d)"; bash mac/build.sh "$out" >/dev/null; cd "$out"
[ "$(LyricIsland.app/Contents/MacOS/LyricIsland --selftest)" = "$v" ]
ditto -c -k --keepParent LyricIsland.app LyricIsland-mac.zip
printf '{"version":%s,"size":%s,"sha256":"%s"}' "$v" "$(stat -f %z LyricIsland-mac.zip)" "$(shasum -a 256 LyricIsland-mac.zip | cut -d' ' -f1)" > LyricIsland-mac.json
cat LyricIsland-mac.json; echo; echo "$out"
[ "${1:-}" != --dry ] || exit 0
gh="$(command -v gh || echo /opt/homebrew/bin/gh)"
# 標成測試版，才不會蓋掉 Windows 那個「Latest」
"$gh" release view mac-latest -R $repo >/dev/null 2>&1 || "$gh" release create mac-latest -R $repo --target mac-app --prerelease --latest=false --title "Mac 版（測試）" \
  --notes "macOS 14 以上、Apple 晶片。解壓縮後放進「應用程式」。第一次打開會被系統擋住：到「系統設定 → 隱私權與安全性」最下面按「強制打開」，再允許它控制 Spotify。"
# zip 換好才換 json，順序不能反
"$gh" release upload mac-latest -R $repo LyricIsland-mac.zip --clobber
"$gh" release upload mac-latest -R $repo LyricIsland-mac.json --clobber
