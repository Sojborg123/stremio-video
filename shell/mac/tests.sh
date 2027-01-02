#!/usr/bin/env bash
set -euo pipefail
res="$PWD/shell/mac/work/disk/Stremio Custom.app/Contents/Resources"
py="$res/python/bin/python3"
export PYTHONDONTWRITEBYTECODE=1
export SSL_CERT_FILE=/etc/ssl/cert.pem
export PATH=/usr/bin:/bin:/usr/sbin:/sbin
"$res/mpv" --no-config --idle --vo=null --ao=null --script="$PWD/test.lua" </dev/null 2>&1 | tee shell/mac/work/lua.log
grep -q 'ALL PASSED' shell/mac/work/lua.log
for test in test_filler test_faces test_grain test_ratings test_discover test_find; do
    "$py" -B "$test.py"
done
"$py" -B test_pictures.py "$res/mpv"
"$py" -B test_loudness.py "$res/ffmpeg"
"$py" -B shell/mac/models.py "$res"
