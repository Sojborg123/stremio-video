//! The app inside Stremio: a button at the left edge of its window opens the settings there. With "Only inside Stremio" on, video.lua starts this with Stremio.
use crate::{App, json, logo};
use eframe::egui::{IconData, ViewportBuilder};
use serde_json::Value;
use std::{
    fs, mem::{size_of, zeroed}, path::{Path, PathBuf}, ptr::{null, null_mut}, sync::{atomic::{AtomicIsize, Ordering::SeqCst}, mpsc::{Sender, channel}}, thread,
    time::{Duration, Instant},
};
use windows_sys::{
    Win32::{Foundation::*, Graphics::{Dwm::*, Gdi::*}, System::Threading::*, UI::{HiDpi::*, WindowsAndMessaging::*}}, core::PCWSTR, w,
};

const BUTTON: PCWSTR = w!("StremioVideoButton");
const NAME: &str = "Stremio Video settings";
/// How wide the panel is. Like all sizes here in the units of Stremio's page, 96 per inch.
const WIDE: f32 = 520.0;
/// The window of the panel, 0 while it is closed and -1 while it opens.
static PANEL: AtomicIsize = AtomicIsize::new(0);

/// Opens the panel, if the app is inside Stremio and Stremio shows.
pub fn ring() -> bool {
    unsafe {
        let button = FindWindowW(BUTTON, null());
        button != 0 && IsWindowVisible(GetWindow(button, GW_OWNER)) != 0 && {
            AllowSetForegroundWindow(ASFW_ANY);
            PostMessageW(button, WM_APP, 0, 0) != 0
        }
    }
}

/// Ends the app inside Stremio, if there is one.
pub fn leave() {
    unsafe { PostMessageW(FindWindowW(BUTTON, null()), WM_CLOSE, 0, 0) };
}

/// Stays until Stremio closes or the setting is turned off. Says whether the settings were open then, and go on in a window of their own.
pub fn run(dir: &Path, stremio: u32) -> bool {
    if unsafe { SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2); FindWindowW(BUTTON, null()) } != 0 {
        return false;   // it is there already
    }
    let (open, opened) = channel();
    let at = dir.to_owned();
    let button = thread::spawn(move || Button::new(at, stremio, open).is_some_and(Button::stay));
    for stremio in opened {
        let _ = panel(dir, stremio);
        PANEL.store(0, SeqCst);
    }
    button.join().unwrap_or(false)
}

fn panel(dir: &Path, stremio: HWND) -> eframe::Result {
    let ((x, y, _, high), scale) = page(stremio);
    let viewport = ViewportBuilder::default().with_decorations(false).with_resizable(false).with_taskbar(false).with_icon(logo())
        .with_position([x as f32 / scale, y as f32 / scale]).with_inner_size([WIDE, high as f32 / scale]);
    eframe::run_native(NAME, eframe::NativeOptions { viewport, ..Default::default() }, Box::new(move |cc| {
        unsafe {
            let window = FindWindowW(null(), w!("Stremio Video settings"));
            // Windows keeps it on top of Stremio from now on, and hides it when Stremio is minimized.
            SetWindowLongPtrW(window, GWLP_HWNDPARENT, stremio);
            DwmSetWindowAttribute(window, DWMWA_WINDOW_CORNER_PREFERENCE as u32, (&DWMWCP_DONOTROUND as *const i32).cast(), 4);
            PANEL.store(window, SeqCst);
            follow(window, stremio);
        }
        let mut app = App::new(dir.to_owned(), &cc.egui_ctx);
        app.inside = true;
        Ok(Box::new(app))
    }))
}

/// Where Stremio's page is on the screen: left, top, width and height. And how many pixels its unit has.
fn page(stremio: HWND) -> ((i32, i32, i32, i32), f32) {
    unsafe {
        let (mut size, mut corner) = (zeroed::<RECT>(), POINT { x: 0, y: 0 });
        GetClientRect(stremio, &mut size);
        ClientToScreen(stremio, &mut corner);
        ((corner.x, corner.y, size.right, size.bottom), GetDpiForWindow(stremio).max(96) as f32 / 96.0)
    }
}

/// Puts the panel over the left part of Stremio's page.
fn follow(panel: HWND, stremio: HWND) {
    let ((x, y, wide, high), scale) = page(stremio);
    let (y, wide, high) = (y - 1, wide.min((WIDE * scale) as i32), high + 1);   // its first line stays black, so that goes above the page
    unsafe {
        let mut now = zeroed::<RECT>();
        GetWindowRect(panel, &mut now);
        if (now.left, now.top, now.right - now.left, now.bottom - now.top) != (x, y, wide, high) {
            SetWindowPos(panel, 0, x, y, wide, high, SWP_NOZORDER | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS);
        }
    }
}

/// The largest window of a program that shows and belongs to no other.
fn main_window(program: u32) -> Option<HWND> {
    unsafe extern "system" fn look(window: HWND, found: LPARAM) -> BOOL {
        unsafe {
            let (found, mut program, mut r) = (&mut *(found as *mut (u32, i64, HWND)), 0, zeroed::<RECT>());
            GetWindowThreadProcessId(window, &mut program);
            GetWindowRect(window, &mut r);
            let area = i64::from(r.right - r.left) * i64::from(r.bottom - r.top);
            if program == found.0 && area > found.1 && IsWindowVisible(window) != 0 && GetWindow(window, GW_OWNER) == 0 {
                (found.1, found.2) = (area, window);
            }
            1
        }
    }
    let mut found = (program, 0i64, 0);
    unsafe { EnumWindows(Some(look), &raw mut found as LPARAM) };
    (found.2 != 0).then_some(found.2)
}

unsafe extern "system" fn answer(window: HWND, message: u32, w: WPARAM, l: LPARAM) -> LRESULT {
    unsafe {
        if message == WM_ENDSESSION && w != 0 {   // the installer wants to replace this program, or the PC shuts down
            DestroyWindow(window);
        }
        DefWindowProcW(window, message, w, l)
    }
}

/// What it looks like: with a video open or not, under the mouse or not, and its scale.
type Look = (bool, bool, f32);

struct Button {
    dir: PathBuf,
    program: HANDLE,
    stremio: HWND,
    window: HWND,
    open: Sender<HWND>,
    logo: IconData,
    /// How visible it is, up to 255, and what was drawn last: also where.
    alpha: i32,
    drawn: Option<(i32, i32, i32, Look)>,
    /// Where the mouse was last, and when it moved over Stremio.
    mouse: (i32, i32),
    moved: Instant,
    /// When the panel was last hidden or shown together with Stremio.
    showed: Instant,
    /// When the files were read, and what they say: is the setting on, is a video open, is it paused?
    read: Option<Instant>,
    wanted: bool,
    video: bool,
    paused: bool,
}

impl Button {
    /// Waits for Stremio's window, which comes a moment after its player.
    fn new(dir: PathBuf, stremio: u32, open: Sender<HWND>) -> Option<Self> {
        unsafe {
            let program = OpenProcess(PROCESS_SYNCHRONIZE, 0, stremio);
            let owner = loop {
                if program == 0 || WaitForSingleObject(program, 250) == WAIT_OBJECT_0 {
                    return None;
                }
                if let Some(window) = main_window(stremio) {
                    break window;
                }
            };
            let class = WNDCLASSW { lpfnWndProc: Some(answer), hCursor: LoadCursorW(0, IDC_HAND), lpszClassName: BUTTON, ..zeroed() };
            RegisterClassW(&class);
            let window = CreateWindowExW(WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE, BUTTON, w!("Stremio Video"), WS_POPUP, 0, 0, 0, 0, owner, 0, 0, null());
            (window != 0).then(|| Self {
                dir, program, stremio: owner, window, open, logo: logo(), alpha: 0, drawn: None, mouse: (0, 0), moved: Instant::now(), showed: Instant::now(), read: None, wanted: true,
                video: false, paused: false,
            })
        }
    }

    fn stay(mut self) -> bool {
        while self.look() {
            unsafe {
                let mut message = zeroed::<MSG>();
                MsgWaitForMultipleObjects(0, null(), 0, if matches!(self.alpha, 0 | 255) { 50 } else { 15 }, QS_ALLINPUT);
                while PeekMessageW(&mut message, 0, 0, 0, PM_REMOVE) != 0 {
                    match message.message {
                        WM_LBUTTONUP => self.press(),
                        WM_APP => {   // the user started the program once more
                            if IsIconic(self.stremio) != 0 {
                                ShowWindowAsync(self.stremio, SW_RESTORE);
                            }
                            SetForegroundWindow(self.stremio);
                            self.press();
                        }
                        _ => { DispatchMessageW(&message); }
                    }
                }
            }
        }
        let panel = PANEL.load(SeqCst);
        // Stremio is gone, or the installer needs the place of this program. eframe ends a window only while it draws, so never a hidden one.
        if self.wanted || panel > 0 && unsafe { IsWindowVisible(panel) } == 0 {
            let _ = fs::remove_file(self.dir.join("english-link.txt"));   // it can contain an account key, see App
            std::process::exit(0);
        }
        while PANEL.load(SeqCst) != 0 {
            unsafe { PostMessageW(PANEL.load(SeqCst), WM_CLOSE, 0, 0) };
            thread::sleep(Duration::from_millis(50));
        }
        unsafe { DestroyWindow(self.window) };
        panel != 0
    }

    fn press(&mut self) {
        if PANEL.compare_exchange(0, -1, SeqCst, SeqCst).is_ok() {
            let _ = self.open.send(self.stremio);
        }
    }

    /// Follows Stremio. False once this has to end.
    fn look(&mut self) -> bool {
        if self.read.is_none_or(|at| at.elapsed() > Duration::from_millis(500)) {
            self.read = Some(Instant::now());
            let read = |name| fs::read_to_string(self.dir.join(name)).ok().and_then(|text| serde_json::from_str::<Value>(&text).ok());
            // Half-written files are read again at the next look.
            if let Some(settings) = read("settings.json") {
                self.wanted = settings["inside"] == true;
            }
            if let Some(status) = read("status.json") {
                (self.video, self.paused) = (status["playing"].is_object(), status["playing"]["paused"] == json!(true));
            }
        }
        unsafe {
            if !self.wanted || WaitForSingleObject(self.program, 0) == WAIT_OBJECT_0 || IsWindow(self.stremio) == 0 || IsWindow(self.window) == 0 {
                return false;
            }
            let shows = IsWindowVisible(self.stremio) != 0 && IsIconic(self.stremio) == 0;
            let panel = PANEL.load(SeqCst);
            if panel > 0 && shows {
                follow(panel, self.stremio);
            }
            if panel > 0 && (IsWindowVisible(panel) != 0) != shows && self.showed.elapsed() > Duration::from_millis(500) {
                self.showed = Instant::now();
                ShowWindowAsync(panel, if shows { SW_SHOWNA } else { SW_HIDE });
            }
            let ((left, top, wide, high), scale) = page(self.stremio);
            let units = |pixels: i32| pixels as f32 / scale;
            let (w, h) = size(self.video, scale);
            let (x, y) = if self.video {
                (left, top + (high - h) / 2)
            } else {
                // On a narrow page, that bar is at the bottom.
                let below = if units(wide) <= 640.0 { 112.0 } else { 16.0 };
                (left + (96.0 * scale) as i32 / 2 - w / 2, top + high - h - (below * scale) as i32)
            };
            let mut mouse = POINT { x: 0, y: 0 };
            GetCursorPos(&mut mouse);
            let over = GetAncestor(WindowFromPoint(mouse), GA_ROOT);
            if (mouse.x, mouse.y) != self.mouse && (over == self.stremio || over == self.window) {
                (self.mouse, self.moved) = ((mouse.x, mouse.y), Instant::now());
            }
            // In the player it comes and goes with Stremio's own buttons.
            let hovered = over == self.window;
            let there = shows && panel == 0 && units(wide) >= 400.0 && units(high) >= 300.0
                && (!self.video || self.paused || hovered || self.moved.elapsed() < Duration::from_secs(3));
            self.alpha = if there { (self.alpha + 51).min(255) } else { (self.alpha - 51).max(0) };
            let next = (x, y, self.alpha, (self.video, hovered, scale));
            if self.drawn != Some(next) {
                self.drawn = Some(next);
                self.draw(next);
                ShowWindow(self.window, if self.alpha > 0 { SW_SHOWNA } else { SW_HIDE });
            }
        }
        true
    }

    fn draw(&self, (x, y, alpha, look): (i32, i32, i32, Look)) {
        let ((w, h), pixels) = (size(look.0, look.2), paint(look, &self.logo));
        unsafe {
            let about = BITMAPINFO {
                bmiHeader: BITMAPINFOHEADER { biSize: size_of::<BITMAPINFOHEADER>() as u32, biWidth: w, biHeight: -h, biPlanes: 1, biBitCount: 32, ..zeroed() }, ..zeroed()
            };
            let (canvas, mut bits) = (CreateCompatibleDC(0), null_mut());
            let bitmap = CreateDIBSection(canvas, &about, DIB_RGB_COLORS, &mut bits, 0, 0);
            if bitmap != 0 {
                std::ptr::copy_nonoverlapping(pixels.as_ptr(), bits.cast(), pixels.len());
                let before = SelectObject(canvas, bitmap);
                let blend = BLENDFUNCTION { BlendOp: AC_SRC_OVER as u8, BlendFlags: 0, SourceConstantAlpha: alpha as u8, AlphaFormat: AC_SRC_ALPHA as u8 };
                UpdateLayeredWindow(self.window, 0, &POINT { x, y }, &SIZE { cx: w, cy: h }, canvas, &POINT { x: 0, y: 0 }, 0, &blend, ULW_ALPHA);
                SelectObject(canvas, before);
                DeleteObject(bitmap);
            }
            DeleteDC(canvas);
        }
    }
}

impl Drop for Button {
    fn drop(&mut self) {
        unsafe { CloseHandle(self.program) };
    }
}

/// How many pixels the button takes.
fn size(video: bool, scale: f32) -> (i32, i32) {
    let (w, h) = if video { (56.0, 200.0) } else { (76.8, 76.8) };
    ((w * scale) as i32, (h * scale) as i32)
}

/// Next to a video, it mirrors the button that Stremio has at the right edge: half an ellipse. On the other pages, it is one more icon in the bar on the left.
fn paint((video, hovered, scale): Look, logo: &IconData) -> Vec<u32> {
    let (w, h) = size(video, scale);
    let (middle, icon) = (if video { (25.0, 100.0) } else { (38.4, 38.4) }, 35.2f32);
    let mut pixels = Vec::with_capacity((w * h) as usize);
    for y in 0..h {
        for x in 0..w {
            let (u, v) = ((x as f32 + 0.5) / scale, (y as f32 + 0.5) / scale);
            // How far this spot is inside the shape, and the color there.
            let (depth, back, strength) = if video {
                let (a, b) = ((u + 4.0) / 60.0, (v - 100.0) / 100.0);
                ((1.0 - a * a - b * b) / (2.0 * (a / 60.0).hypot(b / 100.0)).max(1e-6), [15.0, 13.0, 32.0], 1.0)
            } else {
                let (a, b) = (((u - 38.4).abs() - 26.4).max(0.0), ((v - 38.4).abs() - 26.4).max(0.0));
                (12.0 - a.hypot(b), [255.0; 3], if hovered { 0.05 } else { 0.008 })   // hardly there, but without any color the mouse would go through it
            };
            let mut color = back.map(|c| c * strength).into_iter().chain([255.0 * strength]).map(|c| c * (depth * scale + 0.5).clamp(0.0, 1.0)).collect::<Vec<_>>();
            // The logo on top: the average of all its pixels that end up in this one.
            let (side, step) = (logo.width as f32, logo.width as f32 / (icon * scale));
            let (left, top) = (((u - middle.0) / icon + 0.5) * side - step / 2.0, ((v - middle.1) / icon + 0.5) * side - step / 2.0);
            let (mut sum, mut count) = ([0.0f32; 4], 0.0);
            for row in top.round() as i32..(top + step).round() as i32 {
                for column in left.round() as i32..(left + step).round() as i32 {
                    count += 1.0;
                    if (0..side as i32).contains(&row) && (0..side as i32).contains(&column) {
                        let at = (row * side as i32 + column) as usize * 4;
                        let opacity = f32::from(logo.rgba[at + 3]) / 255.0;
                        for (part, value) in sum.iter_mut().zip([0, 1, 2]) {
                            *part += f32::from(logo.rgba[at + value]) * opacity;
                        }
                        sum[3] += opacity * 255.0;
                    }
                }
            }
            let shown = if hovered { 1.0 } else { 0.7 } / f32::max(count, 1.0);
            for (below, above) in color.iter_mut().zip(sum) {
                *below = above * shown + *below * (1.0 - sum[3] * shown / 255.0);
            }
            let [r, g, b, a] = [0, 1, 2, 3].map(|i| color[i].round() as u32);
            pixels.push(a << 24 | r << 16 | g << 8 | b);
        }
    }
    pixels
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Draws the button on Stremio's background, to look at it: see the test of the same name in tests.rs.
    #[test]
    fn pictures() {
        let Ok(to) = std::env::var("SHOTS") else { return };
        for (name, look) in [("player", (true, false, 2.0)), ("player-mouse", (true, true, 2.0)), ("bar", (false, false, 2.0)), ("bar-mouse", (false, true, 2.0))] {
            let ((w, h), pixels) = (size(look.0, look.2), paint(look, &logo()));
            let over = |p: u32| [16, 8, 0].map(|at| (p >> at & 255) as u8 + (if look.0 { 90 } else { 14 } * (255 - (p >> 24)) / 255) as u8);
            let image = [format!("P6 {w} {h} 255\n").into_bytes(), pixels.into_iter().flat_map(over).collect()].concat();
            fs::write(format!("{to}/button-{name}.ppm"), image).unwrap();
        }
    }

    #[test]
    fn the_button_has_its_shapes() {
        let logo = logo();
        let alpha = |look: Look, at: (f32, f32)| {
            let ((w, _), pixels) = (size(look.0, look.2), paint(look, &logo));
            pixels[(at.1 * look.2) as usize * w as usize + (at.0 * look.2) as usize] >> 24
        };
        for scale in [1.0, 1.4, 2.0] {
            // In the player: solid at the edge of the page, nothing in the corners.
            assert_eq!([(1.0, 100.0), (50.0, 100.0), (54.0, 5.0), (54.0, 195.0)].map(|at| alpha((true, false, scale), at)), [255, 255, 0, 0]);
            // Elsewhere: hardly there around the logo, but all of it takes the mouse.
            assert!((1..5).contains(&alpha((false, false, scale), (6.0, 38.0))) && (10..20).contains(&alpha((false, true, scale), (6.0, 38.0))));
            assert!(alpha((false, true, scale), (38.0, 38.0)) == 255 && alpha((false, false, scale), (0.5, 0.5)) == 0);
        }
    }
}
