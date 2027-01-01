use std::sync::atomic::Ordering;
use std::time::Duration;

use tauri::{App, Manager, menu::{Menu, MenuItem}, tray::TrayIconBuilder};

use crate::{Core, status::Phase};

fn label(phase: Phase) -> &'static str {
    match phase {
        Phase::Disconnected => "Core: disconnected",
        Phase::Connecting => "Core: connecting",
        Phase::Ready => "Core: connected",
        Phase::Failed => "Core: failed",
    }
}

pub fn install(app: &App) -> tauri::Result<()> {
    let show = MenuItem::with_id(app, "show", "Open settings", true, None::<&str>)?;
    let hide = MenuItem::with_id(app, "hide", "Hide settings", true, None::<&str>)?;
    let state = MenuItem::with_id(app, "state", label(Phase::Disconnected), false, None::<&str>)?;
    let start_voice = MenuItem::with_id(app, "voice", "Start local voice", false, None::<&str>)?;
    let stop_voice = MenuItem::with_id(app, "stop_voice", "Stop voice", false, None::<&str>)?;
    let ask = MenuItem::with_id(app, "ask", "Type to Airflow", false, None::<&str>)?;
    let quit = MenuItem::with_id(app, "quit", "Exit Airflow", true, None::<&str>)?;
    let menu = Menu::with_items(app, &[&show, &hide, &state, &start_voice, &ask, &stop_voice, &quit])?;
    TrayIconBuilder::with_id("airflow-tray")
        .icon(app.default_window_icon().expect("Airflow application icon").clone())
        .tooltip("Airflow")
        .menu(&menu)
        .on_menu_event(|app, event| match event.id.as_ref() {
            "show" => {
                if let Some(window) = app.get_webview_window("main") {
                    let _ = window.unminimize();
                    let _ = window.show();
                    let _ = window.set_focus();
                }
            }
            "hide" => {
                if let Some(window) = app.get_webview_window("main") {
                    let _ = window.hide();
                }
            }
            "voice" => { let _ = app.state::<Core>().start_voice(app); }
            "ask" => { let _ = app.state::<Core>().show_ask(app); }
            "stop_voice" => { let _ = app.state::<Core>().stop_voice(); }
            "quit" => {
                app.state::<Core>().closing.store(true, Ordering::Release);
                app.exit(0);
            }
            _ => {}
        })
        .build(app)?;

    let handle = app.handle().clone();
    std::thread::spawn(move || {
        let mut previous = Phase::Disconnected;
        loop {
            let core = handle.state::<Core>();
            if core.closing.load(Ordering::Acquire) {
                break;
            }
            let snapshot = core.snapshot().unwrap_or_else(|_| crate::status::Status::new(Phase::Failed));
            let phase = snapshot.phase;
            let _ = start_voice.set_enabled(phase == Phase::Ready && !snapshot.voice_active && snapshot.pending.is_none());
            let _ = stop_voice.set_enabled(phase == Phase::Ready && snapshot.voice_active);
            let _ = ask.set_enabled(phase == Phase::Ready && snapshot.voice_active
                && !core.dictation.load(Ordering::Acquire));
            if phase != previous {
                if state.set_text(label(phase)).is_err() {
                    break;
                }
                previous = phase;
            }
            std::thread::sleep(Duration::from_millis(500));
        }
    });
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn status_labels_distinguish_every_phase() {
        let labels = [Phase::Disconnected, Phase::Connecting, Phase::Ready, Phase::Failed]
            .map(label);
        assert_eq!(labels.into_iter().collect::<std::collections::HashSet<_>>().len(), 4);
    }
}
