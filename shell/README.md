# Stremio Custom: changes to Stremio's own window

**Stremio Custom** is Stremio with Stremio Video built in. It is unofficial and not made by Stremio.

The window comes from [stremio-shell-ng](https://github.com/Stremio/stremio-shell-ng), which is under the GPL-3.0. Everything in this folder is too. What it adds: it loads `page*.js` into Stremio's page, lets the page and the player's scripts talk to each other, and shows IMDb at the side.

## Windows

`windows/changes.patch` belongs on version 5.0.31, commit `89d76fff093b24fc0632e7f5f674782742103060`:

```
git clone https://github.com/Stremio/stremio-shell-ng
cd stremio-shell-ng
git checkout 89d76fff093b24fc0632e7f5f674782742103060
git apply --ignore-whitespace ../windows/changes.patch
sh build-gnu.sh
```

`build-gnu.sh` needs Rust and [w64devkit](https://github.com/skeeto/w64devkit) in the PATH. Put the result next to the files of an installed Stremio, in a folder `stremio` inside this project. Stremio's own `server.js` and `stremio-runtime.exe` are not in this project, because they are not free software.
