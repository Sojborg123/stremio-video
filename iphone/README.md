# Remote for Stremio

Your iPhone as the remote for Stremio on your PC.

<p>
<img src="../altstore/now.jpg" width="250" alt="What is playing, with a timeline and the buttons for pause, 10 seconds back and on, and the volume">
<img src="../altstore/move.jpg" width="250" alt="A large round pad that moves through Stremio, with OK in the middle">
<img src="../altstore/library.jpg" width="250" alt="Continue Watching and the library as posters, with a search field">
</p>

- **Now:** pause, move along the timeline, 10 seconds back or on, skip the intro, next episode, volume, subtitles and audio.
- **Move:** go through Stremio with your thumb: tap a side, swipe, or stay on it. Type with the iPhone's keyboard.
- **Library:** tap a title in Continue Watching, in your library or in a search, and it plays on the PC.
- **New episodes:** a notice when a series in your library has one, also when the PC is off. Off until you turn it on.

You need Stremio Custom on the PC, an iPhone with iOS 17 or newer, and both in the same Wi-Fi. (The films in these pictures are made up.)

## Install it

It is not in the App Store. [AltStore](https://altstore.io) puts it on your iPhone with your own Apple ID. That is free.

**Once, on the PC**

1. Install [iTunes from the Microsoft Store](https://apps.microsoft.com/detail/9pb2mz1zmb1s).
2. Download [AltServer](https://cdn.altstore.io/file/altstore/altinstaller.zip), unpack it and run **Setup.exe**.
3. Search for **AltServer** in the start menu and choose **Run as administrator**. If Windows asks, allow private networks.
4. Connect the iPhone with a cable, unlock it and trust the PC.
5. In iTunes, sign in with your Apple ID and turn on **Wi-Fi sync** for the iPhone.
6. Click AltServer's icon at the bottom right of the screen, then **Install AltStore**, then your iPhone. Enter your Apple ID and its password. AltStore says they go only to Apple.

**Once, on the iPhone**

7. **Settings → General → VPN & Device Management:** tap your Apple ID, then **Trust**.
8. **Settings → Privacy & Security → Developer Mode:** turn it on. The iPhone restarts.
9. Open this page on the iPhone and tap **[Show in AltStore](https://altstore.io/source/raw.githubusercontent.com/Sojborg123/stremio-video/main/altstore/source.json?app=io.github.sojborg123.stremioremote)**. Or open AltStore, tap **+** under **Sources** and enter this address:

   ```
   https://raw.githubusercontent.com/Sojborg123/stremio-video/main/altstore/source.json
   ```
10. Install **Remote for Stremio** there.

**Pair it**

11. In Stremio on the PC, open the settings, turn on **Phone remote** and choose **Pair a phone**. If Windows asks about its firewall, choose private networks.
12. Open the app (**Remote**), tap **Scan the code** and point at the screen. If the iPhone asks about devices in your network, tap **Allow**.

## Every week

Apple lets an app that is installed this way run for 7 days. AltStore renews it by itself before that, when AltServer runs on the PC and the iPhone is in the same Wi-Fi. So let AltServer start together with Windows.

By hand: open AltStore, **My Apps**, **Refresh All**. Did it run out anyway? Don't delete it. Renew it, and it is still paired.

Without the PC: AltStore can also renew with **Remote AltServer**, in its settings.

With a free Apple ID, 3 such apps can be active at a time. AltStore lets you switch between them.

More help: [AltStore's own guide](https://faq.altstore.io/altstore-classic/how-to-install-altstore-windows) and [what to do when it fails](https://faq.altstore.io/altstore-classic/troubleshooting-guide).

## For developers

SwiftUI without other libraries. There is no Xcode project in here: `xcodegen` makes it from [project.yml](project.yml). GitHub builds the app, tests it in the simulator against a stand-in for the PC ([standin/pc.py](standin/pc.py)) and packs it: see [iphone.yml](../.github/workflows/iphone.yml).

A new version: raise both numbers in `project.yml`, and add the version at the top of `versions` in [source.json](../altstore/source.json). The build stops if the two don't fit together.

Icons: [Stremio](https://github.com/Stremio/stremio-icons), MIT. Font: [Plus Jakarta Sans](https://github.com/tokotype/PlusJakartaSans), OFL. A hobby project, not made by Stremio.
