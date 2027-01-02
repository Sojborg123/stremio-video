#!/usr/bin/env bash
# Run from shell/mac after the port has assembled libmpv and the command-line tools.
set -euo pipefail
res="$PWD/$1"
mkdir -p "$res/scripts"
(
    cd ../..
    cp video.lua english.lua extras.lua level.lua page.lua subs.lua recommended.json surround.wav speech.npz "$res/scripts/"
    cp -R fonts "$res/scripts/"
    for helper in discover faces filler find_english loudness match_audio pictures ratings songs spare speech titles remote together news; do
        if test -f "$helper.py"; then cp "$helper.py" "$res/scripts/"; fi
    done
    # The Windows-only IMDb child window is absent. Normal IMDb links open in the browser.
    {
        echo 'if (window === top && /^https?:/.test(location.protocol)) addEventListener("DOMContentLoaded", () => {'
        for page in page.js page-*.js; do
            if test "$page" != page-web.js; then cat "$page"; echo; echo ';'; fi
        done
        cat shell/mac/keys.js
        echo '});'
    } > "$res/page.js"
)
(cd "$res/scripts" && find . -type f > "$res/scripts.txt")
node --check "$res/page.js"
python3 assets.py "$res"
bash python.sh "$res"
