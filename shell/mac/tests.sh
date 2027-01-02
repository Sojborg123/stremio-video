#!/usr/bin/env bash
set -uo pipefail
res="$PWD/shell/mac/work/disk/Stremio Custom.app/Contents/Resources"
py="$res/python/bin/python3"
export PYTHONDONTWRITEBYTECODE=1
export SSL_CERT_FILE="$res/cert.pem"
export PATH=/usr/bin:/bin:/usr/sbin:/sbin
failed=
check() {   # at most two minutes each, and the rest still runs after a failure
    echo "== $1"
    perl -e 'alarm shift; exec @ARGV' 120 "${@:2}" </dev/null 2>&1 || failed="$failed $1"
}
check test.lua "$res/mpv" --no-config --idle --vo=null --ao=null --script="$PWD/test.lua"
for test in test_filler test_faces test_grain test_ratings test_discover test_find; do
    check $test "$py" -B "$test.py"
done
check test_pictures "$py" -B test_pictures.py "$res/mpv"
check test_loudness "$py" -B test_loudness.py "$res/ffmpeg"
check addresses "$py" -B -c 'import discover; [print(name, discover.request(url, Range="bytes=0-9").status) for name, url in discover.SOURCES.items()]'
check models "$py" -B shell/mac/models.py "$res"
test -z "$failed" || { echo "FAILED:$failed"; exit 1; }
echo 'All tests passed'
