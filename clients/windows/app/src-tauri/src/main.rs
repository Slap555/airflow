#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod connection;
mod hotkey;
mod overlay;
mod preferences;
mod status;
mod tray;
mod voice;

use std::path::PathBuf;
use std::sync::{Mutex, atomic::{AtomicBool, Ordering}};

use connection::Connection;
use status::{Phase, Status};
use tauri::{AppHandle, Manager, State};

#[derive(Default)]
struct Core {
    connection: Mutex<Option<Connection>>,
    closing: AtomicBool,
    dictation: AtomicBool,
}

impl Core {
    fn snapshot(&self) -> Result<Status, &'static str> {
        let mut current = self.connection.lock().map_err(|_| "Core connection unavailable.")?;
        match current.as_mut() {
            Some(connection) => connection.snapshot(),
            None => Ok(Status::new(Phase::Disconnected)),
        }
    }

    fn clear_marks(&self) -> Result<(), &'static str> {
        let current = self.connection.lock().map_err(|_| "Core connection unavailable.")?;
        if let Some(connection) = current.as_ref() {
            connection.clear_marks()?;
        }
        Ok(())
    }

    fn start_voice(&self, app: &AppHandle) -> Result<(), &'static str> {
        let snapshot = self.snapshot()?;
        if snapshot.phase != Phase::Ready || snapshot.voice_active || snapshot.pending.is_some() {
            return Err("Wait for the core to be ready.");
        }
        let main = app.get_webview_window("main").ok_or("Settings window unavailable.")?;
        main.hide().map_err(|_| "Could not hide settings before listening.")?;
        let mut current = self.connection.lock().map_err(|_| "Core connection unavailable.")?;
        current.as_mut().ok_or("Connect the core first.")?.start_voice(self.dictation.load(Ordering::Acquire))
    }

    fn overlay_failed(&self) -> Result<(), &'static str> {
        let mut current = self.connection.lock().map_err(|_| "Core connection unavailable.")?;
        if let Some(connection) = current.as_mut() {
            connection.overlay_failed()?;
        }
        Ok(())
    }

    fn stop_voice(&self) -> Result<(), &'static str> {
        let mut current = self.connection.lock().map_err(|_| "Core connection unavailable.")?;
        current.as_mut().ok_or("Connect the core first.")?.stop_voice()
    }

    fn show_ask(&self, app: &AppHandle) -> Result<(), &'static str> {
        let status = self.snapshot()?;
        if status.phase != Phase::Ready || !status.voice_active || self.dictation.load(Ordering::Acquire) {
            return Err("Start the actions session before typing.");
        }
        let window = app.get_webview_window("ask").ok_or("Text window unavailable.")?;
        window.show().map_err(|_| "Could not show text window.")?;
        window.set_focus().map_err(|_| "Could not focus text window.")
    }

    fn submit_text(&self, app: &AppHandle, text: String) -> Result<(), &'static str> {
        if self.dictation.load(Ordering::Acquire) {
            return Err("Text questions require actions mode.");
        }
        let mut current = self.connection.lock().map_err(|_| "Core connection unavailable.")?;
        let connection = current.as_mut().ok_or("Connect the core first.")?;
        connection.validate_text(&text)?;
        let window = app.get_webview_window("ask").ok_or("Text window unavailable.")?;
        window.hide().map_err(|_| "Could not hide text window.")?;
        connection.submit_text(text)
    }

    fn close(&self) -> Result<(), &'static str> {
        let mut current = self.connection.lock().map_err(|_| "Core connection unavailable.")?;
        if let Some(mut connection) = current.take() {
            connection.shutdown();
        }
        Ok(())
    }
}

#[tauri::command]
async fn connect_core(core: State<'_, Core>) -> Result<Status, &'static str> {
    let mut current = core.connection.lock().map_err(|_| "Core connection unavailable.")?;
    if core.closing.load(Ordering::Acquire) {
        return Err("Airflow is exiting.");
    }
    if current.is_some() {
        return Err("Disconnect the previous core session first.");
    }

    let payload = configured_payload()?;
    let mut connection = Connection::launch(&payload)?;
    let status = connection.snapshot()?;
    *current = Some(connection);
    Ok(status)
}

fn configured_payload() -> Result<PathBuf, &'static str> {
    let payload = std::env::var_os("AIRFLOW_WINDOWS_PAYLOAD")
        .map(PathBuf::from)
        .ok_or("Set AIRFLOW_WINDOWS_PAYLOAD to the absolute staged payload folder.")?;
    if !payload.is_absolute() {
        return Err("AIRFLOW_WINDOWS_PAYLOAD must be an absolute path.");
    }
    payload.canonicalize().map_err(|_| "The staged payload folder is unavailable.")
}

#[tauri::command]
async fn core_status(core: State<'_, Core>) -> Result<Status, &'static str> {
    core.snapshot()
}

#[tauri::command]
async fn check_permissions(core: State<'_, Core>) -> Result<(), &'static str> {
    let mut current = core.connection.lock().map_err(|_| "Core connection unavailable.")?;
    current.as_mut().ok_or("Connect the core first.")?.check_permissions()
}

#[tauri::command]
async fn disconnect_core(core: State<'_, Core>) -> Result<(), &'static str> {
    core.close()
}


#[tauri::command]
async fn settings_set(core: State<'_, Core>, changes: serde_json::Value, consent: bool)
    -> Result<(), &'static str>
{
    let mut current = core.connection.lock().map_err(|_| "Core connection unavailable.")?;
    current.as_mut().ok_or("Connect the core first.")?.settings_set(changes, consent)
}

#[tauri::command]
async fn key_set(core: State<'_, Core>, vendor: String, value: String)
    -> Result<(), &'static str>
{
    let mut current = core.connection.lock().map_err(|_| "Core connection unavailable.")?;
    current.as_mut().ok_or("Connect the core first.")?.key_set(vendor, value)
}

#[tauri::command]
async fn models_list(core: State<'_, Core>, vendor: String, consent: bool)
    -> Result<(), &'static str>
{
    let mut current = core.connection.lock().map_err(|_| "Core connection unavailable.")?;
    current.as_mut().ok_or("Connect the core first.")?.models_list(vendor, consent)
}

#[tauri::command]
async fn start_voice_preview(app: AppHandle, core: State<'_, Core>) -> Result<(), &'static str> {
    core.start_voice(&app)
}

#[tauri::command]
async fn set_voice_mode(core: State<'_, Core>, mode: String) -> Result<(), &'static str> {
    if !matches!(mode.as_str(), "actions" | "dictation") {
        return Err("Unknown voice mode.");
    }
    if core.snapshot()?.voice_active {
        return Err("Stop listening before changing voice mode.");
    }
    core.dictation.store(mode == "dictation", Ordering::Release);
    Ok(())
}

#[tauri::command]
async fn stop_voice_preview(core: State<'_, Core>) -> Result<(), &'static str> {
    core.stop_voice()
}

#[tauri::command]
async fn show_ask(app: AppHandle, core: State<'_, Core>) -> Result<(), &'static str> {
    core.show_ask(&app)
}

#[tauri::command]
async fn submit_text(app: AppHandle, core: State<'_, Core>, text: String) -> Result<(), &'static str> {
    core.submit_text(&app, text)
}

fn main() {
    overlay::prepare_thread();
    tauri::Builder::default()
        .manage(Core::default())
        .manage(overlay::Display::default())
        .setup(|app| {
            tray::install(app)?;
            overlay::install(app);
            app.manage(hotkey::Hotkey::install(app.handle().clone())?);
            Ok(())
        })
        .on_window_event(|window, event| {
            if window.label() == "main" || window.label() == "ask" {
                if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                    api.prevent_close();
                    let _ = window.hide();
                }
            }
        })
        .invoke_handler(tauri::generate_handler![
            connect_core, core_status, check_permissions, disconnect_core,
            settings_set, key_set, models_list, start_voice_preview, stop_voice_preview, set_voice_mode,
            show_ask, submit_text,
            overlay::clear_overlay, overlay::overlay_view, overlay::preview_overlay
        ])
        .build(tauri::generate_context!())
        .expect("initialize Airflow")
        .run(|app, event| {
            if matches!(event, tauri::RunEvent::Exit) {
                let core = app.state::<Core>();
                core.closing.store(true, Ordering::Release);
                let _ = core.close();
            }
        });
}
