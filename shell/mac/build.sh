#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
test "$(uname -m)" = arm64
base=e8d66ae3bd662ce23d96bbf9419379d2142516ea
git init -q work
git -C work fetch -q --depth=1 https://github.com/REVENGE977/stremio-shell-ng-macos "$base"
git -C work checkout -q --detach "$base"
git -C work apply ../changes.patch
cp bridge.ts work/src/stremio_app/enhanced/src/index.ts
export RUSTUP_TOOLCHAIN=stable
(cd work && bash build-macos.sh)

app="work/target/release/Stremio Custom.app"
res="$app/Contents/Resources"
bash bundle.sh "$res"
for tool in node mpv ffmpeg ffprobe; do test -x "$res/$tool"; done
codesign --force --sign - "$app"
codesign --verify --deep --strict "$app"
mkdir work/disk
mv "$app" work/disk/
ln -s /Applications work/disk/Applications
hdiutil create -quiet -volname 'Stremio Custom' -srcfolder work/disk -format UDZO work/Stremio-Custom.dmg
