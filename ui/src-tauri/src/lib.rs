//! Native shell of the Fleet Control Station UI: window, tray icon, notifications, kiosk mode.
//! All fleet logic lives in the web UI and the backend; this file only integrates with the desktop.

use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Manager};

const MAIN_WINDOW: &str = "main";
const KIOSK_FLAG: &str = "--kiosk";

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
        .setup(|app| {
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
