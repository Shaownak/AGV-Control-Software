//! Native shell of the Fleet Control Station UI: frameless window with a native backdrop (Mica on Windows 11,
//! acrylic on Windows 10, none elsewhere), tray icon, notifications, kiosk mode.
//! All fleet logic lives in the web UI and the backend; this file only integrates with the desktop.

use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use std::sync::Mutex;

use tauri::{AppHandle, Manager, WebviewWindow};

const MAIN_WINDOW: &str = "main";
const KIOSK_FLAG: &str = "--kiosk";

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
        .invoke_handler(tauri::generate_handler![window_effect])
        .setup(|app| {
            if let Some(w) = app.get_webview_window(MAIN_WINDOW) {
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
