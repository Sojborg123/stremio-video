# Stremio Video

Makes video in Stremio sharper and smoother, and finds and adds English audio when a version lacks it. One small window, no config files. Free, for Windows.

[![Before and after: the original on the left, sharpened with ArtCNN on the right](docs/compare.jpg)](https://sojborg123.github.io/stremio-video/)

**[Download the installer](https://github.com/Sojborg123/stremio-video/releases/latest/download/Stremio-Video-Setup.exe)** · [Compare the upscalers yourself](https://sojborg123.github.io/stremio-video/)

## What it does

- **Sharpen to 4K:** 1080p films and shows look crisper on a 4K screen. You choose the upscaler: FSRCNNX, ArtCNN or RTX Video. [See what each one does](https://sojborg123.github.io/stremio-video/).
- **Remove noise and grain:** cleans up 4K films and shows if you want that, inside the graphics card.
- **Smooth motion:** turns 24 frames per second into 48 while you watch.
- **English audio:** the best version is not in English? An English version is found by itself, through the Stremio addon you already use. Its audio and subtitles are added to the version you want, and the sound is lined up for you. The next episode is prepared while you watch, so it starts in English.
- **Dub or original:** remembered for each show. With English audio on, subtitles only show for signs, if the version has them.
- **Skip intros, skip outros:** jumps past them by itself, with a switch for each. It listens first, and only skips where nobody speaks. It learns the songs of each show. Until it knows them, it uses the times of TheIntroDB. If nothing follows the outro, Stremio goes on to the next episode.
- **Menu on the video:** press **E** while you watch, without leaving fullscreen.
- **Inside Stremio, if you like:** turn on **Only inside Stremio**, and a button at the left edge of Stremio opens the settings there. The app then has no window of its own.
- **Night mode:** louder speech, softer explosions.
- **Headphone surround:** makes 5.1 film sound come from around you. Off until you turn it on.
- **Smooth gradients:** removes stripes in skies and dark scenes.
- **RTX Video and RTX HDR:** extra choices if you have an NVIDIA RTX card.
- **Settings that fit your PC:** the installer tests your graphics card for a few seconds, and turns on what it can handle.
- **Settings that fit what you watch:** separate for anime and live action in 1080p and 4K, for DVD quality, and for single shows if you like.
- **Bigger buffer:** loads up to five minutes ahead, to ride out a slow connection. That can take 1 GB of memory.
- **Stutter protection:** eases the settings when your graphics card cannot keep up.
- **See original:** one click to compare.

![The menu on the video, opened with E](docs/menu.jpg)

## Stremio Custom (new, source only for now)

My own build of Stremio, with all of this inside it. The installer above is still version 1.3.0 and does not have it yet.

- **One click to play:** the best version of a film or episode starts by itself, and the next episode is already loaded.
- **Find, inside Discover:** For you, Three for tonight, Zapping, The wall and a star map. On the wall you can type what you feel like, such as "something thought provoking".
- **While you watch:** pictures on the timeline, who is on the screen, "last time" for a series you left for a while, and the other films of a series in the side bar.
- **Watch together:** the same film at the same second with a friend, each at home with their own Stremio and add-ons. It uses the free server of [Syncplay](https://syncplay.pl), which then sees your name, the title and your internet address. A friend with the normal Syncplay can join too.
- **IMDb:** ratings on every episode, and IMDb itself at the side.
- **Subtitles:** put them where you want with the mouse, and change their look.
- **Sound:** the same loudness everywhere, and Dolby Atmos on headphones (that last part needs a program that can't be shared here).
- **Updates:** looks on GitHub once a day, and a new version is installed with one click. Nothing about you is sent.
- **Also:** filler marks for anime, themes, and a test for how bright your screen gets.

Find builds its list of titles on your own PC, from IMDb's and MovieLens' public files. Those files are for private use only, so they are not part of this project. The wall can ask Google's AI if you give it your own key. It then sees only your sentence and your filters.

[How to build it](shell/README.md)


## What you need

- Windows 10 or 11 (64-bit)
- The Stremio desktop app, version 5.0.28 or newer
- For smooth motion: a fast graphics card. It stays off if yours is too slow for it, and works for videos up to 1080p.

Tested on one PC with an NVIDIA RTX 4080, where smooth motion with sharpening used about 75% of the card. AMD, Intel and smaller NVIDIA cards have not been tried yet. If a video stutters anyway, stutter protection eases the settings.

## Install

1. Download and run **[Stremio-Video-Setup.exe](https://github.com/Sojborg123/stremio-video/releases/latest/download/Stremio-Video-Setup.exe)**. Windows may say it protected your PC, because the file is not signed. Choose **More info**, then **Run anyway**.
2. Restart Stremio once.
3. Play something in Stremio, open **Stremio Video**, and choose what you like. Changes show right away.

No administrator rights needed. To remove it, uninstall it in Windows Settings. Stremio goes back to how it was.

## Automatic English audio

1. In Stremio, open **Addons** and choose **Share addon** on the addon you watch with. Copy the link. The address of the addon's settings page works as well.
2. Open **Stremio Video**, choose **Sound** and paste the link under **Find it automatically**. You only do this once.
3. Play something without English audio. The window shows what it finds, usually in well under a minute.

- Keep your addon's link to yourself. It can give access to your account.
- Both versions must be the same cut of the film or episode. If they do not match, nothing is added and the window tells you.
- If your addon plays through a download service such as TorBox, the few versions it checks appear in your list there, just as when you play them. That includes the next episode, once you are halfway through this one.
- Torrents are only used while the video you watch is a torrent itself, because opening one shares it from your PC.
- Without an addon link, play an English version for a few seconds and then the one you want, or insert the stream link of an English version.

## Good to know

- If you already use your own mpv settings in Stremio, they are kept.
- Before you turn on **Headphone surround**, turn off Dolby Atmos, DTS or Windows Sonic for headphones in Windows. Otherwise the sound can be processed twice.
- The program collects nothing. It does look up what you play:
  - Stremio's public list of titles tells whether it is animated.
  - Your own addon is asked for an English version, if you added it.
  - [TheIntroDB](https://theintrodb.org) is asked when the intro runs. It sees the episode and your IP address. Turn off **Skip intros** and **Skip outros** to stop this.
- Your addon's link stays on your PC until you remove it, and a stream link is deleted right after use.
- Unofficial: not made by or connected to Stremio.
- Free to use and share, but not to sell. One of the sharpeners (Ani4K v2) is for non-commercial use only. All credits and licences come with the program.

## Check your download

This is the fingerprint (SHA-256) of the version 1.3.0 installer:

```
ddd00cd55bb77ea48e2ca969bb662e7d5f894d76d8c77b4de1fed90ba56fdcdb
```

Run `Get-FileHash Stremio-Video-Setup.exe` in PowerShell, in the folder you downloaded it to. It should show the same fingerprint. The source code is public, and `installer/build.py` lists where every part comes from.

The malware scans of an earlier version, 1.1.1, are on [its release page](https://github.com/Sojborg123/stremio-video/releases/tag/v1.1.1).

![The program's window](docs/window.jpg)

## For developers

| Part | What it is |
|---|---|
| `app/` | The window, in Rust with egui |
| `video.lua`, `enhance.vpy` | Sharpening, smooth motion and sound, inside Stremio's player |
| `jump.lua` | Makes the picture come back sooner after a jump in the video |
| `menu.lua` | The menu on the video |
| `titles.py` | Looks up the title: its genre, the next episode and the times of the intro |
| `english.lua`, `find_english.py`, `match_audio.py` | Finds an English version, lines it up and adds its audio and subtitles |
| `speed.py` | Measures the graphics card, so that the window can recommend settings |
| `songs.py`, `speech.py` | Find the opening and the ending of an episode by their sound, and hear where someone speaks |
| `noise.glsl` | Removes noise from 4K video inside the graphics card |
| `later.lua`, `prepare.py`, `best.py`, `spare.py` | Improves whole episodes and films before you watch them, even while they still download. This needs several gigabytes of models and programs in a folder `extra`, which the installer does not bring. Without them the window does not show it |
| `janai.py` | The best sharpening for anime while you watch (AnimeJaNai). Needs that folder as well |
| `page*.js`, `page.lua` | What Stremio Custom adds to Stremio's page, and its line to the player |
| `discover.py` | The engine of Find |
| `ratings.py`, `filler.py`, `faces.py`, `pictures.py`, `loudness.py`, `grain.py` | IMDb ratings, filler episodes, actors, timeline pictures, loudness and film grain |
| `subs.lua`, `level.lua`, `extras.lua`, `atmos.lua` | Subtitles, loudness, the extras while you watch, and Dolby Atmos |
| `together.lua`, `together.py` | Watching together, in the language of Syncplay |
| `shell/` | The changes to Stremio's own window |
| `docs/` | The comparison page and the pictures on this page |
| `installer/` | Gathers the engine from its official releases and packs the installer. `surround.py` made `surround.wav`, `speech.py` made `speech.npz`, and `noise.py` made `noise.glsl` |

- **Tests:** `cargo test` in `app/`, `python test_find.py`, `python test_prepare.py`, `test_best.py`, `test_enhance.py`, `test_together.py`, and `test.lua` in mpv (its first lines say how).
- **Build:** the first lines of `app/Cargo.toml` and `installer/build.py` say what is needed. The installer also needs [Inno Setup](https://jrsoftware.org/isinfo.php) and 7-Zip.
- **Credits:** [installer/third-party.txt](installer/third-party.txt) lists the work of others this builds on.

---

Pictures: [*Morevna Episode 3*](https://morevnaproject.org/anime/episode-3/) by the Morevna Project, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/), and *Sintel*, © copyright Blender Foundation, durian.blender.org, [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). Enlarged and cropped.
