//! Settings window for Stremio's player. Writes settings.json, which video.lua and english.lua pick up,
//! and shows status.json, which video.lua writes. Both files sit next to this program.
//! Follows Stremio's design language: pill shapes, translucent cards with hairlines, headings above the cards.
#![windows_subsystem = "windows"]

mod inside;

use eframe::egui::{
    self, Align, Button, Color32, FontFamily, FontId, FontSelection, Frame, Layout, Margin, Mesh, Rect, RichText, Role, Sense, Stroke,
    StrokeKind, TextEdit, TextWrapMode, Ui, WidgetInfo, WidgetText, pos2, vec2,
};
use serde_json::{Value, json};
use std::{
    fs, io::{self, Read}, os::windows::process::CommandExt, path::{Path, PathBuf}, process::{Child, Command, ExitCode, Stdio}, sync::Arc, thread::JoinHandle,
    time::{Duration, Instant},
};

const PRESETS: [(&str, &str); 5] = [
    ("anime1080", "Anime 1080p"), ("anime4k", "Anime 4K"), ("live1080", "Live action 1080p"), ("live4k", "Live action 4K"), ("sd", "DVD quality"),
];
/// The pages of the window, with their icons.
#[derive(Clone, Copy, PartialEq)]
enum Page {
    Picture,
    Sound,
    Later,
    Playback,
}
const PAGES: [(Page, &str, &str); 4] =
    [(Page::Picture, "Picture", "\u{e0f6}"), (Page::Sound, "Sound", "\u{e1ab}"), (Page::Later, "Watch later", "\u{e087}"), (Page::Playback, "Playback", "\u{e080}")];
/// Something to choose: its name, its value and what it does.
type Choice<'a, T> = (&'a str, T, &'a str);
/// The upscalers that work while a video plays.
const UPSCALERS: [Choice<&str>; 4] = [
    ("Off", "none", "Plain scaling to your screen."),
    ("Natural", "fsrcnnx", "Closest to the original. Best for good streams. (FSRCNNX)"),
    ("Clean", "rtx", "Cleans up blocky, compressed streams. (RTX Video)"),
    ("Bold", "artcnn", "Stronger lines for rough anime. (ArtCNN)"),
];
const BACKGROUND: [Color32; 2] = [Color32::from_rgb(0x0D, 0x0C, 0x13), Color32::from_rgb(0x1C, 0x18, 0x3A)];
const SURFACE: Color32 = Color32::from_rgba_premultiplied(15, 15, 15, 15);
const POPUP: Color32 = Color32::from_rgb(0x17, 0x14, 0x2C);
const ACCENT: Color32 = Color32::from_rgb(0x6F, 0x4E, 0xF2);
const BRIGHT: Color32 = Color32::from_rgb(0xA9, 0x93, 0xFF);
const TEXT: Color32 = Color32::from_rgb(0xEE, 0xED, 0xF3);
const MUTED: Color32 = Color32::from_rgb(0xA6, 0xA2, 0xB8);
const WARNING: Color32 = Color32::from_rgb(0xFF, 0xB8, 0x4D);
const PILL: f32 = 40.0;
/// The link of the Stremio addon that finds English versions. It can contain an account key, so it is never shown again.
const ADDON: &str = "add-on.txt";
const NO_WINDOW: u32 = 0x0800_0000;
/// So many pictures in between a graphics card has to make per second in speed.py, for 2x smooth motion with sharper lines in 1080p, and for sharper lines
/// alone. An RTX 4080 makes 42 to 52. A second of video takes it 0.75 s: 24 of those pictures, and sharpening all 48 (FSRCNNX). Without them, sharpening takes
/// 0.11 s. So a card needs 34 and 5 of them to keep up, and the rest is to spare.
const SMOOTH: f64 = 38.0;
const SHARP: f64 = 7.6;
/// The work for DVD quality next to that.
const DVD: f64 = 0.2;

fn main() -> ExitCode {
    let dir = std::env::current_exe().ok().and_then(|p| p.parent().map(PathBuf::from)).unwrap_or_default();
    let stremio = PathBuf::from(std::env::var_os("APPDATA").unwrap_or_default()).join("Stremio");
    let done = match std::env::args().nth(1).as_deref() {
        // Used by the installer.
        Some("--connect") => connect(&dir, &stremio).is_ok(),
        Some("--disconnect") => {
            inside::leave();
            disconnect(&dir, &stremio).is_ok()
        }
        Some("--check") => recommend(&dir)["pc"]["speed"].is_number(),
        // Used by video.lua, with the number of Stremio's process.
        Some("--inside") => !inside::run(&dir, std::env::args().nth(2).and_then(|id| id.parse().ok()).unwrap_or(0)) || window(dir).is_ok(),
        _ => inside::ring() || window(dir).is_ok(),
    };
    if done { ExitCode::SUCCESS } else { ExitCode::FAILURE }
}

fn same_path(a: &str, b: &Path) -> bool {
    let plain = |path: &str| path.replace('\\', "/").to_lowercase();
    plain(a) == plain(&b.to_string_lossy())
}

/// Makes Stremio load the player scripts. Stremio keeps the path of one mpv config; a config the user already had stays in use.
fn connect(dir: &Path, stremio: &Path) -> io::Result<()> {
    let (chosen, ours, earlier) = (stremio.join("mpv-config.txt"), dir.join("mpv.conf"), dir.join("earlier-config.txt"));
    let current = fs::read_to_string(&chosen).unwrap_or_default().trim().to_owned();
    if !same_path(&current, &ours) {
        fs::write(&earlier, &current)?;
    }
    // Loads up to five minutes ahead instead of 150 MB, which is 15 seconds of a heavy 4K film. An HDR film stays as bright as it was made, and only what
    // the screen cannot reach is squeezed: the player's own way shows a whole scene darker, by up to two thirds when a few spots in it are very bright.
    let mut config = "# Written by Stremio Video. Put your own mpv settings in another file and choose it in Stremio before installing.\n\
        hwdec=auto-copy\ncache-secs=300\ndemuxer-max-bytes=1GiB\n\
        tone-mapping=bt.2390\nhdr-peak-percentile=99.995\nhdr-contrast-recovery=0.30\n".to_owned();
    let user = fs::read_to_string(&earlier).unwrap_or_default();
    // A config that loads these same scripts from another folder would run them twice.
    if fs::read_to_string(&user).is_ok_and(|text| !text.contains("/video.lua")) {
        config += &format!("include=\"{user}\"\n");
    }
    for script in ["video.lua", "english.lua"] {
        config += &format!("scripts-append=\"{}\"\n", dir.join(script).display()).replace('\\', "/");
    }
    fs::write(&ours, config)?;
    fs::create_dir_all(stremio)?;
    fs::write(chosen, &*ours.to_string_lossy())
}

/// Gives Stremio back the config it had, unless the user chose another one since.
fn disconnect(dir: &Path, stremio: &Path) -> io::Result<()> {
    let chosen = stremio.join("mpv-config.txt");
    if !same_path(fs::read_to_string(&chosen).unwrap_or_default().trim(), &dir.join("mpv.conf")) {
        return Ok(());
    }
    match fs::read_to_string(dir.join("earlier-config.txt")).unwrap_or_default() {
        earlier if earlier.is_empty() => fs::remove_file(chosen),
        earlier => fs::write(chosen, earlier),
    }
}

/// The PC's graphics cards, the one with the most memory first.
fn cards() -> Vec<String> {
    let class = r"HKLM\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}";
    let look_up = |value: &str| {
        let output = Command::new("reg").args(["query", class, "/s", "/v", value]).creation_flags(NO_WINDOW).output();
        output.map_or(String::new(), |o| String::from_utf8_lossy(&o.stdout).into_owned())
    };
    sort_cards(&look_up("DriverDesc"), &look_up("HardwareInformation.qwMemorySize"))
}

/// Reads what Windows' "reg query" says: under the key of each card "    Name    REG_SZ    Value".
fn sort_cards(names: &str, sizes: &str) -> Vec<String> {
    let values = |text: &str| {
        let (mut key, mut found) = (String::new(), Vec::new());
        for line in text.lines() {
            match line.trim_start().splitn(3, "    ").collect::<Vec<_>>()[..] {
                [_, _, value] => found.push((key.clone(), value.trim().to_owned())),
                _ => key = line.trim().to_owned(),
            }
        }
        found
    };
    let sizes = values(sizes);
    let size = |key: &str| sizes.iter().find(|(of, _)| of == key).and_then(|(_, size)| u64::from_str_radix(size.trim_start_matches("0x"), 16).ok()).unwrap_or(0);
    let mut cards = values(names);
    cards.sort_by_key(|(key, _)| std::cmp::Reverse(size(key)));
    cards.into_iter().map(|(_, name)| name).collect()
}

/// How many pictures in between the installer's engine could make per second on this PC, in 1080p. None if it does not work, or takes forever.
fn measure(dir: &Path) -> Option<f64> {
    let mut test = Command::new(dir.join("engine/python.exe")).arg(dir.join("speed.py")).stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null())
        .creation_flags(NO_WINDOW).spawn().ok()?;
    let begun = Instant::now();
    while test.try_wait().ok()?.is_none() {
        if begun.elapsed() > Duration::from_secs(30) {
            test.kill().ok()?;
        }
        std::thread::sleep(Duration::from_millis(50));
    }
    let mut said = String::new();
    test.stdout?.read_to_string(&mut said).ok()?;
    said.trim().parse().ok()
}

/// What the installer brings: safe for most PCs.
fn standard() -> Value {
    serde_json::from_str(include_str!("../../installer/recommended.json")).expect("recommended.json")
}

/// Finds out what this PC can do, and writes down which settings are best for it. The player uses those as well, until the user changes something.
fn recommend(dir: &Path) -> Value {
    let (mut advice, speed) = (standard(), measure(dir));
    if let Some(speed) = speed {
        for (preset, work) in [("anime1080", 1.0), ("live1080", 1.0), ("sd", DVD)] {
            let preset = &mut advice["presets"][preset];
            if speed >= SMOOTH * work {
                preset["motion"] = json!(2);
            } else if speed < SHARP * work {
                preset["upscaler"] = json!("none");
            }
        }
    }
    advice["pc"] = json!({ "card": cards().first(), "speed": speed });
    let _ = write(dir, "recommended.json", &serde_json::to_string_pretty(&advice).expect("plain JSON"));
    advice
}

/// The recommended settings with those that are the same for everyone, and apart from them what is known about this PC.
fn complete(mut recommended: Value) -> (Value, Value) {
    let pc = recommended.get_mut("pc").map(Value::take).unwrap_or_default();
    fill(&mut recommended, &json!({
        "protect": true, "night": false, "surround": false, "english": true, "signs": true, "skip_intro": true, "skip_ending": true, "early": true, "away": false, "keep": 0, "inside": false, "original": false, "shows": {}
    }));
    recommended.as_object_mut().expect("filled above").shift_remove("pc");
    (recommended, pc)
}

/// Writes through a second file, so the player never reads half a file.
fn write(dir: &Path, name: &str, text: &str) -> io::Result<()> {
    let (path, draft) = (dir.join(name), dir.join(format!("{name}.tmp")));
    fs::write(&draft, text)?;
    // The player may be reading the file at this very moment, which blocks replacing it.
    for _ in 0..20 {
        if fs::rename(&draft, &path).is_ok() {
            return Ok(());
        }
        std::thread::sleep(Duration::from_millis(10));
    }
    fs::rename(&draft, &path).inspect_err(|_| drop(fs::remove_file(&draft)))
}

fn window(dir: PathBuf) -> eframe::Result {
    let options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default().with_inner_size([980.0, 780.0]).with_min_inner_size([520.0, 420.0]).with_icon(logo()),
        centered: true,
        ..Default::default()
    };
    eframe::run_native("Stremio Video", options, Box::new(|cc| Ok(Box::new(App::new(dir, &cc.egui_ctx)))))
}

fn logo() -> egui::IconData {
    eframe::icon_data::from_png_bytes(include_bytes!("../logo/logo.png")).expect("logo.png")
}

struct App {
    dir: PathBuf,
    settings: Value,
    /// The text of settings.json that `settings` came from or went into.
    saved: String,
    recommended: Value,
    /// What recommended.json says about this PC: its graphics card, and how fast that is. Null if that was not looked at yet.
    pc: Value,
    /// Looks at it right now.
    checking: Option<JoinHandle<Value>>,
    status: Option<Value>,
    open: bool,
    /// Shown as a panel inside Stremio, see inside.rs.
    inside: bool,
    rtx: bool,
    /// The installer's engine for any graphics card, which is slower than the NVIDIA one.
    portable: bool,
    /// The folder with the best upscaler, noise removal and film model, which are too big for the installer.
    extra: bool,
    /// The program that improves whole episodes is there as well. Then `python` runs prepare.py.
    later: bool,
    python: PathBuf,
    /// What prepare.py works on, from later/list.json.
    list: Value,
    /// prepare.py, while it looks the wanted episodes up.
    adding: Option<Child>,
    /// What to prepare: "drawn" or "live", how many, and the choice to start with the open episode, with that episode's title.
    kind: &'static str,
    count: i64,
    from_here: Option<(String, bool)>,
    logo: egui::TextureHandle,
    /// The preset being edited. Follows the video that is playing.
    tab: &'static str,
    followed: String,
    page: Page,
    error: Option<String>,
    /// When the original picture was asked for.
    compared: Instant,
    link: String,
    link_note: &'static str,
    link_sent: Option<Instant>,
}

/// Adds everything `defaults` has and `value` lacks.
fn fill(value: &mut Value, defaults: &Value) {
    let Some(defaults) = defaults.as_object() else { return };
    if !value.is_object() {
        *value = json!({});
    }
    for (key, default) in defaults {
        match value.get_mut(key) {
            Some(existing) if default.is_object() => fill(existing, default),
            Some(_) => {}
            None => value[key] = default.clone(),
        }
    }
}

/// Settings as an older version left them, with everything that this one needs.
fn current(mut settings: Value, recommended: &Value) -> Value {
    // Until 1.3.0, one switch stood for both.
    if let Some(skip) = settings.as_object_mut().and_then(|all| all.shift_remove("skip")) {
        fill(&mut settings, &json!({ "skip_intro": skip, "skip_ending": skip }));
    }
    fill(&mut settings, recommended);
    settings
}

/// Keeps a preset playable after `changed` was set. The last choice wins.
fn settle(preset: &mut Value, changed: &str, rtx: bool) {
    if !matches!(preset["upscaler"].as_str(), Some("artcnn" | "fsrcnnx" | "janai")) {
        return;
    }
    // RTX HDR outputs RGB, which ArtCNN and FSRCNNX cannot process. Measured on the RTX 4080: 3x motion with any of these drops frames.
    let (hdr, triple) = (preset["hdr"] == true && preset["upscaler"] != "janai", preset["motion"] == 3);
    if (hdr && changed == "hdr") || (triple && changed == "motion") {
        preset["upscaler"] = json!(if rtx { "rtx" } else { "none" });
    } else {
        if hdr {
            preset["hdr"] = json!(false);
        }
        if triple {
            preset["motion"] = json!(2);
        }
    }
}

impl App {
    fn new(dir: PathBuf, ctx: &egui::Context) -> Self {
        style(ctx);
        let recommended = fs::read_to_string(dir.join("recommended.json")).ok().and_then(|text| serde_json::from_str(&text).ok());
        let (recommended, pc) = complete(recommended.unwrap_or_else(standard));
        let path = dir.join("settings.json");
        let settings = match fs::read_to_string(&path) {
            Ok(text) => serde_json::from_str(&text).unwrap_or_else(|_| {
                // Unreadable settings: keep the broken file for inspection and start from the recommended ones.
                let _ = fs::rename(&path, dir.join("settings.json.broken"));
                Value::Null
            }),
            Err(_) => Value::Null,
        };
        let settings = current(settings, &recommended);
        let icon = logo();
        let image = egui::ColorImage::from_rgba_unmultiplied([icon.width as usize, icon.height as usize], &icon.rgba);
        let options = egui::TextureOptions { mipmap_mode: Some(egui::TextureFilter::Linear), ..egui::TextureOptions::LINEAR };
        let (portable, cards) = (dir.join("engine").exists(), cards());
        let pc = if pc["card"] == json!(cards.first()) { pc } else { Value::Null };   // another card since then
        let extra = !portable && dir.join("extra").exists();
        let later = extra && dir.join("extra/videojanai").exists();
        let mut app = Self {
            dir, settings, saved: String::new(), recommended, pc, checking: None, status: None, open: false, inside: false, rtx: cards.iter().any(|card| card.contains(" RTX ")), portable, extra, logo: ctx.load_texture("logo", image, options),
            later, python: "C:/workspace/HyperMPV/python.exe".into(), list: Value::Null, adding: None, kind: "drawn", count: 3, from_here: None,
            tab: "live1080", followed: String::new(), page: Page::Picture, error: None, compared: Instant::now(),
            link: String::new(), link_note: "", link_sent: None,
        };
        app.read_status();
        app.set_original(false);
        app
    }

    /// Finds out once what this PC can do, while no video needs the graphics card.
    fn look_at_pc(&mut self) {
        if self.checking.as_ref().is_some_and(JoinHandle::is_finished) {
            let advice = self.checking.take().expect("just seen").join().unwrap_or_else(|_| standard());
            (self.recommended, self.pc) = complete(advice);
            if !self.dir.join("settings.json").exists() {   // nothing was changed yet
                self.settings = self.recommended.clone();
            }
        }
        if self.portable && self.pc.is_null() && self.checking.is_none() && self.playing().is_none() {
            let dir = self.dir.clone();
            self.checking = Some(std::thread::spawn(move || recommend(&dir)));
        }
    }

    /// The menu on the video changes the settings too.
    fn read_settings(&mut self) {
        let text = fs::read_to_string(self.dir.join("settings.json")).unwrap_or_default();
        // A half-written file fails to parse, and is read again at the next look.
        if text != self.saved && let Ok(new) = serde_json::from_str(&text) {
            let new = current(new, &self.recommended);
            if new["original"] != self.settings["original"] {
                self.compared = Instant::now();
            }
            (self.settings, self.saved) = (new, text);
        }
    }

    fn read_status(&mut self) {
        let path = self.dir.join("status.json");
        // video.lua rewrites the file at least every 2 seconds while Stremio is open.
        self.open = fs::metadata(&path).and_then(|m| m.modified()).is_ok_and(|t| t.elapsed().unwrap_or_default() < Duration::from_secs(6));
        // A half-written file fails to parse; the previous status stays until the next look.
        if let Some(new) = fs::read_to_string(&path).ok().and_then(|text| serde_json::from_str(&text).ok()) {
            self.status = Some(new);
        }
        let preset = self.status("preset").to_owned();
        if preset != self.followed {
            self.tab = PRESETS.iter().find(|(key, _)| *key == preset).map_or(self.tab, |(key, _)| key);
            self.followed = preset;
        }
        // A new video always starts enhanced, so follow the player once it has had time to react.
        let shown = self.open && self.status.as_ref().is_some_and(|s| s["original"] == true);
        if !shown && self.compared.elapsed() > Duration::from_secs(4) {
            self.set_original(false);
        }
        // The link can contain an account key, so it never stays behind.
        if self.link_sent.is_some_and(|t| t.elapsed() > Duration::from_secs(5)) {
            self.link_sent = None;
            if fs::remove_file(self.dir.join("english-link.txt")).is_ok() {
                self.link_note = "Stremio did not pick up the link. Restart Stremio and try again.";
            }
        }
    }

    fn read_list(&mut self) {
        // prepare.py replaces the file while this reads it now and then; the previous list stays until the next look.
        if let Some(new) = fs::read_to_string(self.dir.join("later/list.json")).ok().and_then(|text| serde_json::from_str(&text).ok()) {
            self.list = new;
        }
        if self.adding.as_mut().is_some_and(|child| !matches!(child.try_wait(), Ok(None))) {
            self.adding = None;
        }
    }

    /// Changes the list of episodes to prepare. The work itself goes on after this window is closed.
    fn prepare(&mut self, arguments: &[&str]) {
        match Command::new(&self.python).arg(self.dir.join("prepare.py")).args(arguments).creation_flags(NO_WINDOW).spawn() {
            Ok(child) => self.adding = Some(child),
            Err(e) => self.error = Some(format!("The episodes could not be prepared: {e}")),
        }
    }

    fn status(&self, key: &str) -> &str {
        self.status.as_ref().and_then(|s| s[key].as_str()).unwrap_or("")
    }

    fn playing(&self) -> Option<&'static str> {
        PRESETS.iter().find(|(key, _)| self.open && self.status("preset") == *key).map(|(_, name)| *name)
    }

    /// The show being watched, if it has its own picture settings. Those are then the ones shown and changed.
    fn own_show(&self) -> Option<String> {
        let show = self.status("show");
        (self.open && self.settings["shows"][show]["presets"].is_object()).then(|| show.to_owned())
    }

    /// Remembers something for one show. Null forgets it again.
    fn remember(&mut self, show: &str, key: &str, value: Value) {
        self.settings["shows"][show][key] = value;
        if let Some(shows) = self.settings["shows"].as_object_mut() {
            let entry = shows[show].as_object_mut().expect("filled above");
            entry.retain(|_, value| !value.is_null());
            if entry.is_empty() {
                shows.shift_remove(show);
            }
        }
    }

    fn save(&mut self) {
        let text = serde_json::to_string_pretty(&self.settings).expect("settings are plain JSON");
        self.error = write(&self.dir, "settings.json", &text).err().map(|e| format!("Your change could not be saved: {e}"));
        self.saved = text;
    }

    fn set_original(&mut self, original: bool) {
        if self.settings["original"] != original {
            self.settings["original"] = json!(original);
            self.compared = Instant::now();
            self.save();
        }
    }

    fn mode(&self) -> &str {
        let own = self.own_show().and_then(|show| self.settings["shows"][show]["mode"].as_str());
        own.or(self.settings["mode"].as_str()).unwrap_or("auto")
    }

    fn set_mode(&mut self, mode: &str) {
        match self.own_show() {
            Some(show) => self.settings["shows"][show]["mode"] = json!(mode),
            None => self.settings["mode"] = json!(mode),
        }
        self.save();
    }

    fn preset(&self) -> &Value {
        let own = self.own_show().and_then(|show| self.settings["shows"][show]["presets"].get(self.tab));
        own.unwrap_or(&self.settings["presets"][self.tab])
    }

    fn set_preset(&mut self, preset: Value) {
        match self.own_show() {
            Some(show) => self.settings["shows"][show]["presets"][self.tab] = preset,
            None => self.settings["presets"][self.tab] = preset,
        }
        self.save();
    }

    fn set(&mut self, key: &str, value: Value) {
        let mut preset = self.preset().clone();
        preset[key] = value;
        settle(&mut preset, key, self.rtx);
        self.set_preset(preset);
    }

    fn send_link(&mut self) {
        let mut link = self.link.trim().to_owned();
        let mut lower = link.to_lowercase();
        if lower.starts_with("stremio://") {
            link.replace_range(..7, "https");
            lower = link.to_lowercase();
        }
        // The address of an addon's settings page works as well.
        if lower.ends_with("/configure") {
            link.replace_range(link.len() - "configure".len().., "manifest.json");
            lower = link.to_lowercase();
        }
        let addon = lower.contains("/manifest.json");
        self.link_note = if lower.starts_with("magnet:") {
            "That is a torrent link. Choose Copy stream link instead of Copy magnet link."
        } else if !(lower.starts_with("http://") || lower.starts_with("https://")) || link.contains(char::is_whitespace) {
            "That is not a video link. It should start with http."
        } else if !addon && !self.open {
            "Open Stremio first, then add the link."
        } else if addon && write(&self.dir, ADDON, &link).is_err() {
            "The link could not be saved. Try again."
        } else if self.open && write(&self.dir, "english-link.txt", if addon { "search" } else { &link }).is_err() {
            "The link could not be handed to Stremio. Try again."
        } else {
            self.link.clear();
            self.link_sent = self.open.then(Instant::now);
            ""
        };
    }

    fn show(&mut self, ui: &mut Ui) {
        if let Some(error) = &self.error {
            ui.label(text(error, 14.0, 500.0).color(WARNING));
            ui.add_space(12.0);
        }
        self.now_playing(ui);
        ui.add_space(28.0);
        match self.page {
            Page::Picture => self.picture(ui),
            Page::Sound => self.sound(ui),
            Page::Later => self.watch_later(ui),
            Page::Playback => self.playback(ui),
        }
    }

    /// The pages on the left. In a narrow window only their icons.
    fn pages(&mut self, ui: &mut Ui, narrow: bool) {
        ui.spacing_mut().item_spacing.y = 4.0;
        ui.horizontal(|ui| {
            ui.add_space(6.0);
            ui.add(egui::Image::new(&self.logo).fit_to_exact_size(vec2(34.0, 34.0)));
            if !narrow {
                ui.add_space(2.0);
                ui.label(text("Stremio Video", 18.0, 600.0));
            }
        });
        ui.add_space(24.0);
        let to_go = self.to_go();
        for (page, name, icon) in PAGES {
            if page == Page::Later && !self.later {
                continue;
            }
            let (rect, response) = ui.allocate_exact_size(vec2(ui.available_width(), 46.0), Sense::click());
            let chosen = page == self.page;
            response.widget_info(|| WidgetInfo::selected(Role::Tab, true, chosen, name));
            if chosen || response.hovered() {
                ui.painter().rect_filled(rect, 16.0, if chosen { Color32::from_white_alpha(24) } else { SURFACE });
            }
            let color = if chosen || response.hovered() { TEXT } else { MUTED };
            let write = |words: &str, size: f32, weight: f32, color: Color32, x: f32, align: Align| {
                let galley = WidgetText::from(text(words, size, weight)).into_galley(ui, Some(TextWrapMode::Extend), f32::INFINITY, FontId::proportional(size));
                let at = pos2(x - if align == Align::Center { galley.size().x / 2.0 } else { 0.0 }, rect.center().y - galley.size().y / 2.0);
                ui.painter().galley_with_override_text_color(at, galley, color);
            };
            write(icon, 20.0, 400.0, if chosen { BRIGHT } else { color }, rect.left() + 24.0, Align::Center);
            if !narrow {
                write(name, 15.0, 600.0, color, rect.left() + 48.0, Align::Min);
            }
            if page == Page::Later && to_go > 0 {
                let at = if narrow { rect.right_top() + vec2(-10.0, 12.0) } else { pos2(rect.right() - 22.0, rect.center().y) };
                ui.painter().circle_filled(at, 10.0, ACCENT);
                let galley = ui.painter().layout_no_wrap(to_go.to_string(), FontId::proportional(12.0), TEXT);
                ui.painter().galley(at - galley.size() / 2.0, galley, TEXT);
            }
            focus_ring(ui, &response, 16.0);
            let response = response.on_hover_cursor(egui::CursorIcon::PointingHand);
            if response.clicked() {
                self.page = page;
            }
            if narrow {
                response.on_hover_text(name);
            }
        }
        if !narrow && self.open && self.status.as_ref().is_some_and(|s| s["menu"] == true) {
            ui.with_layout(Layout::bottom_up(Align::Min), |ui| ui.label(text("Press E while you watch for a menu on the video.", 13.0, 400.0).color(MUTED)));
        }
    }

    /// How many episodes are still waiting or being made.
    fn to_go(&self) -> usize {
        let episodes = self.list["episodes"].as_array().map_or(&[][..], Vec::as_slice);
        episodes.iter().filter(|e| matches!(e["state"].as_str(), Some("waiting" | "working"))).count()
    }

    fn now_playing(&mut self, ui: &mut Ui) {
        let (playing, show) = (self.playing(), self.status("show").to_owned());
        let title = if self.status.is_none() {
            "Almost ready"
        } else if !self.open {
            "Stremio is closed"
        } else if !show.is_empty() {
            show.as_str()
        } else if playing.is_some() {
            "Now playing"
        } else {
            "Nothing playing"
        };
        let detail = self.status("text");
        let mut summary = match playing {
            // "3840x2160 at 48 fps, 0 dropped frames" becomes "48 fps".
            Some(_) if self.status.as_ref().is_some_and(|s| s["prepared"] == true) => format!("Prepared picture · {}", detail.split(" at ").nth(1).and_then(|t| t.split(',').next()).unwrap_or(detail)),
            Some(name) => format!("{name} · {}", detail.split(" at ").nth(1).and_then(|t| t.split(',').next()).unwrap_or(detail)),
            None if self.status.is_none() => "Restart Stremio once to connect it to this app.".into(),
            None if self.open && !show.is_empty() => "Playing without enhancements".into(),
            None if self.open => "Open a video in Stremio. Changes apply right away.".into(),
            None => "Changes apply to the next video you play.".into(),
        };
        if self.open && !self.status("eased").is_empty() {
            summary += &format!("\nTo stop stuttering: {}", self.status("eased"));
        }
        let original = self.settings["original"] == true;
        card(ui, |ui| {
            row(ui, title, &summary, |ui| {
                if playing.is_some() && ui.add(pill(if original { "See enhanced" } else { "See original" })).clicked() {
                    self.set_original(!original);
                }
            });
        });
    }

    /// The upscalers that work while a video plays.
    fn upscalers(&self) -> Vec<Choice<'static, &'static str>> {
        UPSCALERS.into_iter().filter(|(_, value, _)| *value != "rtx" || self.rtx).collect()
    }

    /// What suits this PC, see recommend().
    fn this_pc(&mut self, ui: &mut Ui) {
        if self.pc.is_null() {
            let (title, help) = match self.checking {
                Some(_) => ("Checking this PC", "Takes a few seconds, to find the settings that it can handle."),
                None => ("Recommended for this PC", "Not checked yet, because a video is playing."),
            };
            return row(ui, title, help, |_| {});
        }
        let what = match self.pc["speed"].as_f64() {
            None => "The standard settings, because its speed could not be measured.",
            Some(speed) if speed >= SMOOTH => "Sharper lines and 2x smooth motion.",
            Some(speed) if speed >= SHARP => "Sharper lines. 2x smooth motion only in DVD quality, or it would stutter.",
            Some(speed) if speed >= SHARP * DVD => "Sharper lines only in DVD quality, or it would stutter.",
            Some(_) => "Nothing extra, or it would stutter.",
        };
        let mut advised = self.settings["presets"].clone();
        for (name, _) in PRESETS {
            for key in ["upscaler", "motion"] {
                if let Some(value) = self.recommended["presets"][name].get(key) {
                    advised[name][key] = value.clone();
                }
            }
            settle(&mut advised[name], "upscaler", self.rtx);
        }
        let used = advised == self.settings["presets"];
        row(ui, "Recommended for this PC", &format!("{}: {what}", self.pc["card"].as_str().unwrap_or("Your graphics card")), |ui| {
            if ui.add(if used { pill("Check again") } else { pill("Use").fill(ACCENT) }).clicked() {
                if used {
                    self.pc = Value::Null;
                } else {
                    self.settings["presets"] = advised;
                    self.save();
                }
            }
        });
    }

    fn picture(&mut self, ui: &mut Ui) {
        let enhanced = self.mode() != "off";
        header(ui, "Picture", "Sharper and smoother while you watch. Changes show right away.", |ui| {
            if let Some(on) = toggle(ui, "Enhance video", enhanced) {
                self.set_mode(if on { "auto" } else { "off" });
            }
            ui.label(text("Enhance video", 14.0, 500.0));
        });
        if self.portable {
            card(ui, |ui| self.this_pc(ui));
            ui.add_space(20.0);
        }
        ui.add_enabled_ui(enhanced, |ui| {
            self.tab = segments(ui, "Settings for", self.tab, &PRESETS.map(|(key, name)| (name, key, ""))).unwrap_or(self.tab);
            ui.add_space(14.0);
            let (preset, uhd) = (self.preset().clone(), self.tab.ends_with("4k"));
            let mut change = None;
            card(ui, |ui| {
                let show = self.status("show").to_owned();
                if self.open && !show.is_empty() {
                    let own = self.own_show().is_some();
                    let help = if own { "These choices are remembered for this show." } else { "Your choices now apply to everything you watch." };
                    row(ui, &format!("Only for {show}"), help, |ui| {
                        if let Some(on) = toggle(ui, "Only for this show", own) {
                            self.remember(&show, "presets", if on { json!({}) } else { Value::Null });
                            self.remember(&show, "mode", Value::Null);
                            self.save();
                        }
                    });
                }
                if !uhd {
                    let mut options = self.upscalers();
                    if self.extra && self.tab == "anime1080" {
                        options.push(("Best", "janai", "The cleanest and sharpest lines. (AnimeJaNai)"));
                    }
                    change = choice(ui, "Sharpen to 4K", preset["upscaler"].as_str().unwrap_or("none"), &options).map(|v| ("upscaler", json!(v)));
                }
                // The portable engine is too slow for 4K.
                if !(uhd && self.portable) {
                    let needed = if self.tab == "sd" { SMOOTH * DVD } else { SMOOTH };
                    let stutters = self.portable && self.pc["speed"].as_f64().is_some_and(|speed| speed < needed);
                    let twice = if stutters { "48 frames per second. Too much for this PC, so expect stutter." } else { "48 frames per second." };
                    // 3x is too slow in 4K, and with the portable engine.
                    let options = &[("Off", 1, "The original film look."), ("2x", 2, twice), ("3x", 3, "72 frames per second.")][..if uhd || self.portable { 2 } else { 3 }];
                    change = change.take().or(choice(ui, "Smooth motion", preset["motion"].as_i64().unwrap_or(1), options).map(|v| ("motion", json!(v))));
                }
                if self.extra || uhd {   // in 4K, any graphics card does it by itself
                    // Both of those leave no time for the better way, see video.lua.
                    let simpler = if !uhd && preset["upscaler"] == "janai" && preset["motion"] == 2 { " Next to Best and 2x, in a simpler way." } else { "" };
                    let [light, strong] = ["Removes fine noise and grain.", "Removes heavy noise and grain, and a little detail with it."].map(|help| format!("{help}{simpler}"));
                    let options = [("Off", json!(0), "Film grain stays as it was made."), ("Light", json!(1), &*light), ("Strong", json!(2), &*strong),
                        ("Auto", json!("auto"), "Looks at each video, and removes only what is there.")];
                    let options = options.each_ref().map(|(name, value, help)| (*name, value, *help));
                    let noise = if preset["noise"].is_null() { &json!(0) } else { &preset["noise"] };
                    change = change.take().or(choice(ui, "Remove noise and grain", noise, &options).map(|v| ("noise", v.clone())));
                }
            });
            heading(ui, "Fine-tuning");
            card(ui, |ui| {
                for (key, title, help, offered) in [
                    ("deband", "Smooth gradients", "Removes stripes in skies and dark scenes.", true),
                    ("hdr", "RTX HDR", "Turns normal video into HDR. Needs HDR on in Windows.", self.rtx && !uhd),
                    ("scene", "Scene-cut detection", "Keeps smooth motion from blending two shots together.", !(self.portable && uhd)),
                ] {
                    if offered {
                        row(ui, title, help, |ui| change = change.take().or(toggle(ui, title, preset[key] == true).map(|on| (key, json!(on)))));
                    }
                }
                let name = PRESETS.iter().find(|(key, _)| *key == self.tab).map_or("", |(_, name)| name);
                row(ui, &format!("Reset {name}"), "Back to the recommended picture settings.", |ui| {
                    if ui.add(pill("Reset")).clicked() {
                        self.set_preset(self.recommended["presets"][self.tab].clone());
                    }
                });
            });
            if let Some((key, value)) = change {
                self.set(key, value);
            }
        });
    }

    fn sound(&mut self, ui: &mut Ui) {
        header(ui, "Sound", "Speech you can follow, and English audio where it is missing.", |_| {});
        let on = self.settings["english"] == true;
        let addon = self.dir.join(ADDON).exists();
        let result = self.status("english").trim_end_matches('.');
        let english = match (on, self.open && !result.is_empty()) {
            (false, _) => "Adds English audio to versions that lack it.".into(),
            (_, true) => format!("{result}."),
            _ if addon => "Added by itself to versions that lack it.".into(),
            _ => "Play an English version for a few seconds, then the one you want.".into(),
        };
        card(ui, |ui| {
            self.switch(ui, "english", "English audio", &english);
            let show = self.status("show").to_owned();
            if on && self.open && !show.is_empty() {
                let original = self.settings["shows"][&show]["audio"] == "original";
                row(ui, &format!("Not for {show}"), "Keeps this show in its original language.", |ui| {
                    if let Some(original) = toggle(ui, "Original audio for this show", original) {
                        self.remember(&show, "audio", if original { json!("original") } else { Value::Null });
                        self.save();
                    }
                });
            }
            self.switch(ui, "signs", "Subtitles for signs only", "With English audio on, if the version has them.");
            if on && addon {
                row(ui, "Automatic search", "Finds the English version with the addon you inserted.", |ui| {
                    if ui.add(pill("Remove")).clicked() && fs::remove_file(self.dir.join(ADDON)).is_err() {
                        self.link_note = "The addon could not be removed. Try again.";
                    }
                });
            }
            if on {
                self.link_row(ui, addon);
            }
        });
        heading(ui, "Everything you hear");
        let blocked = self.open && self.status.as_ref().is_some_and(|s| s["night_blocked"] == true);
        let night = if blocked { "Not working now. Turn off audio passthrough in Stremio." } else { "Louder speech, softer explosions." };
        card(ui, |ui| {
            self.switch(ui, "night", "Night mode", night);
            if self.dir.join("atmos/AtmosBridge.exe").is_file() {
                let now = self.status.as_ref().filter(|_| self.open).and_then(|s| s["atmos"].as_str()).map(|s| format!("Now playing: {s}"));
                self.switch(ui, "atmos", "Dolby Atmos", now.as_deref().unwrap_or("Film sound from around and above you. Needs Dolby Atmos for Headphones, turned on in Windows."));
            }
            self.switch(ui, "surround", "Headphone surround", "Makes 5.1 film sound come from around you.");
        });
    }

    fn link_row(&mut self, ui: &mut Ui, addon: bool) {
        let (title, help) = match addon {
            true => ("Or insert a link", "In Stremio, right-click an English version and choose Copy stream link."),
            false => ("Find it automatically", "In Stremio, open Addons, choose Share addon on the one you watch with, and paste its link here. \
                Only needed once. The stream link of an English version works too, for one video."),
        };
        tall_row(ui, title, if self.link_note.is_empty() { help } else { self.link_note }, |ui| {
            ui.horizontal(|ui| {
                let frame = Frame::new().fill(SURFACE).corner_radius(PILL / 2.0).inner_margin(Margin::symmetric(18, 10));
                let width = ui.available_width() - 90.0;
                let field = ui.add(TextEdit::singleline(&mut self.link).hint_text("https://").desired_width(width).frame(frame));
                ui.ctx().accesskit_node_builder(field.id, |node| node.set_label("Link to an addon or an English version"));
                let empty = self.link.trim().is_empty();
                let clicked = ui.add(pill(if empty { "Paste" } else { "Add" }).min_size(vec2(82.0, PILL))).clicked();
                if clicked && empty {
                    field.request_focus();
                    ui.ctx().send_viewport_cmd(egui::ViewportCommand::RequestPaste);
                } else if !empty && (clicked || field.lost_focus() && ui.input(|i| i.key_pressed(egui::Key::Enter))) {
                    self.send_link();
                }
            });
        });
    }

    fn watch_later(&mut self, ui: &mut Ui) {
        header(ui, "Watch later", "Improved before you watch, with more than your PC can do live.", |_| {});
        let open = self.status.as_ref().filter(|_| self.open).map_or(Value::Null, |s| s["playing"].clone());
        let title = open["title"].as_str().unwrap_or("").to_owned();
        if title.is_empty() {
            self.kind = segments(ui, "Choices for", self.kind, &[("Anime", "drawn", ""), ("Live action", "live", "")]).unwrap_or(self.kind);
            ui.add_space(14.0);
        } else {
            self.kind = if open["drawn"] == false { "live" } else { "drawn" };
        }
        card(ui, |ui| self.choose(ui, &open, &title));
        self.on_the_list(ui);
        ui.add_space(20.0);
        card(ui, |ui| {
            self.switch(ui, "early", "Next episode early", "Starts on it while you watch, with your choices and what is left of the graphics card. Leaves out what takes an hour.");
            if self.settings["early"] == true {
                self.switch(ui, "away", "More while you are away", "Prepares the two after that as well, once nobody has used the PC for 5 minutes. The PC stays awake until they are ready.");
            }
            let last = "The last ones you watched stay, about 1 GB each. Older ones are deleted.";
            let options = [("None", 0, "Deleted as soon as you have watched them."), ("1", 1, last), ("3", 3, last), ("5", 5, last), ("10", 10, last),
                ("All", 1000, "They stay until the disk has less than 20 GB left. Then the oldest go.")];
            if let Some(keep) = choice(ui, "Keep watched episodes", self.settings["keep"].as_i64().unwrap_or(0), &options) {
                self.settings["keep"] = json!(keep);
                self.save();
                self.prepare(&["watched"]);
            }
        });
    }

    /// What to prepare, and how.
    fn choose(&mut self, ui: &mut Ui, open: &Value, title: &str) {
        // "Show - Episode (1x02)", or a film's name
        let episode = title.rsplit_once(" (").is_some_and(|(name, number)| name.contains(" - ") && number.trim_end_matches(')').split('x').all(|n| n.parse::<u32>().is_ok()));
        let (mut here, mut count) = (true, 1);
        if title.is_empty() {
            // Only the choices, for the next time.
        } else if episode {
            here = self.from_here.as_ref().filter(|(of, _)| of == title).map_or(open["begun"] != true, |(_, here)| *here);
            if let Some(this) = choice(ui, "Start with", here, &[("This episode", true, title), ("The next one", false, title)]) {
                here = this;
                self.from_here = Some((title.to_owned(), here));
            }
            let numbers = [("1", 1), ("3", 3), ("6", 6), ("12", 12), ("24", 24)].map(|(name, number)| (name, number, "Made one after the other."));
            self.count = choice(ui, "How many episodes", self.count, &numbers).unwrap_or(self.count);
            count = self.count;
        } else {
            row(ui, title, "The film that is open in Stremio.", |_| {});
        }
        let kind = self.kind;
        let how = self.settings["later"][kind].clone();
        let [upscaler, motion, noise] = ["upscaler", "motion", "noise"].map(|key| how[key].as_str().unwrap_or(""));
        let mut upscalers = self.upscalers();
        let mut motions = vec![("Off", "1", "The original film look."), ("2x", "2", "48 frames per second. (RIFE)"), ("3x", "3", "72 frames per second. (RIFE)")];
        let mut noises = vec![("Off", "0", "Film grain stays as it was made."), ("Light", "1", "Removes fine noise and grain. (NL4D)"),
            ("Strong", "2", "Removes heavy noise and grain, and a little detail with it. (NL4D)")];
        if kind == "drawn" {
            upscalers.push(("Sharp", "sharp", "The crispest lines, a bit harder than they were drawn. (AnimeJaNai Sharp)"));
            upscalers.push(("Best", "janai", "Clean and sharp lines, true to the drawing. (AnimeJaNai)"));
            motions.push(("Best", "best", "48 frames per second, with the most natural pictures in between. Takes about an hour. (GMFSS)"));
            noises.push(("Extreme", "best", "Only for old videos full of noise. On others, Light and Strong look better. Takes over an hour. (SCUNet)"));
        } else {
            upscalers.push(("Sharp", "sharp", "Crisper detail than Natural, but less true to the original. (Live Action SPAN)"));
        }
        noises.push(("Auto", "auto", "Looks at each episode, and removes only what is there."));
        let mut change = choice(ui, "Sharpen to 4K", upscaler, &upscalers).map(|v| ("upscaler", v));
        change = change.or(choice(ui, "Smooth motion", motion, &motions).map(|v| ("motion", v)));
        change = change.or(choice(ui, "Remove noise and grain", noise, &noises).map(|v| ("noise", v)));
        let (length, effort) = (open["duration"].as_f64().unwrap_or(0.0) / 60.0, effort(kind, upscaler, motion, noise));
        let each = length * (effort + 0.08);   // and the download, and what comes before the first picture
        let obstacle = if !self.dir.join(ADDON).exists() {
            Some(("Your addon is missing", "First insert its link on the Sound page, under English audio."))
        } else if title.is_empty() || length == 0.0 {
            Some(("Nothing is open", "Open an episode or a film in Stremio to prepare it like this."))
        } else if open["uhd"] == true {
            Some(("This version is 4K or HDR already", "Open one in normal 1080p to prepare that."))
        } else if effort == 0.0 {
            Some(("Nothing to prepare", "These choices already work while you watch."))
        } else {
            None
        };
        // The player shows what is there as soon as it is made faster than it plays.
        let soon = if effort < 0.8 { "You can start watching after a few minutes. " } else { "" };
        let goes_on = format!("{soon}Goes on after a restart of the PC, and waits while you play a game.");
        let (time, help) = match obstacle {
            Some((what, help)) => (what.into(), help.into()),
            None if count > 1 => (format!("About {} for {count} episodes", about(each * count as f64)), format!("{} each. {goes_on}", about(each))),
            None => (format!("About {}", about(each)), goes_on),
        };
        let busy = self.adding.is_some();
        row(ui, &time, &help, |ui| {
            if obstacle.is_none() && ui.add_enabled(!busy, pill(if busy { "One moment" } else { "Prepare" }).fill(ACCENT)).clicked() {
                let (length, size, count) = (open["duration"].to_string(), open["bytes"].to_string(), count.to_string());
                let mut arguments = vec!["add", title, &length, &size, &count, upscaler, motion, noise];
                arguments.extend(here.then_some("this"));
                self.prepare(&arguments);
            }
        });
        if let Some((key, value)) = change {
            self.settings["later"][kind][key] = json!(value);
            self.save();
        }
    }

    /// The episodes and films that are waiting, being made or ready.
    fn on_the_list(&mut self, ui: &mut Ui) {
        let (episodes, problem) = (self.list["episodes"].as_array().cloned().unwrap_or_default(), self.list["problem"].as_str().map(|p| format!("{p}.")));
        if episodes.is_empty() && problem.is_none() {
            return;
        }
        let (to_go, paused) = (self.to_go(), self.list["paused"] == true);
        let help = match (to_go, paused) {
            (0, _) => "Play them in Stremio as usual. The prepared picture shows by itself.".into(),
            (_, true) => format!("{to_go} to go. Nothing is being made now."),
            _ => format!("{to_go} to go. You can close this window and Stremio."),
        };
        ui.add_space(28.0);
        ui.horizontal(|ui| {
            ui.set_min_height(PILL);
            ui.vertical(|ui| {
                ui.set_width(ui.available_width() - 130.0);
                ui.spacing_mut().item_spacing.y = 2.0;
                ui.label(text("On the list", 17.0, 600.0));
                ui.label(text(help, 13.0, 400.0).color(MUTED));
            });
            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                if to_go > 0 && ui.add(pill(if paused { "Go on" } else { "Pause" })).clicked() {
                    self.prepare(&[if paused { "go" } else { "pause" }]);
                }
            });
        });
        ui.add_space(10.0);
        card(ui, |ui| {
            if let Some(problem) = problem {
                row(ui, "That did not work", &problem, |_| {});
            }
            for e in &episodes {
                let word = |key: &str| e[key].as_str().unwrap_or("");
                let (state, part) = (word("state"), e["part"].as_f64().unwrap_or(0.0));
                let left = e["left"].as_f64().map_or(String::new(), |seconds| format!(" · {} left", about(seconds / 60.0)));
                let mut detail = match state {
                    "ready" => format!("{} · {:.1} GB", if e["watched"].is_number() { "Watched" } else { "Ready" }, e["size"].as_f64().unwrap_or(0.0) / 1e9),
                    "working" if part > 0.0 => {
                        let ahead = e["speed"].as_f64().is_some_and(|speed| speed >= 1.0) && e["done"].as_f64().is_some_and(|done| done >= 60.0);
                        format!("{} · {:.0}%{left}{}", word("text"), part * 100.0, if ahead { " · you can start watching" } else { "" })
                    }
                    "failed" => format!("Not prepared: {}.", word("text")),
                    _ => word("text").to_owned(),
                };
                if state != "failed" {
                    detail += &recipe(e);
                }
                let name = match e["season"].as_i64() {
                    Some(season) => format!("{} {season}x{:02} {}", word("show"), e["episode"].as_i64().unwrap_or(0), word("called")),
                    None => word("show").to_owned(),
                };
                cell(ui, |ui| {
                    ui.horizontal(|ui| {
                        ui.set_min_height(PILL);
                        ui.vertical(|ui| {
                            ui.set_width(ui.available_width() - 60.0);
                            titles(ui, &name, &detail);
                            if state == "working" {
                                ui.add_space(7.0);
                                bar(ui, part as f32);
                            }
                        });
                        ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                            if cross(ui, "Remove", &name).clicked() {
                                self.prepare(&["remove", word("name")]);
                            }
                        });
                    });
                });
            }
        });
    }

    fn playback(&mut self, ui: &mut Ui) {
        header(ui, "Playback", "What happens by itself while you watch.", |_| {});
        let mode = self.mode().to_owned();
        card(ui, |ui| {
            self.switch(ui, "skip_intro", "Skip intros", "Only where nobody speaks. Learns the songs of each show, and until then uses times from theintrodb.org.");
            self.switch(ui, "skip_ending", "Skip outros", "Works the same way. If nothing follows the song, Stremio goes on to the next episode.");
            self.switch(ui, "protect", "Stutter protection", "Eases the picture settings when your graphics card cannot keep up.");
            if mode != "off" {
                let help = "Decides which picture settings a video gets. Auto recognises anime and cartoons by their genre.";
                if let Some(mode) = choice(ui, "Type of video", mode.as_str(), &[("Auto", "auto", help), ("Anime", "anime", help), ("Live action", "live", help)]) {
                    self.set_mode(mode);
                }
            }
        });
        ui.add_space(20.0);
        card(ui, |ui| {
            let help = match (self.settings["inside"] == true, self.inside, self.open) {
                (true, false, true) => "One moment, it opens in Stremio.",
                (true, false, false) => "It will be there the next time you open Stremio.",
                _ => "This app gets a button at the left edge of Stremio instead of a window of its own, and closes with it.",
            };
            self.switch(ui, "inside", "Only inside Stremio", help);
        });
    }

    /// A row with a switch for a setting that counts for every video.
    fn switch(&mut self, ui: &mut Ui, key: &str, title: &str, help: &str) {
        row(ui, title, help, |ui| {
            if let Some(on) = toggle(ui, title, self.settings[key] == true) {
                self.settings[key] = json!(on);
                self.save();
            }
        });
    }
}

impl eframe::App for App {
    fn ui(&mut self, ui: &mut Ui, _: &mut eframe::Frame) {
        self.read_settings();
        self.read_status();
        self.read_list();
        self.look_at_pc();
        ui.ctx().request_repaint_after(Duration::from_millis(500));
        // With "Only inside Stremio" on, this window makes way for the panel as soon as that can open.
        let mut close = if self.inside { ui.input(|i| i.key_pressed(egui::Key::Escape)) } else { self.open && self.settings["inside"] == true && inside::ring() };
        egui::CentralPanel::default().frame(Frame::new()).show(ui, |ui| {
            let area = ui.max_rect();
            let mut mesh = Mesh::default();
            let middle = BACKGROUND[0].lerp_to_gamma(BACKGROUND[1], 0.5);
            for (corner, color) in [
                (area.left_top(), middle), (area.right_top(), BACKGROUND[1]), (area.left_bottom(), BACKGROUND[0]), (area.right_bottom(), middle),
            ] {
                mesh.colored_vertex(corner, color);
            }
            mesh.add_triangle(0, 1, 2);
            mesh.add_triangle(1, 2, 3);
            ui.painter().add(mesh);
            let narrow = area.width() < 760.0;
            let beside = Frame::new().fill(Color32::from_black_alpha(50)).inner_margin(Margin::symmetric(14, 26));
            egui::Panel::left("pages").resizable(false).show_separator_line(false).exact_size(if narrow { 76.0 } else { 224.0 }).frame(beside).show(ui, |ui| self.pages(ui, narrow));
            if self.inside {
                Frame::new().inner_margin(Margin { left: 18, right: 18, top: 16, bottom: 0 }).show(ui, |ui| ui.horizontal(|ui| {
                    ui.label(text("Stremio Video", 18.0, 600.0));
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| close |= cross(ui, "Close", "settings").clicked());
                }));
            }
            // Each page keeps its own place.
            egui::ScrollArea::vertical().id_salt(self.page as u8).auto_shrink(false).show(ui, |ui| {
                Frame::new().inner_margin(if narrow { 18 } else { 28 }).show(ui, |ui| {
                    ui.set_max_width(ui.available_width().min(760.0));
                    self.show(ui);
                });
            });
        });
        if close {
            ui.ctx().send_viewport_cmd(egui::ViewportCommand::Close);
        }
    }
}

impl Drop for App {
    /// Never leave the enhancements off because the window was closed while comparing, nor a link behind.
    fn drop(&mut self) {
        self.set_original(false);
        if self.link_sent.is_some() {
            std::thread::sleep(Duration::from_millis(1500));
            let _ = fs::remove_file(self.dir.join("english-link.txt"));
        }
    }
}

fn text(text: impl Into<String>, size: f32, weight: f32) -> RichText {
    RichText::new(text).size(size).variation("wght", weight)
}

/// The name of a page and what it is for, with room for a control on the right.
fn header(ui: &mut Ui, title: &str, help: &str, control: impl FnOnce(&mut Ui)) {
    ui.horizontal(|ui| {
        ui.vertical(|ui| {
            ui.set_width(ui.available_width() - 180.0);
            ui.spacing_mut().item_spacing.y = 2.0;
            ui.label(text(title, 24.0, 600.0));
            ui.label(text(help, 14.0, 400.0).color(MUTED));
        });
        ui.with_layout(Layout::right_to_left(Align::Center), control);
    });
    ui.add_space(16.0);
}

fn heading(ui: &mut Ui, title: &str) {
    ui.add_space(28.0);
    ui.label(text(title, 17.0, 600.0));
    ui.add_space(10.0);
}

fn pill(label: &str) -> Button<'_> {
    Button::new(text(label, 14.0, 500.0)).min_size(vec2(0.0, PILL))
}

/// A round button with a cross. Screen readers also hear what it is for.
fn cross(ui: &mut Ui, does: &str, to: &str) -> egui::Response {
    let (rect, response) = ui.allocate_exact_size(vec2(36.0, 36.0), Sense::click());
    response.widget_info(|| WidgetInfo::labeled(Role::Button, true, format!("{does} {to}")));
    ui.painter().circle_filled(rect.center(), 18.0, if response.hovered() { Color32::from_white_alpha(40) } else { SURFACE });
    for arm in [vec2(4.5, 4.5), vec2(4.5, -4.5)] {
        ui.painter().line_segment([rect.center() - arm, rect.center() + arm], Stroke::new(1.6, TEXT));
    }
    focus_ring(ui, &response, 18.0);
    response.on_hover_cursor(egui::CursorIcon::PointingHand).on_hover_text(does)
}

fn card(ui: &mut Ui, content: impl FnOnce(&mut Ui)) {
    Frame::new().fill(SURFACE).corner_radius(20).show(ui, |ui| {
        ui.set_width(ui.available_width());
        ui.spacing_mut().item_spacing.y = 0.0;
        content(ui);
    });
}

/// Space for one row of a card, with a hairline above every row but the first.
fn cell(ui: &mut Ui, content: impl FnOnce(&mut Ui)) {
    let top = ui.min_rect();
    if top.height() > 1.0 {
        ui.painter().hline(top.left() + 20.0..=top.right() - 20.0, top.bottom(), Stroke::new(1.0, SURFACE));
    }
    Frame::new().inner_margin(Margin::symmetric(20, 14)).show(ui, |ui| {
        ui.set_width(ui.available_width());
        content(ui);
    });
}

fn titles(ui: &mut Ui, title: &str, help: &str) {
    ui.spacing_mut().item_spacing.y = 3.0;
    ui.add(egui::Label::new(text(title, 15.0, 500.0)).truncate());
    if !help.is_empty() {
        ui.label(text(help, 13.0, 400.0).color(MUTED));
    }
}

/// A title and explanation on the left, a control on the right.
fn row(ui: &mut Ui, title: &str, help: &str, control: impl FnOnce(&mut Ui)) {
    cell(ui, |ui| {
        ui.horizontal(|ui| {
            ui.set_min_height(PILL);
            ui.vertical(|ui| {
                ui.set_width(ui.available_width() - 130.0);
                titles(ui, title, help);
            });
            ui.with_layout(Layout::right_to_left(Align::Center), control);
        });
    });
}

/// The same with a wide control, which goes below in a narrow window.
fn tall_row(ui: &mut Ui, title: &str, help: &str, control: impl FnOnce(&mut Ui)) {
    cell(ui, |ui| {
        if ui.available_width() < 580.0 {
            titles(ui, title, help);
            ui.add_space(10.0);
            return control(ui);
        }
        ui.horizontal(|ui| {
            ui.set_min_height(PILL);
            ui.vertical(|ui| {
                ui.set_width(ui.available_width() - 416.0);
                titles(ui, title, help);
            });
            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                ui.set_max_width(400.0);
                control(ui);
            });
        });
    });
}

/// A row of choices. What the chosen one does stands under the title, and what each of them does shows under the mouse.
fn choice<T: PartialEq + Copy>(ui: &mut Ui, title: &str, current: T, options: &[Choice<T>]) -> Option<T> {
    let help = options.iter().find(|(_, value, _)| *value == current).map_or("", |(_, _, help)| help);
    let mut clicked = None;
    tall_row(ui, title, help, |ui| clicked = segments(ui, title, current, options));
    clicked
}

fn bar(ui: &mut Ui, part: f32) {
    let (rect, _) = ui.allocate_exact_size(vec2(ui.available_width(), 4.0), Sense::hover());
    ui.painter().rect_filled(rect, 2.0, Color32::from_white_alpha(28));
    ui.painter().rect_filled(Rect::from_min_size(rect.min, vec2(rect.width() * part.clamp(0.0, 1.0), 4.0)), 2.0, BRIGHT);
}

/// How long it takes to prepare a video, as a share of its own length. Measured on an RTX 4080, at 24 frames per second.
/// The steps happen at the same time, but share the graphics card.
fn effort(kind: &str, upscaler: &str, motion: &str, noise: &str) -> f64 {
    let each = match (upscaler, kind) {
        ("sharp", "live") => 0.55,
        ("janai" | "sharp", _) => 0.2,
        _ if motion == "1" && matches!(noise, "0" | "auto") => return 0.0,
        _ => 0.12,
    };
    let improving = each * match motion { "1" => 1.0, "3" => 3.0, _ => 2.0 };
    let removing = match (noise, kind) { ("0", _) => 0.0, ("best", _) => 3.0, (_, "live") => 0.4, _ => 0.3 };   // each drawing only once
    removing + improving + if motion == "best" { 2.4 } else { 0.0 }
}

/// "15 minutes" or "3.5 hours".
fn about(minutes: f64) -> String {
    let hours = (minutes / 30.0).round() / 2.0;
    match hours {
        _ if minutes < 55.0 => format!("{:.0} minutes", (minutes / 5.0).ceil().max(1.0) * 5.0),
        1.0 => "1 hour".into(),
        _ => format!("{hours} hours"),
    }
}

/// What a prepared video is made with, in the names that the makers gave it.
fn recipe(video: &Value) -> String {
    let upscaler = match video["upscaler"].as_str() {
        Some("fsrcnnx") => "FSRCNNX",
        Some("rtx") => "RTX Video",
        Some("artcnn") => "ArtCNN",
        Some("janai") => "AnimeJaNai",
        Some("sharp") => if video["drawn"] == false { "Live Action SPAN" } else { "AnimeJaNai Sharp" },
        _ => "",
    };
    let motion = match video["motion"].as_str() { Some("2") => "2x", Some("3") => "3x", Some("best") => "GMFSS", _ => "" };
    let noise = match video["noise"].as_str() { Some("1") => "NL4D light", Some("2") => "NL4D strong", Some("best") => "SCUNet", _ => "" };
    [upscaler, motion, noise].into_iter().filter(|name| !name.is_empty()).map(|name| format!(" · {name}")).collect()
}

fn focus_ring(ui: &Ui, response: &egui::Response, radius: f32) {
    if response.has_focus() {
        ui.painter().rect_stroke(response.rect, radius, Stroke::new(2.0, TEXT), StrokeKind::Outside);
    }
}

/// Returns the new state when it was clicked.
fn toggle(ui: &mut Ui, label: &str, on: bool) -> Option<bool> {
    let (rect, response) = ui.allocate_exact_size(vec2(50.0, 28.0), Sense::click());
    let enabled = ui.is_enabled();
    response.widget_info(|| WidgetInfo::selected(Role::Switch, enabled, on, label));
    let t = ui.ctx().animate_bool_responsive(response.id, on);
    let off = if response.hovered() { SURFACE.additive() } else { Color32::from_white_alpha(28) };
    ui.painter().rect_filled(rect, 14.0, off.lerp_to_gamma(ACCENT, t));
    ui.painter().circle_filled(pos2(egui::lerp(rect.left() + 14.0..=rect.right() - 14.0, t), rect.center().y), 10.0, TEXT);
    focus_ring(ui, &response, 14.0);
    response.on_hover_cursor(egui::CursorIcon::PointingHand).clicked().then_some(!on)
}

/// Choices in one pill, with a highlight that slides to the selected one. Returns the value that was clicked.
fn segments<T: PartialEq + Copy>(ui: &mut Ui, group: &str, current: T, options: &[Choice<T>]) -> Option<T> {
    let width = (ui.available_width() - 8.0) / options.len() as f32;
    // In a narrow window, a long name goes on in a second line.
    let names: Vec<_> = options.iter().map(|(name, ..)| {
        let mut job = Arc::unwrap_or_clone(WidgetText::from(text(*name, 14.0, 600.0)).into_layout_job(ui.style(), FontSelection::Default, Align::Center));
        (job.halign, job.wrap.max_width) = (Align::Center, width);
        ui.painter().layout_job(job)
    }).collect();
    let height = names.iter().fold(PILL - 6.0, |height: f32, name| height.max(name.size().y + 12.0));
    let (track, _) = ui.allocate_exact_size(vec2(ui.available_width(), height + 8.0), Sense::hover());
    ui.painter().rect_filled(track, PILL / 2.0 + 1.0, SURFACE);
    let place = |index: f32| Rect::from_min_size(track.min + vec2(4.0 + width * index, 4.0), vec2(width, height));
    if let Some(index) = options.iter().position(|(_, value, _)| *value == current) {
        let index = ui.ctx().animate_value_with_time(ui.scope_id().with(group), index as f32, 0.18);
        ui.painter().rect_filled(place(index), PILL / 2.0 - 3.0, ACCENT);
    }
    let mut clicked = None;
    // Where every option would say the same, that stands under the title already.
    let (enabled, telling) = (ui.is_enabled(), options.iter().any(|(_, _, help)| *help != options[0].2));
    for (index, (&(label, value, help), name)) in options.iter().zip(names).enumerate() {
        let (rect, selected) = (place(index as f32), value == current);
        let response = ui.interact(rect, ui.scope_id().with((group, index)), Sense::click()).on_hover_cursor(egui::CursorIcon::PointingHand);
        // Screen readers hear "Smooth motion: Off" instead of just "Off".
        response.widget_info(|| WidgetInfo::selected(Role::RadioButton, enabled, selected, format!("{group}: {label}")));
        let color = if selected || response.hovered() { Color32::WHITE } else { MUTED };
        ui.painter().galley_with_override_text_color(rect.center() - vec2(0.0, name.size().y / 2.0), name, color);
        focus_ring(ui, &response, PILL / 2.0 - 3.0);
        if response.clicked() && !selected {
            clicked = Some(value);
        }
        if telling {
            let response = response.on_hover_text(help);
            // egui takes it away on a click, until the mouse moves. What was just chosen keeps it.
            if selected && response.hovered() && ui.input(|i| i.pointer.time_since_last_click() < i.pointer.time_since_last_movement() + 0.1) {
                egui::Tooltip::for_widget(&response).show(|ui| ui.label(help));
            }
        }
    }
    clicked
}

fn style(ctx: &egui::Context) {
    let mut fonts = egui::FontDefinitions::default();
    fonts.font_data.insert("jakarta".into(), egui::FontData::from_static(include_bytes!("../fonts/PlusJakartaSans.ttf")).into());
    // Only the icons that this window uses, cut out of Lucide's font.
    fonts.font_data.insert("lucide".into(), egui::FontData::from_static(include_bytes!("../fonts/Lucide.ttf")).into());
    fonts.families.get_mut(&FontFamily::Proportional).expect("default family").splice(0..0, ["jakarta".into(), "lucide".into()]);
    ctx.set_fonts(fonts);
    ctx.set_theme(egui::Theme::Dark);
    ctx.all_styles_mut(|style| {
        for font in style.text_styles.values_mut() {
            font.size = 14.0;
        }
        style.spacing.button_padding = vec2(18.0, 8.0);
        style.spacing.interact_size.y = PILL;
        style.visuals.override_text_color = Some(TEXT);
        style.visuals.window_fill = POPUP;
        style.visuals.window_stroke = Stroke::new(1.0, SURFACE);
        style.visuals.menu_corner_radius = 14.into();
        style.visuals.selection.bg_fill = ACCENT;
        let widgets = &mut style.visuals.widgets;
        for widget in [&mut widgets.inactive, &mut widgets.hovered, &mut widgets.active, &mut widgets.open, &mut widgets.noninteractive] {
            widget.corner_radius = ((PILL / 2.0) as u8).into();
            widget.weak_bg_fill = SURFACE;
            widget.expansion = 0.0;
        }
        // Stremio outlines its pills under the mouse and the keyboard focus.
        widgets.hovered.bg_stroke = Stroke::new(1.5, MUTED);
        widgets.active.bg_stroke = Stroke::new(2.0, TEXT);
    });
}

#[cfg(test)]
mod tests;
