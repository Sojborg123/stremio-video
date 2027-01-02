# Stremio Custom for Apple silicon

This unofficial build uses [REVENGE977’s macOS port](https://github.com/REVENGE977/stremio-shell-ng-macos/tree/e8d66ae3bd662ce23d96bbf9419379d2142516ea) of Stremio’s shell. The changes here are GPL-3.0. The Mac port supplies the window, WebKit bridge, OpenGL player and library bundler.

On an Apple silicon Mac with macOS 15 or newer, open the disk image, drag the app into Applications and open it. This build is signed locally and has no Apple notarization. If macOS blocks it and you trust the build, use **System Settings → Privacy & Security → Open Anyway** and confirm. See [Apple’s instructions](https://support.apple.com/en-us/102445).

macOS may ask whether the app may find devices on your local network. That is Stremio’s own server, which looks for TVs to cast to. Films play just the same if you say no.

The first start needs internet access to fetch Stremio’s official server. The app checks its SHA-256 before every launch. Data lives in `~/Library/Application Support/Stremio Custom`.

To build from a clean checkout with Xcode command line tools, Homebrew, stable Rust and Node 22, run `brew install mpv ffmpeg dylibbundler` and `bash shell/mac/build.sh`. The disk image goes into `shell/mac/work`. The Mac workflow tests a separate copy with a silent, locally generated clip.
