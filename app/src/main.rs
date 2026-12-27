//! Settings window for Stremio's player. Writes settings.json, which video.lua and english.lua pick up,
//! and shows status.json, which video.lua writes. Both files sit next to this program.
//! Follows Stremio's design language: pill shapes, translucent cards with hairlines, headings above the cards.
#![windows_subsystem = "windows"]

use eframe::egui::{
    self, Align, Button, Color32, ComboBox, FontFamily, FontId, Frame, Layout, Margin, Mesh, Rect, RichText, Role, Sense, Stroke,
    StrokeKind, TextEdit, TextWrapMode, Ui, Vec2, WidgetInfo, WidgetText, pos2, vec2,
};
use serde_json::{Value, json};
use std::{fs, io, os::windows::process::CommandExt, path::{Path, PathBuf}, process::{Command, ExitCode}, time::{Duration, Instant}};

const PRESETS: [(&str, &str); 5] = [
    ("anime1080", "Anime 1080p"), ("anime4k", "Anime 4K"), ("live1080", "Live action 1080p"), ("live4k", "Live action 4K"), ("sd", "DVD quality"),
];
const BACKGROUND: [Color32; 2] = [Color32::from_rgb(0x0D, 0x0C, 0x13), Color32::from_rgb(0x1C, 0x18, 0x3A)];
const SURFACE: Color32 = Color32::from_rgba_premultiplied(15, 15, 15, 15);
const POPUP: Color32 = Color32::from_rgb(0x17, 0x14, 0x2C);
const ACCENT: Color32 = Color32::from_rgb(0x6F, 0x4E, 0xF2);
const TEXT: Color32 = Color32::from_rgb(0xEE, 0xED, 0xF3);
const MUTED: Color32 = Color32::from_rgb(0xA6, 0xA2, 0xB8);
const WARNING: Color32 = Color32::from_rgb(0xFF, 0xB8, 0x4D);
const PILL: f32 = 40.0;
/// The link of the Stremio addon that finds English versions. It can contain an account key, so it is never shown again.
const ADDON: &str = "add-on.txt";

fn main() -> ExitCode {
    let dir = std::env::current_exe().ok().and_then(|p| p.parent().map(PathBuf::from)).unwrap_or_default();
    let stremio = PathBuf::from(std::env::var_os("APPDATA").unwrap_or_default()).join("Stremio");
    let done = match std::env::args().nth(1).as_deref() {
        // Used by the installer.
        Some("--connect") => connect(&dir, &stremio).is_ok(),
        Some("--disconnect") => disconnect(&dir, &stremio).is_ok(),
        _ => window(dir).is_ok(),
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
    // Loads up to five minutes ahead instead of 150 MB, which is 15 seconds of a heavy 4K film.
    let mut config = "# Written by Stremio Video. Put your own mpv settings in another file and choose it in Stremio before installing.\n\
        hwdec=auto-copy\ncache-secs=300\ndemuxer-max-bytes=1GiB\n".to_owned();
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

/// Whether the PC has an NVIDIA RTX card, which RTX Video and RTX HDR need.
fn has_rtx() -> bool {
    const NO_WINDOW: u32 = 0x0800_0000;
    let cards = r"HKLM\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}";
    let found = Command::new("reg").args(["query", cards, "/s", "/v", "DriverDesc"]).creation_flags(NO_WINDOW).output();
    found.is_ok_and(|o| String::from_utf8_lossy(&o.stdout).contains(" RTX "))
}

fn window(dir: PathBuf) -> eframe::Result {
    let options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default().with_inner_size([600.0, 1320.0]).with_min_inner_size([520.0, 400.0]).with_icon(logo()),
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
    status: Option<Value>,
    open: bool,
    rtx: bool,
    /// The installer's engine for any graphics card, which is slower than the NVIDIA one.
    portable: bool,
    logo: egui::TextureHandle,
    /// The preset being edited. Follows the video that is playing.
    tab: &'static str,
    followed: String,
    more: bool,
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

/// Keeps a preset playable after `changed` was set. The last choice wins.
fn settle(preset: &mut Value, changed: &str, rtx: bool) {
    if !matches!(preset["upscaler"].as_str(), Some("artcnn" | "fsrcnnx")) {
        return;
    }
    // RTX HDR outputs RGB, which these two upscalers cannot process. Measured on the RTX 4080: 3x motion with them drops frames.
    let (hdr, triple) = (preset["hdr"] == true, preset["motion"] == 3);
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
        let mut recommended: Value =
            recommended.unwrap_or_else(|| serde_json::from_str(include_str!("../../installer/recommended.json")).expect("recommended.json"));
        fill(&mut recommended, &json!({
            "protect": true, "night": false, "surround": false, "english": true, "signs": true, "skip": true, "original": false, "shows": {}
        }));
        let path = dir.join("settings.json");
        let mut settings = match fs::read_to_string(&path) {
            Ok(text) => serde_json::from_str(&text).unwrap_or_else(|_| {
                // Unreadable settings: keep the broken file for inspection and start from the recommended ones.
                let _ = fs::rename(&path, dir.join("settings.json.broken"));
                Value::Null
            }),
            Err(_) => Value::Null,
        };
        fill(&mut settings, &recommended);
        let icon = logo();
        let image = egui::ColorImage::from_rgba_unmultiplied([icon.width as usize, icon.height as usize], &icon.rgba);
        let options = egui::TextureOptions { mipmap_mode: Some(egui::TextureFilter::Linear), ..egui::TextureOptions::LINEAR };
        let portable = dir.join("engine").exists();
        let mut app = Self {
            dir, settings, saved: String::new(), recommended, status: None, open: false, rtx: has_rtx(), portable, logo: ctx.load_texture("logo", image, options),
            tab: "live1080", followed: String::new(), more: false, error: None, compared: Instant::now(),
            link: String::new(), link_note: "", link_sent: None,
        };
        app.read_status();
        app.set_original(false);
        app
    }

    /// The menu on the video changes the settings too.
    fn read_settings(&mut self) {
        let text = fs::read_to_string(self.dir.join("settings.json")).unwrap_or_default();
        // A half-written file fails to parse, and is read again at the next look.
        if text != self.saved && let Ok(mut new) = serde_json::from_str::<Value>(&text) {
            fill(&mut new, &self.recommended);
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

    /// Writes through a second file, so the player never reads half a file.
    fn write(&self, name: &str, text: &str) -> std::io::Result<()> {
        let (path, draft) = (self.dir.join(name), self.dir.join(format!("{name}.tmp")));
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

    fn save(&mut self) {
        let text = serde_json::to_string_pretty(&self.settings).expect("settings are plain JSON");
        self.error = self.write("settings.json", &text).err().map(|e| format!("Your change could not be saved: {e}"));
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
        } else if addon && self.write(ADDON, &link).is_err() {
            "The link could not be saved. Try again."
        } else if self.open && self.write("english-link.txt", if addon { "search" } else { &link }).is_err() {
            "The link could not be handed to Stremio. Try again."
        } else {
            self.link.clear();
            self.link_sent = self.open.then(Instant::now);
            ""
        };
    }

    fn show(&mut self, ui: &mut Ui) {
        ui.horizontal(|ui| {
            ui.add(egui::Image::new(&self.logo).fit_to_exact_size(vec2(38.0, 38.0)));
            ui.add_space(4.0);
            ui.label(text("Stremio Video", 26.0, 500.0));
            if self.open && self.status.as_ref().is_some_and(|s| s["menu"] == true) {
                ui.with_layout(Layout::right_to_left(Align::Center), |ui| ui.label(text("Press E while you watch for a menu", 13.0, 400.0).color(MUTED)));
            }
        });
        if let Some(error) = &self.error {
            ui.add_space(12.0);
            ui.label(text(error, 14.0, 500.0).color(WARNING));
        }
        ui.add_space(18.0);
        self.now_playing(ui);
        let enhanced = self.mode() != "off";
        ui.add_enabled_ui(enhanced, |ui| self.picture(ui));
        heading(ui, "Sound");
        self.sound(ui);
        ui.add_space(20.0);
        let clicked = ui.add(pill(if self.more { "Fewer options" } else { "More options" })).clicked();
        self.more ^= clicked;
        if self.more {
            ui.add_space(12.0);
            self.more_options(ui);
            if clicked {
                ui.scroll_to_cursor(Some(Align::BOTTOM));
            }
        }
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
        let enhanced = self.mode() != "off";
        card(ui, |ui| {
            row(ui, title, &summary, |ui| {
                if playing.is_some() && ui.add(pill(if original { "See enhanced" } else { "See original" })).clicked() {
                    self.set_original(!original);
                }
            });
            row(ui, "Enhance video", "A sharper and smoother picture.", |ui| {
                if let Some(on) = toggle(ui, "Enhance video", enhanced) {
                    self.set_mode(if on { "auto" } else { "off" });
                }
            });
        });
    }

    fn picture(&mut self, ui: &mut Ui) {
        ui.add_space(24.0);
        ui.horizontal(|ui| {
            ui.set_min_height(PILL);
            ui.label(text("Picture", 17.0, 600.0));
            ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                let name = PRESETS.iter().find(|(key, _)| *key == self.tab).map_or("", |(_, name)| name);
                let menu = ComboBox::from_id_salt("preset").selected_text(text(name, 14.0, 500.0)).show_ui(ui, |ui| {
                    for (key, name) in PRESETS {
                        ui.selectable_value(&mut self.tab, key, name);
                    }
                });
                ui.ctx().accesskit_node_builder(menu.response.id, |node| node.set_label("Picture settings for"));
            });
        });
        ui.add_space(4.0);
        let preset = self.preset().clone();
        let uhd = self.tab.ends_with("4k");
        let mut change = None;
        card(ui, |ui| {
            if !uhd {
                let upscaler = preset["upscaler"].as_str().unwrap_or("none");
                let help = match upscaler {
                    "fsrcnnx" => "Closest to the original. Best for good streams. (FSRCNNX)",
                    "rtx" => "Cleans up blocky, compressed streams. (RTX Video)",
                    "artcnn" => "Stronger lines for rough anime. (ArtCNN)",
                    _ => "Plain scaling to your screen.",
                };
                tall_row(ui, "Sharpen to 4K", help, |ui| {
                    let mut options = vec![("Off", "none"), ("Natural", "fsrcnnx"), ("Clean", "rtx"), ("Bold", "artcnn")];
                    options.retain(|(_, value)| self.rtx || *value != "rtx");
                    change = segments(ui, "Sharpen to 4K", upscaler, &options).map(|v| ("upscaler", json!(v)));
                });
            }
            // The portable engine is too slow for 4K.
            if !(uhd && self.portable) {
                let motion = preset["motion"].as_i64().unwrap_or(1);
                let help = match motion {
                    1 => "The original film look.",
                    2 if uhd => "48 frames per second, but with less fine 4K detail.",
                    2 => "48 frames per second.",
                    _ => "72 frames per second.",
                };
                tall_row(ui, "Smooth motion", help, |ui| {
                    // 3x is too slow in 4K, and with the portable engine.
                    let options = &[("Off", 1), ("2x", 2), ("3x", 3)][..if uhd || self.portable { 2 } else { 3 }];
                    change = change.take().or(segments(ui, "Smooth motion", motion, options).map(|v| ("motion", json!(v))));
                });
            }
            row(ui, "Smooth gradients", "Removes stripes in skies and dark scenes.", |ui| {
                change = change.take().or(toggle(ui, "Smooth gradients", preset["deband"] == true).map(|v| ("deband", json!(v))));
            });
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
        });
        if let Some((key, value)) = change {
            self.set(key, value);
        }
    }

    fn sound(&mut self, ui: &mut Ui) {
        let blocked = self.open && self.status.as_ref().is_some_and(|s| s["night_blocked"] == true);
        let night = if blocked { "Not working now. Turn off audio passthrough in Stremio." } else { "Louder speech, softer explosions." };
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
            self.switch(ui, "night", "Night mode", night);
            self.switch(ui, "surround", "Headphone surround", "Makes 5.1 film sound come from around you.");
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

    fn more_options(&mut self, ui: &mut Ui) {
        let mode = self.mode().to_owned();
        let preset = self.preset().clone();
        let name = PRESETS.iter().find(|(key, _)| *key == self.tab).map_or("", |(_, name)| name);
        card(ui, |ui| {
            if mode != "off" {
                tall_row(ui, "Type of video", "Auto recognises anime and cartoons by their genre.", |ui| {
                    if let Some(mode) = segments(ui, "Type of video", mode.as_str(), &[("Auto", "auto"), ("Anime", "anime"), ("Live action", "live")]) {
                        self.set_mode(mode);
                    }
                });
            }
            self.switch(ui, "skip", "Skip intros", "Jumps past them, with times from theintrodb.org.");
            self.switch(ui, "signs", "Subtitles for signs only", "With English audio on, if the version has them.");
            self.switch(ui, "protect", "Stutter protection", "Eases the settings when your graphics card cannot keep up.");
            let mut change = None;
            if self.rtx && !self.tab.ends_with("4k") {
                row(ui, "RTX HDR", "Turns normal video into HDR. Needs HDR on in Windows.", |ui| {
                    change = toggle(ui, "RTX HDR", preset["hdr"] == true).map(|v| ("hdr", v));
                });
            }
            if !(self.portable && self.tab.ends_with("4k")) {
                row(ui, "Scene-cut detection", "Keeps smooth motion from blending two shots together.", |ui| {
                    change = change.take().or(toggle(ui, "Scene-cut detection", preset["scene"] == true).map(|v| ("scene", v)));
                });
            }
            if let Some((key, on)) = change {
                self.set(key, json!(on));
            }
            row(ui, &format!("Reset {name}"), "Back to the recommended picture settings.", |ui| {
                if ui.add(pill("Reset")).clicked() {
                    self.set_preset(self.recommended["presets"][self.tab].clone());
                }
            });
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
        ui.ctx().request_repaint_after(Duration::from_millis(500));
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
            egui::ScrollArea::vertical().auto_shrink(false).show(ui, |ui| {
                Frame::new().inner_margin(28).show(ui, |ui| self.show(ui));
            });
        });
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

fn heading(ui: &mut Ui, title: &str) {
    ui.add_space(28.0);
    ui.label(text(title, 17.0, 600.0));
    ui.add_space(10.0);
}

fn pill(label: &str) -> Button<'_> {
    Button::new(text(label, 14.0, 500.0)).min_size(vec2(0.0, PILL))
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
    ui.label(text(help, 13.0, 400.0).color(MUTED));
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

/// A title and explanation, with a control across the full width below.
fn tall_row(ui: &mut Ui, title: &str, help: &str, control: impl FnOnce(&mut Ui)) {
    cell(ui, |ui| {
        titles(ui, title, help);
        ui.add_space(10.0);
        control(ui);
    });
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
fn segments<T: PartialEq + Copy>(ui: &mut Ui, group: &str, current: T, options: &[(&str, T)]) -> Option<T> {
    let (track, _) = ui.allocate_exact_size(vec2(ui.available_width(), PILL + 2.0), Sense::hover());
    ui.painter().rect_filled(track, track.height() / 2.0, SURFACE);
    let inner = track.shrink(4.0);
    let size: Vec2 = vec2(inner.width() / options.len() as f32, inner.height());
    let place = |index: f32| Rect::from_min_size(inner.min + vec2(size.x * index, 0.0), size);
    if let Some(index) = options.iter().position(|(_, value)| *value == current) {
        let index = ui.ctx().animate_value_with_time(ui.scope_id().with(group), index as f32, 0.18);
        ui.painter().rect_filled(place(index), size.y / 2.0, ACCENT);
    }
    let mut clicked = None;
    let enabled = ui.is_enabled();
    for (index, &(label, value)) in options.iter().enumerate() {
        let (rect, selected) = (place(index as f32), value == current);
        let response = ui.interact(rect, ui.scope_id().with((group, index)), Sense::click()).on_hover_cursor(egui::CursorIcon::PointingHand);
        // Screen readers hear "Smooth motion: Off" instead of just "Off".
        response.widget_info(|| WidgetInfo::selected(Role::RadioButton, enabled, selected, format!("{group}: {label}")));
        let color = if selected || response.hovered() { Color32::WHITE } else { MUTED };
        let galley = WidgetText::from(text(label, 14.0, 600.0)).into_galley(ui, Some(TextWrapMode::Extend), size.x, FontId::proportional(14.0));
        ui.painter().galley_with_override_text_color(rect.center() - galley.size() / 2.0, galley, color);
        focus_ring(ui, &response, size.y / 2.0);
        if response.clicked() && !selected {
            clicked = Some(value);
        }
    }
    clicked
}

fn style(ctx: &egui::Context) {
    let mut fonts = egui::FontDefinitions::default();
    fonts.font_data.insert("jakarta".into(), egui::FontData::from_static(include_bytes!("../fonts/PlusJakartaSans.ttf")).into());
    fonts.families.get_mut(&FontFamily::Proportional).expect("default family").insert(0, "jakarta".into());
    ctx.set_fonts(fonts);
    ctx.set_theme(egui::Theme::Dark);
    ctx.all_styles_mut(|style| {
        for font in style.text_styles.values_mut() {
            font.size = 14.0;
        }
        style.spacing.button_padding = vec2(18.0, 8.0);
        style.spacing.interact_size.y = PILL;
        style.spacing.combo_width = 190.0;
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
