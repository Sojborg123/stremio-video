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
    let mut harness = Harness::builder().with_size([1000.0, 1500.0]).build_eframe(move |cc| App::new(at, &cc.egui_ctx));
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

/// After a click, what an option does stands under the title and shows under the mouse.
fn says(app: &Harness<'static, App>, text: &str) -> bool {
    app.query_all_by_label(text).next().is_some()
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
    click(&mut app, "Sound");
    click(&mut app, "Night mode");
    let now = saved(&dir);
    let old: Value = serde_json::from_str(OLD).unwrap();
    for (name, preset) in old["presets"].as_object().unwrap() {
        assert_eq!(&now["presets"][name], preset);
    }
    assert_eq!((&now["mode"], &now["night"], &now["protect"], &now["skip_intro"]), (&json!("anime"), &json!(true), &json!(true), &json!(true)));
    assert_eq!(now["presets"]["sd"]["upscaler"], "fsrcnnx");
}

#[test]
fn one_switch_for_skipping_became_two() {
    let (dir, mut app) = start("skipping", &OLD.replacen('{', r#"{ "skip": false,"#, 1), watching("Frieren"));
    click(&mut app, "Playback");
    click(&mut app, "Skip outros");
    let now = saved(&dir);
    assert_eq!((&now["skip_intro"], &now["skip_ending"], now.get("skip")), (&json!(false), &json!(true), None));
}

#[test]
fn it_can_move_into_stremio() {
    let (dir, mut app) = start("inside", OLD, None);
    click(&mut app, "Playback");
    assert!(app.query_by_label("Close settings").is_none());
    click(&mut app, "Only inside Stremio");
    assert_eq!(saved(&dir)["inside"], true);
    assert!(says(&app, "It will be there the next time you open Stremio."));
    app.state_mut().inside = true;
    app.set_size(egui::vec2(520.0, 900.0));
    app.run();
    assert!(app.query_by_label("Close settings").is_some() && !says(&app, "It will be there the next time you open Stremio."));
    click(&mut app, "Only inside Stremio");
    assert_eq!(saved(&dir)["inside"], false);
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
    click(&mut app, "RTX HDR");
    assert_eq!((&preset(&dir)["upscaler"], &preset(&dir)["hdr"]), (&json!("rtx"), &json!(true)));
}

#[test]
fn the_best_upscaler_goes_with_2x_but_not_with_3x() {
    let (dir, mut app) = start("best", OLD, watching("Frieren"));
    assert!(app.query_by_label("Sharpen to 4K: Best").is_none() && app.query_by_label("Remove noise and grain: Off").is_none());
    click(&mut app, "Settings for: Anime 4K");
    click(&mut app, "Remove noise and grain: Light");
    assert_eq!(saved(&dir)["presets"]["anime4k"]["noise"], 1);
    click(&mut app, "Remove noise and grain: Auto");
    assert_eq!(saved(&dir)["presets"]["anime4k"]["noise"], "auto");
    assert!(says(&app, "Looks at each video, and removes only what is there."));
    click(&mut app, "Settings for: Anime 1080p");
    app.state_mut().extra = true;
    app.run();
    let preset = |dir| saved(dir)["presets"]["anime1080"].clone();
    click(&mut app, "Sharpen to 4K: Best");
    let now = preset(&dir);
    assert_eq!((&now["upscaler"], &now["motion"], &now["hdr"]), (&json!("janai"), &json!(2), &json!(true)));
    click(&mut app, "Remove noise and grain: Strong");
    assert_eq!((&preset(&dir)["upscaler"], &preset(&dir)["noise"]), (&json!("janai"), &json!(2)));
    assert!(says(&app, "Removes heavy noise and grain, and a little detail with it. Next to Best and 2x, in a simpler way."));
    click(&mut app, "Smooth motion: 3x");
    assert_eq!((&preset(&dir)["upscaler"], &preset(&dir)["motion"]), (&json!("rtx"), &json!(3)));
    click(&mut app, "Sharpen to 4K: Best");
    click(&mut app, "Smooth motion: Off");
    assert_eq!((&preset(&dir)["upscaler"], &preset(&dir)["motion"]), (&json!("janai"), &json!(1)));
    assert!(says(&app, "Removes heavy noise and grain, and a little detail with it."));
    app.state_mut().tab = "live1080";
    app.run();
    assert!(app.query_by_label("Sharpen to 4K: Best").is_none());
}

#[test]
fn episodes_are_prepared_from_the_one_that_is_open() {
    let mut open = watching("Frieren").unwrap();
    open["playing"] = json!({ "title": "Frieren - Killing Magic (1x03)", "duration": 1470.5, "bytes": 1.4e9, "begun": true });
    let (dir, mut app) = start("prepare", OLD, Some(open));
    assert!(app.query_by_label("Watch later").is_none());
    // Writes down what it was asked instead of doing it.
    fs::write(dir.join("python.cmd"), "@echo off\nset all=\n:more\nset all=%all% %1\nshift /1\nif not \"%~1\"==\"\" goto more\n> \"%~dp0asked.txt\" echo%all%\n").unwrap();
    (app.state_mut().later, app.state_mut().python) = (true, dir.join("python.cmd"));
    let asked = |app: &mut Harness<'static, App>| {
        for _ in 0..100 {
            std::thread::sleep(Duration::from_millis(50));
            app.run();
            if app.state().adding.is_none() { break }
        }
        let said = fs::read_to_string(dir.join("asked.txt")).unwrap();
        said.split_once("prepare.py").unwrap().1.trim_start_matches('"').trim().to_owned()
    };
    app.run();
    click(&mut app, "Watch later");
    app.get_by_label("Your addon is missing");
    fs::write(dir.join(ADDON), "https://host/manifest.json").unwrap();
    app.run();
    click(&mut app, "Prepare");
    assert_eq!(asked(&mut app), r#"add "Frieren - Killing Magic (1x03)" 1470.5 1400000000.0 3 janai 2 0"#);
    for choice in ["How many episodes: 12", "Start with: This episode", "Sharpen to 4K: Bold", "Smooth motion: Best", "Remove noise and grain: Extreme", "Prepare"] {
        click(&mut app, choice);
    }
    assert_eq!(asked(&mut app), r#"add "Frieren - Killing Magic (1x03)" 1470.5 1400000000.0 12 artcnn best best this"#);
    assert_eq!(saved(&dir)["later"]["drawn"], json!({ "upscaler": "artcnn", "motion": "best", "noise": "best" }));   // for the next time
    for choice in ["Smooth motion: Off", "Remove noise and grain: Off"] {
        click(&mut app, choice);
    }
    app.get_by_label("Nothing to prepare");   // the player can do that alone
    fs::create_dir_all(dir.join("later")).unwrap();
    let mut list = json!({ "problem": "your addon did not answer", "episodes": [
        { "name": "tt1-1-4", "show": "Frieren", "season": 1, "episode": 4, "called": "The Land", "state": "working", "text": "Improving", "part": 0.43, "left": 5400, "done": 600, "speed": 0.9, "upscaler": "janai", "motion": "2", "noise": "0" },
        { "name": "tt1-1-5", "show": "Frieren", "season": 1, "episode": 5, "called": "Phantoms", "state": "ready", "size": 1.34e9, "upscaler": "sharp", "motion": "best", "noise": "1" },
        { "name": "tt2", "show": "Sintel", "state": "failed", "text": "no version could be downloaded" } ] });
    fs::write(dir.join("later/list.json"), list.to_string()).unwrap();
    app.run();
    for shown in ["Frieren 1x04 The Land", "Improving · 43% · 1.5 hours left · AnimeJaNai · 2x", "Frieren 1x05 Phantoms", "Ready · 1.3 GB · AnimeJaNai Sharp · GMFSS · NL4D light", "Sintel",
        "Not prepared: no version could be downloaded.", "1 to go. You can close this window and Stremio.", "your addon did not answer."] {
        app.get_by_label(shown);
    }
    list["episodes"][0]["speed"] = json!(1.8);
    list["episodes"][0]["left"] = json!(400);
    list["episodes"][1]["watched"] = json!(1.8e9);
    fs::write(dir.join("later/list.json"), list.to_string()).unwrap();
    app.run();
    app.get_by_label("Improving · 43% · 10 minutes left · you can start watching · AnimeJaNai · 2x");
    app.get_by_label("Watched · 1.3 GB · AnimeJaNai Sharp · GMFSS · NL4D light");
    click(&mut app, "Remove Sintel");
    assert_eq!(asked(&mut app), "remove tt2");
    click(&mut app, "Pause");
    assert_eq!(asked(&mut app), "pause");
    list["paused"] = json!(true);
    fs::write(dir.join("later/list.json"), list.to_string()).unwrap();
    app.run();
    click(&mut app, "Go on");
    assert_eq!(asked(&mut app), "go");
    click(&mut app, "Keep watched episodes: 3");   // deletes what is more than that right away
    assert_eq!((asked(&mut app).as_str(), &saved(&dir)["keep"]), ("watched", &json!(3)));
    click(&mut app, "More while you are away");
    click(&mut app, "Next episode early");
    assert_eq!((&saved(&dir)["away"], &saved(&dir)["early"]), (&json!(true), &json!(false)));
    assert!(app.query_by_label("More while you are away").is_none());
}

#[test]
fn films_and_live_action_get_the_choices_that_suit_them() {
    let mut open = watching("Sintel").unwrap();
    (open["preset"], open["playing"]) = (json!("live1080"), json!({ "title": "Sintel", "duration": 888.0, "bytes": 1.4e9, "drawn": false }));
    let (dir, mut app) = start("film", OLD, Some(open.clone()));
    app.state_mut().later = true;
    fs::write(dir.join(ADDON), "https://host/manifest.json").unwrap();
    app.run();
    click(&mut app, "Watch later");
    for gone in ["How many episodes: 3", "Sharpen to 4K: Best", "Smooth motion: Best", "Remove noise and grain: Extreme"] {
        assert!(app.query_by_label(gone).is_none(), "{gone}");
    }
    click(&mut app, "Sharpen to 4K: Sharp");
    assert_eq!(saved(&dir)["later"], json!({ "drawn": { "upscaler": "janai", "motion": "2", "noise": "0" }, "live": { "upscaler": "sharp", "motion": "2", "noise": "1" } }));
    app.get_by_label("Prepare");
    open["playing"]["uhd"] = json!(true);
    fs::write(dir.join("status.json"), open.to_string()).unwrap();
    app.run();
    app.get_by_label("This version is 4K or HDR already");
    assert!(app.query_by_label("Prepare").is_none());
    // With nothing open, both kinds can be set for the next time.
    open["playing"] = Value::Null;
    fs::write(dir.join("status.json"), open.to_string()).unwrap();
    app.run();
    app.get_by_label("Nothing is open");
    click(&mut app, "Choices for: Anime");
    click(&mut app, "Smooth motion: Best");
    assert_eq!(saved(&dir)["later"]["drawn"], json!({ "upscaler": "janai", "motion": "best", "noise": "0" }));
}

#[test]
fn every_option_says_what_it_does_under_the_mouse() {
    let (_, mut app) = start("tooltips", OLD, watching("Frieren"));
    // What the chosen one does stands under the title as well.
    let shown = |app: &Harness<'static, App>, help| app.query_all_by_label(help).count();
    app.get_by_label("Smooth motion: 2x").hover();
    app.run_steps(8);
    assert_eq!((shown(&app, "48 frames per second."), shown(&app, "72 frames per second.")), (1, 1));
    app.get_by_label("Smooth motion: 3x").hover();
    app.run_steps(8);
    assert_eq!((shown(&app, "48 frames per second."), shown(&app, "72 frames per second.")), (0, 2));
    click(&mut app, "Smooth motion: Off");   // without moving the mouse afterwards
    assert_eq!((shown(&app, "The original film look."), shown(&app, "72 frames per second.")), (2, 0));
}

#[test]
fn times_are_easy_to_read() {
    assert_eq!([effort("drawn", "rtx", "1", "0"), effort("drawn", "janai", "1", "2"), effort("drawn", "janai", "2", "1"), effort("live", "sharp", "1", "1"), effort("drawn", "none", "1", "best")].map(|share| (share * 100.0).round()), [0.0, 50.0, 70.0, 95.0, 312.0]);
    assert_eq!([0.5, 14.0, 52.0, 58.0, 100.0, 210.0].map(about), ["5 minutes", "15 minutes", "55 minutes", "1 hour", "1.5 hours", "3.5 hours"]);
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
    click(&mut app, "Sound");
    click(&mut app, "Original audio for this show");
    click(&mut app, "Picture");
    click(&mut app, "Only for this show");
    assert_eq!(saved(&dir)["shows"], json!({ "Frieren": { "audio": "original" } }));
    // The choice of audio alone does not make the picture settings its own.
    click(&mut app, "Smooth motion: 2x");
    assert_eq!(saved(&dir)["presets"]["anime1080"]["motion"], 2);
    click(&mut app, "Sound");
    click(&mut app, "Original audio for this show");
    assert_eq!(saved(&dir)["shows"], json!({}));
}

#[test]
fn changes_from_the_menu_on_the_video_are_kept() {
    let (dir, mut app) = start("menu", OLD, watching("Frieren"));
    click(&mut app, "Sound");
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
fn atmos_is_offered_where_its_bridge_is() {
    let (dir, mut app) = start("atmos", OLD, watching("Dune"));
    click(&mut app, "Sound");
    assert!(app.query_by_label("Dolby Atmos").is_none());
    fs::create_dir_all(dir.join("atmos")).unwrap();
    fs::write(dir.join("atmos/AtmosBridge.exe"), "").unwrap();
    app.run();
    click(&mut app, "Dolby Atmos");
    assert_eq!(saved(&dir)["atmos"], json!(true));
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
    assert!(app.query_by_label("RTX HDR").is_none());
    assert_eq!(saved(&dir)["presets"]["anime1080"]["hdr"], false);
    app.state_mut().tab = "live4k";
    app.run();
    assert!(app.query_by_label("Smooth motion: 2x").is_none());
}

#[test]
fn a_pc_gets_the_settings_that_it_can_handle() {
    let (dir, mut app) = start("pc", OLD, None);
    // Stands for the engine: it prints what is in the file that it is given.
    fs::create_dir_all(dir.join("engine")).unwrap();
    fs::copy(r"C:\Windows\System32\sort.exe", dir.join("engine/python.exe")).unwrap();
    let checked = |app: &mut Harness<'static, App>, speed: &str| {
        fs::write(dir.join("speed.py"), speed).unwrap();
        for _ in 0..200 {
            app.run();
            if !app.state().pc.is_null() { break }
            std::thread::sleep(Duration::from_millis(50));
        }
        let advice: Value = serde_json::from_str(&fs::read_to_string(dir.join("recommended.json")).unwrap()).unwrap();
        assert_eq!(advice["pc"]["speed"].as_f64(), speed.parse().ok());
        ["anime1080", "live1080", "sd"].map(|name| (advice["presets"][name]["upscaler"].as_str().unwrap().to_owned(), advice["presets"][name]["motion"].as_i64().unwrap()))
    };
    let (sharp, off) = ("fsrcnnx".to_owned(), "none".to_owned());
    app.state_mut().portable = true;
    assert_eq!(checked(&mut app, "120.5"), [(sharp.clone(), 2), (sharp.clone(), 2), (sharp.clone(), 2)]);
    app.get_by_label_contains("Sharper lines and 2x smooth motion.");
    click(&mut app, "Use");
    let now = saved(&dir);
    assert_eq!(now["presets"]["anime1080"], json!({ "upscaler": "fsrcnnx", "motion": 2, "scene": true, "deband": true, "hdr": false }));
    assert_eq!((&now["presets"]["live4k"], &now["mode"], &now["pc"]), (&json!({ "motion": 1, "scene": true, "deband": false }), &json!("anime"), &Value::Null));
    for (speed, wanted, said) in [
        ("7.7", [(sharp.clone(), 1), (sharp.clone(), 1), (sharp.clone(), 2)], "2x smooth motion only in DVD quality"),
        ("7.5", [(off.clone(), 1), (off.clone(), 1), (sharp.clone(), 1)], "Sharper lines only in DVD quality"), ("0.5", [(off.clone(), 1), (off.clone(), 1), (off.clone(), 1)], "Nothing extra"),
        ("Traceback", [(sharp.clone(), 1), (sharp.clone(), 1), (sharp.clone(), 1)], "could not be measured"),
    ] {
        app.state_mut().pc = Value::Null;   // as "Check again" does
        assert_eq!(checked(&mut app, speed), wanted, "{speed}");
        app.get_by_label_contains(said);
        app.get_by_label("Use").click();
        app.run();
    }
    app.get_by_label("Check again");
    // What is too much can still be chosen. Without any choice yet, the recommended settings count at once.
    app.state_mut().pc["speed"] = json!(3);
    click(&mut app, "Smooth motion: 2x");
    assert!(says(&app, "48 frames per second. Too much for this PC, so expect stutter."));
    fs::remove_file(dir.join("settings.json")).unwrap();
    app.state_mut().pc = Value::Null;
    checked(&mut app, "3");
    assert_eq!((&app.state().settings["presets"]["live1080"]["upscaler"], dir.join("settings.json").exists()), (&json!("none"), false));
}

#[test]
fn the_card_with_the_most_memory_counts() {
    let key = r"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}";
    let names = format!("\r\n{key}\\0000\r\n    DriverDesc    REG_SZ    Intel(R) UHD Graphics\r\n\r\n{key}\\0001\r\n    DriverDesc    REG_SZ    NVIDIA GeForce RTX 4060 Laptop GPU\r\n\r\nEnd of search: 2 match(es) found.\r\n");
    let sizes = format!("\r\n{key}\\0001\r\n    HardwareInformation.qwMemorySize    REG_QWORD    0x1ff800000\r\n\r\nEnd of search: 1 match(es) found.\r\n");
    assert_eq!(sort_cards(&names, &sizes), ["NVIDIA GeForce RTX 4060 Laptop GPU", "Intel(R) UHD Graphics"]);
    assert_eq!(sort_cards("ERROR: Access is denied.", ""), [""; 0]);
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
    assert!(config().contains("/video.lua\"") && config().contains("demuxer-max-bytes=1GiB\ntone-mapping=bt.2390\n") && !config().contains("include"));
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
    click(&mut app, "Sound");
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
    click(&mut app, "Sound");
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
    click(&mut app, "Sound");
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
    click(&mut app, "Sound");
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
    click(&mut app, "Sound");
    click(&mut app, "Night mode");
    assert_eq!(saved(&dir)["presets"]["live1080"]["upscaler"], "fsrcnnx");
    assert_eq!(fs::read_to_string(dir.join("settings.json.broken")).unwrap(), "{ not json");
}

#[test]
fn reset_restores_only_the_chosen_preset() {
    let (dir, mut app) = start("reset", OLD, None);
    click(&mut app, "Settings for: Anime 4K");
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
    let mut sintel = watching("Sintel").unwrap();
    (sintel["english"], sintel["menu"]) = (json!("English audio and subtitles added"), json!(true));
    sintel["playing"] = json!({ "title": "Sintel - The Dragon (1x01)", "duration": 1470.5, "bytes": 1.4e9, "begun": true });
    let mut film = sintel.clone();
    film["playing"] = json!({ "title": "Sintel", "duration": 7200.0, "bytes": 1.4e9, "drawn": false });
    let off = OLD.replace("\"anime\",", "\"off\",");
    let (wide, narrow) = (vec2(980.0, 780.0), vec2(520.0, 900.0));
    let keeps = OLD.replacen('{', r#"{ "away": true, "keep": 3,"#, 1);
    for (name, settings, status, page, size) in [
        ("window", OLD, Some(sintel.clone()), "Picture", vec2(980.0, 960.0)),   // docs/window.jpg: what people get with the installer
        ("weak", OLD, Some(sintel.clone()), "Picture", wide),
        ("picture", OLD, Some(sintel.clone()), "Picture", wide), ("busy", OLD, Some(busy.clone()), "Picture", wide), ("off", &off, watching(""), "Picture", wide), ("sound", OLD, Some(sintel.clone()), "Sound", wide),
        ("later", &keeps, Some(sintel.clone()), "Watch later", vec2(980.0, 1420.0)), ("film", OLD, Some(film), "Watch later", wide), ("playback", OLD, None, "Playback", wide),
        ("nothing", OLD, watching(""), "Watch later", wide), ("narrow", OLD, Some(busy), "Picture", narrow), ("narrow-later", OLD, Some(sintel.clone()), "Watch later", vec2(520.0, 1700.0)),
        ("inside", OLD, Some(sintel.clone()), "Picture", vec2(520.0, 1100.0)), ("inside-playback", OLD, Some(sintel), "Playback", vec2(520.0, 1100.0)),
    ] {
        let (dir, mut app) = start(name, settings, status);
        let state = app.state_mut();
        state.portable = matches!(name, "window" | "weak");
        (state.later, state.extra, state.inside) = (!state.portable, !state.portable, name.starts_with("inside"));
        state.pc = json!({ "card": if name == "weak" { "Intel(R) Iris(R) Xe Graphics" } else { "NVIDIA GeForce RTX 4080" }, "speed": if name == "weak" { 3.0 } else { 90.0 } });
        if name == "window" {
            for preset in ["anime1080", "live1080", "sd"] {
                state.recommended["presets"][preset]["motion"] = json!(2);
            }
            state.settings["presets"] = state.recommended["presets"].clone();
        }
        fs::write(dir.join(ADDON), "https://host/manifest.json").unwrap();
        if name.contains("later") {
            fs::create_dir_all(dir.join("later")).unwrap();
            let episode = |number: i32, called: &str, state: &str, text: &str, part: f64, how: [&str; 3]| json!({ "name": format!("tt1-1-{number}"), "show": "Sintel", "season": 1, "episode": number,
                "called": called, "state": state, "text": text, "part": part, "size": 1.34e9, "left": 1700.0, "done": 300.0, "speed": 1.8, "upscaler": how[0], "motion": how[1], "noise": how[2] });
            let mut seen = episode(1, "The Dragon", "ready", "Ready", 1.0, ["janai", "2", "2"]);
            seen["watched"] = json!(1.8e9);
            fs::write(dir.join("later/list.json"), json!({ "episodes": [seen, episode(2, "The Snow", "ready", "Ready", 1.0, ["janai", "best", "0"]), episode(3, "A Very Long Title That Does Not Fit Here At All", "working", "Making it smooth", 0.43, ["janai", "best", "best"]),
                episode(4, "The Cave", "waiting", "Waiting", 0.0, ["sharp", "2", "1"]), episode(5, "Home", "failed", "your addon has no fitting 1080p version", 0.0, ["janai", "2", "0"])] }).to_string()).unwrap();
        }
        app.set_size(size);
        app.run();
        if page != "Picture" {
            click(&mut app, page);
        }
        if name == "later" {   // what a choice does shows under the mouse
            app.get_by_label("Smooth motion: Best").hover();
            app.run_steps(8);
        }
        app.render().unwrap().save(format!("{to}/{name}.png")).unwrap();
    }
}
