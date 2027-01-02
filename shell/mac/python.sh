#!/usr/bin/env bash
set -euo pipefail
res="$1"
archive=cpython-3.13.18+20261215-aarch64-apple-darwin-install_only_stripped.tar.gz
curl -fsSL --retry 3 "https://github.com/astral-sh/python-build-standalone/releases/download/20261215/$archive" -o work/python.tar.gz
echo 'd48c41b0e03bb060c3a87e18b00e4b1947671fb0286fa6c9066e1637f40c82c8  work/python.tar.gz' | shasum -a 256 -c -
tar -xzf work/python.tar.gz -C "$res"
py="$res/python/bin/python3"
export PYTHONDONTWRITEBYTECODE=1
"$py" -B -m pip install --no-compile --disable-pip-version-check --only-binary=:all: numpy==2.6.0 onnxruntime==1.32.0 pillow==13.1.0
find "$res/python" -type f \( -name '*.dylib' -o -name '*.so' -o -name 'python3.13' \) -exec codesign --force --sign - {} \;
"$py" -B -c 'import numpy, onnxruntime, PIL.Image, sqlite3, ssl'
# macOS's own list lacks the one that MovieLens needs.
cp "$res"/python/lib/python3.13/site-packages/pip/_vendor/certifi/cacert.pem "$res/cert.pem"
