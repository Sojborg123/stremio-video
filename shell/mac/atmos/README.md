# Dolby Atmos on a Mac

`atmos` takes the undecoded sound of a film (TrueHD or E-AC-3 with Atmos) from mpv, unpacks every sound with its place, and lets Apple's spatial mixer put it there: one way for headphones, another for the Mac's own loudspeakers. Another device that is headphones but does not say so (many USB adapters) can be named with `--headphones`. It changes over by itself when headphones are put on or taken off. Over HDMI, DisplayPort, AirPlay and to other loudspeakers it does nothing, the player plays as before.

This is not Dolby's own sound. The objects and their places are the film's, the placing is Apple's.

- `build.sh` makes `target/atmos` and `target/check` (macOS 15, Apple silicon, Xcode's command line tools, Rust).
- `target/check` tests the placing, pausing, jumping, changing over and keeping in step, without a film.
- `target/atmos film.ec3 --to headphones --wav out.wav` writes a file instead of playing.

## With mpv

    atmos PIPE --ipc SOCKET
    mpv --ao=pcm --ao-pcm-file=PIPE --audio-spdif=eac3,truehd --audio-buffer=0.05 --video-sync=desync --audio-pitch-correction=no --mc=1 --input-ipc-server=SOCKET

`atmos` makes the pipe if there is none, follows pause, jumps, volume and mute, and ends with the player. It sets in mpv:

- `user-data/atmosbridge-ready`: false when the player should play the sound itself
- `user-data/atmosbridge`: what is playing, in words
- `user-data/atmosbridge-late`: how many seconds later the sound comes. `audio-delay` has to be minus that. It changes with the device.

It sends `atmosbridge-decode eac3` as a script message when the sound has no Atmos in it. Another speed than 1 is not for it, the player has to play that itself.

## Made with

[truehd](https://crates.io/crates/truehd) and [OpenJOC](https://crates.io/crates/openjoc-api), both Apache-2.0: their licence texts have to come with the program. The rest is ours.
