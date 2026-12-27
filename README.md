# Stremio Video

Makes video in Stremio sharper and smoother, and finds and adds English audio when a version lacks it. One small window, no config files. Free, for Windows.

[![Watch the 42-second demo](docs/sharpen.jpg)](https://github.com/Sojborg123/stremio-video/releases/latest/download/Stremio-Video-demo.mp4)

**[Download the installer](https://github.com/Sojborg123/stremio-video/releases/latest/download/Stremio-Video-Setup.exe)** · [Watch the demo](https://github.com/Sojborg123/stremio-video/releases/latest/download/Stremio-Video-demo.mp4) (42 seconds)

## What it does

- **Sharpen to 4K:** 1080p films and shows look crisper on a 4K screen.
- **Smooth motion:** turns 24 frames per second into 48 while you watch.
- **English audio:** the best version is not in English? An English version is found by itself, through the Stremio addon you already use. Its audio and subtitles are added to the version you want, and the sound is lined up for you.
- **Night mode:** louder speech, softer explosions.
- **Smooth gradients:** removes stripes in skies and dark scenes.
- **RTX Video and RTX HDR:** extra choices if you have an NVIDIA RTX card.
- **Settings that fit what you watch:** separate for anime and live action, in 1080p and 4K, and for single shows if you like.
- **Stutter protection:** eases the settings when your graphics card cannot keep up.
- **See original:** one click to compare.

## What you need

- Windows 10 or 11 (64-bit)
- The Stremio desktop app, version 5.0.28 or newer
- For smooth motion: a fast graphics card. It is off until you turn it on, and works for videos up to 1080p.

Tested on one PC with an NVIDIA RTX 4080, where smooth motion used about 40% of the card. AMD, Intel and smaller NVIDIA cards have not been tested yet.

## Install

1. Download and run **[Stremio-Video-Setup.exe](https://github.com/Sojborg123/stremio-video/releases/latest/download/Stremio-Video-Setup.exe)**. Windows may say it protected your PC, because the file is not signed. Choose **More info**, then **Run anyway**.
2. Restart Stremio once.
3. Play something in Stremio, open **Stremio Video**, and choose what you like. Changes show right away.

No administrator rights needed. To remove it, uninstall it in Windows Settings. Stremio goes back to how it was.

## Automatic English audio

1. In Stremio, open **Addons** and choose **Share addon** on the addon you watch with. Copy the link.
2. Open **Stremio Video** and paste the link under **Find it automatically**. You only do this once.
3. Play something without English audio. The window shows what it finds, usually in well under a minute.

- Keep your addon's link to yourself. It can give access to your account.
- Both versions must be the same cut of the film or episode. If they do not match, nothing is added and the window tells you.
- If your addon plays through a download service such as TorBox, the few versions it checks appear in your list there, just as when you play them.
- Torrents are only used while the video you watch is a torrent itself, because opening one shares it from your PC.
- Without an addon link, play an English version for a few seconds and then the one you want, or insert the stream link of an English version.

## Good to know

- If you already use your own mpv settings in Stremio, they are kept.
- The program collects nothing. Automatic search asks Stremio's public list of titles and your own addon for the title you play. Your addon's link stays on your PC until you remove it, and a stream link is deleted right after use.
- Unofficial: not made by or connected to Stremio.
- Free to use and share, but not to sell. One of the sharpeners (Ani4K v2) is for non-commercial use only. All credits and licences come with the program.

## Malware scans

All scans are of the version 1.1.0 installer, on 27 December 2026. This is its fingerprint (SHA-256):

```
bb4678b83860a39dcc758c5cb463c16a892f8206c0a73d1d7266ced406b74406
```

| Scanner | Result |
|---|---|
| [VirusTotal](https://www.virustotal.com/gui/file/bb4678b83860a39dcc758c5cb463c16a892f8206c0a73d1d7266ced406b74406), 70 scanners at once | 68 found nothing, 2 flagged it |
| In VirusTotal: Kaspersky, Bitdefender, ESET, Malwarebytes, Avast, AVG, Avira, Sophos, Symantec, Trend Micro, CrowdStrike | Nothing found |
| In VirusTotal: Microsoft | Flagged as `Program:Win32/Wacapew.C!ml` |
| In VirusTotal: APEX | Flagged as `Malicious` |
| Microsoft Defender on a Windows 11 PC, the installer and the files inside | Nothing found |
| ClamAV 1.5.5, the installer and the files inside | Nothing found |

**About the two flags:** neither names a known virus. They look like false alarms from automatic guessing (`!ml` stands for machine learning), which is common for new installers without a paid signature. Microsoft does not flag [the program itself](https://www.virustotal.com/gui/file/8c6080ce7e034eb08ec79b67dc0ce2c9b1b26664d1265ee70385acfde080f652), only the installer around it. Windows may still warn you or block the download.

**Check your download:** run `Get-FileHash Stremio-Video-Setup.exe` in PowerShell, in the folder you downloaded it to. It should show the same fingerprint. The source code is public, and `installer/build.py` lists where every part comes from.

![The program's window](docs/window.jpg)

## For developers

| Part | What it is |
|---|---|
| `app/` | The window, in Rust with egui |
| `video.lua`, `enhance.vpy` | Sharpening and smooth motion, inside Stremio's player |
| `english.lua`, `find_english.py`, `match_audio.py` | Finds an English version, lines it up and adds its audio and subtitles |
| `installer/` | Gathers the engine from its official releases and packs the installer |

- **Tests:** `cargo test` in `app/`, `python test_find.py`, and `test.lua` in mpv (its first lines say how).
- **Build:** the first lines of `app/Cargo.toml` and `installer/build.py` say what is needed. The installer also needs [Inno Setup](https://jrsoftware.org/isinfo.php) and 7-Zip.
- **Credits:** [installer/third-party.txt](installer/third-party.txt) lists the work of others this builds on.

---

Film clips in the video and pictures: *Sintel*, © copyright Blender Foundation, durian.blender.org, and *Tears of Steel*, (CC) Blender Foundation, mango.blender.org. Both [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/), shortened and cropped.
