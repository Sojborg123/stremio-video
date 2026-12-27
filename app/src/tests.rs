use super::*;
use egui_kittest::{Harness, kittest::{By, Queryable}};

/// A folder with the given files, and the app running in it without a window.
fn start(name: &str, settings: &str, status: Option<Value>) -> (PathBuf, Harness<'static, App>) {
    let dir = std::env::temp_dir().join(format!("stremio-video-test-{name}"));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(&dir).unwrap();
    fs::write(dir.join("settings.json"), settings).unwrap();
    if let Some(status) = status {
        fs::write(dir.join("status.json"), status.to_string()).unwrap();
    }
    let at = dir.clone();
    let mut harness = Harness::builder().with_size([600.0, 1500.0]).build_eframe(move |cc| App::new(at, &cc.egui_ctx));
    harness.run();
    (dir, harness)
}

fn saved(dir: &PathBuf) -> Value {
    serde_json::from_str(&fs::read_to_string(dir.join("settings.json")).unwrap()).unwrap()
}

fn click(harness: &mut Harness<'static, App>, label: &str) {
    // The text next to a switch carries the same name as the switch.
    harness.get(By::new().label(label).predicate(|node| node.role() != egui::accesskit::Role::Label)).click();
    harness.run();
}

/// Settings as the old window wrote them, without the new keys.
const OLD: &str = r#"{ "mode": "anime", "presets": {
    "anime1080": { "upscaler": "rtx", "motion": 3, "scene": true, "deband": true, "hdr": true },
    "anime4k": { "motion": 2, "scene": true, "deband": true },
    "live1080": { "upscaler": "none", "motion": 1, "scene": true, "deband": false, "hdr": false },
    "live4k": { "motion": 1, "scene": true, "deband": false } } }"#;

fn watching(show: &str) -> Option<Value> {
    Some(json!({ "preset": "anime1080", "text": "3840x2160 at 48 fps, 0 dropped frames", "show": show }))
}

#[test]
fn old_settings_survive_and_get_new_switches() {
    let (dir, mut app) = start("old", OLD, watching("Frieren"));
    click(&mut app, "Night mode");
    let now = saved(&dir);
    let old: Value = serde_json::from_str(OLD).unwrap();
    for (name, preset) in old["presets"].as_object().unwrap() {
        assert_eq!(&now["presets"][name], preset);
    }
    assert_eq!((&now["mode"], &now["night"], &now["protect"], &now["skip"]), (&json!("anime"), &json!(true), &json!(true), &json!(true)));
    assert_eq!(now["presets"]["sd"]["upscaler"], "fsrcnnx");
}

#[test]
fn the_last_choice_wins_when_two_do_not_go_together() {
    let (dir, mut app) = start("rules", OLD, watching("Frieren"));
    let preset = |dir| saved(dir)["presets"]["anime1080"].clone();
    click(&mut app, "Sharpen to 4K: Natural");
    let now = preset(&dir);
    assert_eq!((&now["upscaler"], &now["motion"], &now["hdr"]), (&json!("fsrcnnx"), &json!(2), &json!(false)));
    click(&mut app, "Smooth motion: 3x");
    assert_eq!((&preset(&dir)["upscaler"], &preset(&dir)["motion"]), (&json!("rtx"), &json!(3)));
    click(&mut app, "Sharpen to 4K: Bold");
    click(&mut app, "More options");
    click(&mut app, "RTX HDR");
    assert_eq!((&preset(&dir)["upscaler"], &preset(&dir)["hdr"]), (&json!("rtx"), &json!(true)));
}

#[test]
fn a_show_keeps_its_own_settings_until_switched_off() {
    let (dir, mut app) = start("show", OLD, watching("Frieren"));
    click(&mut app, "Only for this show");
    click(&mut app, "Smooth motion: Off");
    click(&mut app, "Enhance video");
    let now = saved(&dir);
    assert_eq!(now["shows"]["Frieren"]["mode"], "off");
    assert_eq!(now["shows"]["Frieren"]["presets"]["anime1080"]["motion"], 1);
    assert_eq!((&now["mode"], &now["presets"]["anime1080"]["motion"]), (&json!("anime"), &json!(3)));
    click(&mut app, "Enhance video");
    click(&mut app, "Original audio for this show");
    click(&mut app, "Only for this show");
    assert_eq!(saved(&dir)["shows"], json!({ "Frieren": { "audio": "original" } }));
    // The choice of audio alone does not make the picture settings its own.
    click(&mut app, "Smooth motion: 2x");
    assert_eq!(saved(&dir)["presets"]["anime1080"]["motion"], 2);
    click(&mut app, "Original audio for this show");
    assert_eq!(saved(&dir)["shows"], json!({}));
}

#[test]
fn changes_from_the_menu_on_the_video_are_kept() {
    let (dir, mut app) = start("menu", OLD, watching("Frieren"));
    click(&mut app, "Night mode");
    let mut changed = saved(&dir);
    (changed["night"], changed["original"]) = (json!(false), json!(true));
    // Read while the menu is writing.
    fs::write(dir.join("settings.json"), &changed.to_string()[..50]).unwrap();
    app.run();
    fs::write(dir.join("settings.json"), changed.to_string()).unwrap();
    app.run();
    app.get_by_label("See enhanced");
    click(&mut app, "Headphone surround");
    let now = saved(&dir);
    assert_eq!((&now["night"], &now["original"], &now["surround"]), (&json!(false), &json!(true), &json!(true)));
}

#[test]
fn choices_a_pc_cannot_run_are_not_offered() {
    let (dir, mut app) = start("modest", OLD, watching("Frieren"));
    (app.state_mut().rtx, app.state_mut().portable) = (false, true);
    app.run();
    for gone in ["Sharpen to 4K: Clean", "Smooth motion: 3x"] {
        assert!(app.query_by_label(gone).is_none(), "{gone}");
    }
    click(&mut app, "Sharpen to 4K: Bold");
    click(&mut app, "More options");
    assert!(app.query_by_label("RTX HDR").is_none());
    assert_eq!(saved(&dir)["presets"]["anime1080"]["hdr"], false);
    app.state_mut().tab = "live4k";
    app.run();
    assert!(app.query_by_label("Smooth motion: 2x").is_none());
}

#[test]
fn installing_keeps_the_users_own_player_config() {
    let (dir, _app) = start("install", OLD, None);
    let (stremio, own) = (dir.join("Roaming/Stremio"), dir.join("my own.conf"));
    let chosen = || fs::read_to_string(stremio.join("mpv-config.txt")).ok();
    let config = || fs::read_to_string(dir.join("mpv.conf")).unwrap();
    // A Stremio that never had a config.
    connect(&dir, &stremio).unwrap();
    assert!(same_path(&chosen().unwrap(), &dir.join("mpv.conf")));
    assert!(config().contains("/video.lua\"") && config().contains("demuxer-max-bytes=1GiB\n") && !config().contains("include"));
    disconnect(&dir, &stremio).unwrap();
    assert_eq!(chosen(), None);
    // One with the user's own config, and an update on top.
    fs::write(&own, "volume=50").unwrap();
    fs::write(stremio.join("mpv-config.txt"), own.to_str().unwrap()).unwrap();
    connect(&dir, &stremio).unwrap();
    connect(&dir, &stremio).unwrap();
    assert!(config().contains(&format!("include=\"{}\"", own.display())));
    disconnect(&dir, &stremio).unwrap();
    assert_eq!(chosen().unwrap(), own.to_str().unwrap());
    // Chosen after installing: uninstalling leaves it alone.
    disconnect(&dir, &stremio).unwrap();
    assert_eq!(chosen().unwrap(), own.to_str().unwrap());
}

#[test]
fn links_are_checked_handed_over_and_never_left_behind() {
    let (dir, mut app) = start("link", OLD, watching("Frieren"));
    let inbox = dir.join("english-link.txt");
    let insert = |app: &mut Harness<'static, App>, link: &str| {
        app.state_mut().link = link.into();
        app.run();
        click(app, "Add");
    };
    insert(&mut app, "magnet:?xt=urn:btih:1");
    app.get_by_label_contains("That is a torrent link.");
    insert(&mut app, "C:/film.mkv");
    app.get_by_label_contains("That is not a video link.");
    assert!(!inbox.exists());
    insert(&mut app, "  https://host/film.mkv?key=1 \n");
    assert_eq!(fs::read_to_string(&inbox).unwrap(), "https://host/film.mkv?key=1");
    assert_eq!(app.state().link, "");
    // A player that never picks it up.
    app.state_mut().link_sent = Instant::now().checked_sub(Duration::from_secs(9));
    app.run();
    app.get_by_label_contains("Stremio did not pick up the link.");
    assert!(!inbox.exists());
}

#[test]
fn an_addon_is_remembered_until_removed() {
    let (dir, mut app) = start("addon", OLD, watching("Frieren"));
    let (saved, inbox) = (dir.join(ADDON), dir.join("english-link.txt"));
    app.get_by_label("Find it automatically");
    app.state_mut().link = " stremio://host/KEY=1|a/manifest.json ".into();
    app.run();
    click(&mut app, "Add");
    assert_eq!(fs::read_to_string(&saved).unwrap(), "https://host/KEY=1|a/manifest.json");
    // The playing video is searched for right away.
    assert_eq!((fs::read_to_string(&inbox).unwrap().as_str(), app.state().link.as_str()), ("search", ""));
    app.run();
    app.get_by_label("Automatic search");
    click(&mut app, "Remove");
    assert!(!saved.exists());
    // It can also be added while Stremio is closed, unlike a link to a video.
    let (dir, mut app) = start("addon-closed", OLD, None);
    for (link, note) in [("https://host/film.mkv", true), ("https://host/KEY/configure", false)] {
        app.state_mut().link = link.into();
        app.run();
        click(&mut app, "Add");
        assert_eq!(app.query_by_label_contains("Open Stremio first").is_some(), note);
    }
    assert_eq!(fs::read_to_string(dir.join(ADDON)).unwrap(), "https://host/KEY/manifest.json");
    assert!(!dir.join("english-link.txt").exists());
}

#[test]
fn pasting_fills_the_link_field() {
    let (_, mut app) = start("paste", OLD, watching("Frieren"));
    click(&mut app, "Paste"); // puts the cursor in the field and asks Windows for the clipboard
    app.event(egui::Event::Paste("https://host/film.mkv".into()));
    app.run();
    assert_eq!(app.state().link, "https://host/film.mkv");
}

#[test]
fn comparing_never_outlives_the_window() {
    let (dir, mut app) = start("compare", OLD, watching("Frieren"));
    click(&mut app, "See original");
    assert_eq!(saved(&dir)["original"], true);
    drop(app);
    assert_eq!(saved(&dir)["original"], false);
}

#[test]
fn broken_settings_are_kept_aside() {
    let (dir, mut app) = start("broken", "{ not json", None);
    app.get_by_label("Almost ready");
    click(&mut app, "Night mode");
    assert_eq!(saved(&dir)["presets"]["live1080"]["upscaler"], "fsrcnnx");
    assert_eq!(fs::read_to_string(dir.join("settings.json.broken")).unwrap(), "{ not json");
}

#[test]
fn reset_restores_only_the_chosen_preset() {
    let (dir, mut app) = start("reset", OLD, None);
    app.get_by_role(Role::ComboBox).click();
    app.run();
    click(&mut app, "Anime 4K");
    click(&mut app, "More options");
    click(&mut app, "Reset");
    assert_eq!((&saved(&dir)["presets"]["anime4k"]["motion"], &saved(&dir)["presets"]["anime1080"]["motion"]), (&json!(1), &json!(3)));
}

/// Draws the window to PNG files in SHOTS, to look at it without opening it.
#[test]
fn pictures() {
    let Ok(to) = std::env::var("SHOTS") else { return };
    let mut busy = watching("Frieren: Beyond Journey's End and More").unwrap();
    (busy["eased"], busy["menu"]) = (json!("lighter smooth motion, slightly softer"), json!(true));
    busy["english"] = json!("English audio not added: different cut or speed");
    let mut sintel = watching("Sintel").unwrap();   // the picture in README.md
    (sintel["english"], sintel["menu"]) = (json!("English audio and subtitles added"), json!(true));
    sintel["text"] = json!("3840x2160 at 72 fps, 0 dropped frames");
    let off = OLD.replace("\"anime\",", "\"off\",");
    for (name, settings, status, more) in [
        ("playing", OLD, Some(busy), false), ("window", OLD, Some(sintel), false), ("off", &off, watching(""), false), ("closed", OLD, None, true),
    ] {
        let (dir, mut app) = start(name, settings, status);
        if name == "closed" || name == "window" {
            fs::write(dir.join(ADDON), "https://host/manifest.json").unwrap();
            app.run();
        }
        if more {
            click(&mut app, "More options");
        } else {
            app.set_size(vec2(600.0, if name == "window" { 1290.0 } else { 1320.0 }));
            app.run();
        }
        app.render().unwrap().save(format!("{to}/{name}.png")).unwrap();
    }
}
