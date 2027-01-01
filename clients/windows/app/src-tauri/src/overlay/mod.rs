mod marks;
mod native;

use std::sync::{Mutex, atomic::{AtomicBool, AtomicU64, Ordering}};
use std::time::{Duration, Instant};

use airflow_wire::{Frame, Note, Overlay, Ring};
use serde::Serialize;
use tauri::{App, AppHandle, Manager, State};

use crate::{Core, voice::Feedback};
pub use marks::Marks;
pub use native::prepare_thread;

#[derive(Clone, Serialize)]
struct VoiceIndicator {
    feedback: Feedback,
    spanish: Option<bool>,
    dictation: bool,
}

#[derive(Clone, Default, Serialize)]
pub struct View {
    marks: Vec<marks::Mark>,
    voice: Option<VoiceIndicator>,
    capture_excluded: bool,
    error: Option<&'static str>,
}

#[derive(Default)]
pub struct Display {
    preview: Mutex<Marks>,
    view: Mutex<View>,
    queued: AtomicBool,
    revision: AtomicU64,
}

#[tauri::command]
pub fn overlay_view(display: State<'_, Display>) -> Result<View, &'static str> {
    display.view.lock().map(|view| view.clone()).map_err(|_| "Overlay unavailable.")
}

#[tauri::command]
pub fn preview_overlay(app: AppHandle, display: State<'_, Display>) -> Result<(), &'static str> {
    let now = Instant::now();
    let mut preview = Marks::default();
    preview.apply(Overlay::Ring(Ring {
        frame: Frame([80.0, 80.0, 160.0, 48.0]), label: "".into(), ms: 8000.0,
    }), now);
    preview.apply(Overlay::Note(Note {
        text: "Overlay preview. Desktop control is disabled.".into(),
        frame: Some(Frame([80.0, 80.0, 160.0, 48.0])), ms: Some(8000.0),
    }), now);
    *display.preview.lock().map_err(|_| "Overlay unavailable.")? = preview.clone();
    refresh(&app, preview.active(now), None)
}

#[tauri::command]
pub fn clear_overlay(app: AppHandle, display: State<'_, Display>, core: State<'_, Core>) -> Result<(), &'static str> {
    *display.preview.lock().map_err(|_| "Overlay unavailable.")? = Marks::default();
    core.clear_marks()?;
    display.revision.fetch_add(1, Ordering::AcqRel);
    refresh(&app, Vec::new(), None)
}

pub fn install(app: &App) {
    let handle = app.handle().clone();
    std::thread::spawn(move || loop {
        if handle.state::<Core>().closing.load(Ordering::Acquire) {
            break;
        }
        let display = handle.state::<Display>();
        if !display.queued.swap(true, Ordering::AcqRel) {
            let revision = display.revision.load(Ordering::Acquire);
            let snapshot = handle.state::<Core>().snapshot().ok();
            let voice = snapshot.as_ref().and_then(|status| {
                status.voice.is_visible(status.voice_active, Instant::now()).then(|| VoiceIndicator {
                    feedback: status.voice.clone(),
                    dictation: handle.state::<Core>().dictation.load(Ordering::Acquire),
                    spanish: status.ready.as_ref().and_then(|ready| match ready.settings.language.as_str() {
                        "es" => Some(true), "en" => Some(false), _ => None,
                    }),
                })
            });
            let active = snapshot.as_ref().is_some_and(|status| status.voice_active);
            let core_marks = snapshot.map(|status| status.marks).unwrap_or_default();
            let main = handle.clone();
            if handle.run_on_main_thread(move || {
                if !active {
                    if let Some(ask) = main.get_webview_window("ask") { let _ = ask.hide(); }
                }
                let display = main.state::<Display>();
                let mut marks = if revision == display.revision.load(Ordering::Acquire) {
                    core_marks.active(Instant::now())
                } else { Vec::new() };
                if let Ok(preview) = display.preview.lock() {
                    marks.extend(preview.active(Instant::now()));
                }
                if refresh(&main, marks, voice).is_err() {
                    let _ = main.state::<Core>().overlay_failed();
                }
                display.queued.store(false, Ordering::Release);
            }).is_err() {
                break;
            }
        }
        std::thread::sleep(Duration::from_millis(100));
    });
}

fn refresh(app: &AppHandle, marks: Vec<marks::Mark>, voice: Option<VoiceIndicator>) -> Result<(), &'static str> {
    let window = app.get_webview_window("overlay").ok_or("Overlay window unavailable.")?;
    let display = app.state::<Display>();
    let mut view = display.view.lock().map_err(|_| "Overlay unavailable.")?;
    if marks.is_empty() && voice.is_none() {
        if !view.marks.is_empty() || view.voice.is_some() || view.error.is_some() {
            native::visibility(&window, false)?;
        }
        *view = View::default();
        return Ok(());
    }
    let result = native::place(&window).and_then(|screen| {
        let had_ring = marks.iter().any(|mark| mark.shape == "box");
        let marks: Vec<_> = marks.into_iter()
            .filter_map(|mark| mark.normalize(screen.width, screen.height)).collect();
        if voice.is_some() && had_ring && !marks.iter().any(|mark| mark.shape == "box") {
            return Err("Voice preview ring is outside the verified display.");
        }
        native::visibility(&window, !marks.is_empty() || voice.is_some())?;
        Ok(View { marks, voice, capture_excluded: screen.capture_excluded, error: None })
    });
    match result {
        Ok(next) => { *view = next; Ok(()) }
        Err(error) => {
            let _ = native::visibility(&window, false);
            *view = View { error: Some(error), ..View::default() };
            Err(error)
        }
    }
}
