//! Native shell of the Fleet Control Station UI: frameless window with a native backdrop (Mica on Windows 11,
//! acrylic on Windows 10, none elsewhere), tray icon, notifications, kiosk mode.
//! All fleet logic lives in the web UI and the backend; this file only integrates with the desktop.

use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use std::sync::Mutex;

use tauri::{AppHandle, LogicalSize, Manager, WebviewWindow};

const MAIN_WINDOW: &str = "main";
const KIOSK_FLAG: &str = "--kiosk";
/// Preferred window size (logical px) on a screen with room for it; smaller screens get a maximized window.
const PREFERRED_W: f64 = 1600.0;
const PREFERRED_H: f64 = 960.0;
/// Free space (logical px) the preferred size must leave around it, else the window is maximized.
const SCREEN_MARGIN: f64 = 48.0;
/// The window starts hidden and is shown once the page has painted (`app_ready`); this is the fallback (ms) in case
/// the page never reports, so the window can never stay invisible.
const SHOW_FALLBACK_MS: u64 = 4000;

/// Which native backdrop was applied: "mica", "acrylic" or "none" (the UI makes its background translucent only when
/// one was applied, so the window never ends up see-through).
struct WindowEffect(Mutex<&'static str>);

#[tauri::command]
fn window_effect(state: tauri::State<'_, WindowEffect>) -> &'static str {
    *state.0.lock().unwrap_or_else(|e| e.into_inner())
}

#[cfg(target_os = "windows")]
fn apply_backdrop(w: &WebviewWindow) -> &'static str {
    // Mica needs Windows 11; acrylic works on Windows 10 1809+. Dark tint matches the app's ink background.
    if window_vibrancy::apply_mica(w, Some(true)).is_ok() {
        "mica"
    } else if window_vibrancy::apply_acrylic(w, Some((7, 10, 15, 200))).is_ok() {
        "acrylic"
    } else {
        "none"
    }
}

#[cfg(not(target_os = "windows"))]
fn apply_backdrop(_w: &WebviewWindow) -> &'static str {
    "none"
}

/// Size the window for the monitor it opens on (work area, i.e. without the taskbar): the preferred size centred when
/// it fits, otherwise maximized, so the window never hangs over the screen edges (e.g. 1280x800 at 150 % scaling).
fn fit_to_monitor(w: &WebviewWindow) {
    let monitor = match w.current_monitor() {
        Ok(Some(m)) => Some(m),
        _ => w.primary_monitor().ok().flatten(),
    };
    let Some(m) = monitor else { return };
    let scale = m.scale_factor();
    let work = m.work_area();
    let (ww, wh) = (f64::from(work.size.width) / scale, f64::from(work.size.height) / scale);
    if ww < PREFERRED_W + SCREEN_MARGIN || wh < PREFERRED_H + SCREEN_MARGIN {
        let _ = w.maximize();
    } else {
        let _ = w.set_size(LogicalSize::new(PREFERRED_W, PREFERRED_H));
        let _ = w.center();
    }
}

/// The page has painted its first frame (the boot splash): show the window now, so no blank or see-through frame
/// ever appears on screen.
#[tauri::command]
fn app_ready(app: AppHandle) {
    if let Some(w) = app.get_webview_window(MAIN_WINDOW) {
        if !w.is_visible().unwrap_or(true) {
            let _ = w.show();
            let _ = w.set_focus();
        }
    }
}

fn show_main(app: &AppHandle) {
    if let Some(w) = app.get_webview_window(MAIN_WINDOW) {
        let _ = w.show();
        let _ = w.unminimize();
        let _ = w.set_focus();
    }
}

pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_notification::init())
        .manage(WindowEffect(Mutex::new("none")))
        .invoke_handler(tauri::generate_handler![window_effect, app_ready])
        .setup(|app| {
            if let Some(w) = app.get_webview_window(MAIN_WINDOW) {
                fit_to_monitor(&w);
                let handle = app.handle().clone();
                std::thread::spawn(move || {
                    std::thread::sleep(std::time::Duration::from_millis(SHOW_FALLBACK_MS));
                    app_ready(handle);
                });
                let fx = apply_backdrop(&w);
                if let Ok(mut g) = app.state::<WindowEffect>().0.lock() {
                    *g = fx;
                }
            }
            // Kiosk mode: `fcs-ui --kiosk` starts full screen (toggle in the UI with the full-screen button).
            if std::env::args().any(|a| a == KIOSK_FLAG) {
                if let Some(w) = app.get_webview_window(MAIN_WINDOW) {
                    w.set_fullscreen(true)?;
                }
            }

            let show = MenuItem::with_id(app, "show", "Show Fleet Control Station", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "Quit", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&show, &quit])?;
            let mut tray = TrayIconBuilder::with_id("fcs-tray")
                .tooltip("Fleet Control Station")
                .menu(&menu)
                .show_menu_on_left_click(false)
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "show" => show_main(app),
                    "quit" => app.exit(0),
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        show_main(tray.app_handle());
                    }
                });
            if let Some(icon) = app.default_window_icon() {
                tray = tray.icon(icon.clone());
            }
            tray.build(app)?;
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running Fleet Control Station");
}
