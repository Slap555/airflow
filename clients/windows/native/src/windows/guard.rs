use std::cell::RefCell;
use std::sync::{Arc, Mutex, atomic::{AtomicBool, AtomicU64, Ordering}, mpsc};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

use serde::Serialize;
use ::windows::Win32::Foundation::{HINSTANCE, HMODULE, LPARAM, LRESULT, WPARAM};
use ::windows::Win32::System::LibraryLoader::{
    GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS, GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
    GetModuleHandleExW,
};
use ::windows::Win32::UI::Input::KeyboardAndMouse::{GetAsyncKeyState, VK_ESCAPE};
use ::windows::Win32::UI::WindowsAndMessaging::{
    CallNextHookEx, DispatchMessageW, KBDLLHOOKSTRUCT, LLKHF_INJECTED,
    LLKHF_LOWER_IL_INJECTED, MSG, PM_REMOVE, PeekMessageW, SetWindowsHookExW,
    TranslateMessage, UnhookWindowsHookEx, WH_KEYBOARD_LL, WM_KEYDOWN, WM_KEYUP,
    WM_QUIT, WM_SYSKEYDOWN, WM_SYSKEYUP,
};
use ::windows::core::PCWSTR;

use crate::policy::EscapeTap;
use super::{input, security::{verify_desktop, verify_process}};
use ::windows::Win32::System::Threading::GetCurrentProcessId;

const LOOP_INTERVAL: Duration = Duration::from_millis(10);
const MAX_HEARTBEAT_AGE_MS: u64 = 250;
const START_TIMEOUT: Duration = Duration::from_secs(2);
const GUARD_ERROR: &str = "stop guard unavailable";

static WORKER: Mutex<Option<Worker>> = Mutex::new(None);
static NEXT_GENERATION: AtomicU64 = AtomicU64::new(1);

thread_local! {
    static CALLBACK: RefCell<Option<(Arc<Session>, EscapeTap)>> = const { RefCell::new(None) };
}

pub(super) struct Session {
    generation: u64,
    started: Instant,
    heartbeat: AtomicU64,
    installed: AtomicBool,
    stopped: AtomicBool,
    exit: AtomicBool,
}

impl Session {
    fn now(&self) -> u64 {
        self.started.elapsed().as_millis() as u64 + 1
    }

    fn pulse(&self) {
        self.heartbeat.store(self.now(), Ordering::Release);
    }

    fn recent(&self) -> bool {
        let last = self.heartbeat.load(Ordering::Acquire);
        last != 0 && self.now().saturating_sub(last) <= MAX_HEARTBEAT_AGE_MS
    }

    pub(super) fn stop(&self) {
        self.stopped.store(true, Ordering::Release);
    }

    pub(super) fn armed(&self) -> bool {
        if !self.installed.load(Ordering::Acquire) || !self.recent() {
            self.stop();
            return false;
        }
        !self.stopped.load(Ordering::Acquire) && !self.exit.load(Ordering::Acquire)
    }
}

struct Worker {
    session: Arc<Session>,
    thread: JoinHandle<Result<(), &'static str>>,
}

#[derive(Serialize)]
pub(super) struct Status {
    generation: Option<u64>,
    installed: bool,
    heartbeat_recent: bool,
    stopped: bool,
    armed: bool,
}

pub(super) fn status() -> Result<Status, &'static str> {
    let worker = WORKER.lock().map_err(|_| GUARD_ERROR)?;
    Ok(match worker.as_ref() {
        Some(worker) => {
            let session = &worker.session;
            let armed = session.armed();
            Status {
                generation: Some(session.generation),
                installed: session.installed.load(Ordering::Acquire),
                heartbeat_recent: session.recent(),
                stopped: session.stopped.load(Ordering::Acquire),
                armed,
            }
        }
        None => Status {
            generation: None, installed: false, heartbeat_recent: false,
            stopped: true, armed: false,
        },
    })
}

pub(super) fn start() -> Result<u64, &'static str> {
    verify_desktop()?;
    verify_process(unsafe { GetCurrentProcessId() })?;
    let mut worker = WORKER.lock().map_err(|_| GUARD_ERROR)?;
    if worker.is_some() {
        return Err("stop previous guard before starting another");
    }

    let generation = NEXT_GENERATION.fetch_update(Ordering::Relaxed, Ordering::Relaxed,
        |value| value.checked_add(1)).map_err(|_| GUARD_ERROR)?;
    let session = Arc::new(Session {
        generation, started: Instant::now(), heartbeat: AtomicU64::new(0),
        installed: AtomicBool::new(false), stopped: AtomicBool::new(false),
        exit: AtomicBool::new(false),
    });
    let (sender, receiver) = mpsc::sync_channel(1);
    let worker_session = Arc::clone(&session);
    let thread = thread::Builder::new().name("airflow-stop-hook".into())
        .spawn(move || run(worker_session, sender)).map_err(|_| GUARD_ERROR)?;
    *worker = Some(Worker { session: Arc::clone(&session), thread });

    if receiver.recv_timeout(START_TIMEOUT) != Ok(true) || !session.armed() {
        session.stop();
        session.exit.store(true, Ordering::Release);
        // Retain the worker until stop joins it, including a timed-out installation.
        return Err(GUARD_ERROR);
    }
    Ok(generation)
}

pub(super) fn stop() -> Result<(), &'static str> {
    let mut worker = WORKER.lock().map_err(|_| GUARD_ERROR)?;
    let joined = if let Some(worker) = worker.take() {
        worker.session.stop();
        worker.session.exit.store(true, Ordering::Release);
        worker.thread.join().map_err(|_| GUARD_ERROR).and_then(|result| result)
    } else {
        Ok(())
    };
    input::drain()?;
    joined
}

pub(super) fn session(generation: u64) -> Result<Arc<Session>, &'static str> {
    let worker = WORKER.lock().map_err(|_| GUARD_ERROR)?;
    let worker = worker.as_ref().ok_or(GUARD_ERROR)?;
    if worker.session.generation != generation || !worker.session.armed() {
        return Err(GUARD_ERROR);
    }
    Ok(Arc::clone(&worker.session))
}

fn run(session: Arc<Session>, ready: mpsc::SyncSender<bool>) -> Result<(), &'static str> {
    if verify_desktop().is_err() || unsafe { GetAsyncKeyState(i32::from(VK_ESCAPE.0)) } < 0 {
        let _ = ready.send(false);
        session.stop();
        return Err(GUARD_ERROR);
    }

    let mut module = HMODULE::default();
    let found = unsafe {
        GetModuleHandleExW(
            GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
            PCWSTR(callback as *const () as *const u16), &mut module,
        )
    };
    if found.is_err() || module.0.is_null() {
        let _ = ready.send(false);
        session.stop();
        return Err(GUARD_ERROR);
    }

    CALLBACK.with(|state| *state.borrow_mut() = Some((Arc::clone(&session), EscapeTap::default())));
    let hook = unsafe { SetWindowsHookExW(WH_KEYBOARD_LL, Some(callback), Some(HINSTANCE(module.0)), 0) };
    let Ok(hook) = hook else {
        let _ = ready.send(false);
        session.stop();
        return Err(GUARD_ERROR);
    };
    session.installed.store(true, Ordering::Release);
    session.pulse();
    if ready.send(true).is_ok() {
        pump(&session);
    }
    session.stop();
    session.installed.store(false, Ordering::Release);
    let unhooked = unsafe { UnhookWindowsHookEx(hook) }.map_err(|_| GUARD_ERROR);
    CALLBACK.with(|state| *state.borrow_mut() = None);
    unhooked
}

fn pump(session: &Session) {
    while !session.exit.load(Ordering::Acquire) {
        let mut message = MSG::default();
        while unsafe { PeekMessageW(&mut message, None, 0, 0, PM_REMOVE) }.as_bool() {
            if message.message == WM_QUIT || session.exit.load(Ordering::Acquire) {
                return;
            }
            unsafe {
                let _ = TranslateMessage(&message);
                DispatchMessageW(&message);
            }
        }
        if !session.recent() || verify_desktop().is_err() {
            session.stop();
            return;
        }
        session.pulse();
        thread::sleep(LOOP_INTERVAL);
    }
}

unsafe extern "system" fn callback(code: i32, wparam: WPARAM, lparam: LPARAM) -> LRESULT {
    if code == 0 && lparam.0 != 0 {
        let event = unsafe { &*(lparam.0 as *const KBDLLHOOKSTRUCT) };
        let message = wparam.0 as u32;
        if event.vkCode == u32::from(VK_ESCAPE.0) {
            let down = matches!(message, WM_KEYDOWN | WM_SYSKEYDOWN);
            let up = matches!(message, WM_KEYUP | WM_SYSKEYUP);
            let injected = event.flags.0 & (LLKHF_INJECTED.0 | LLKHF_LOWER_IL_INJECTED.0) != 0;
            if down || up {
                CALLBACK.with(|state| {
                    if let Ok(mut state) = state.try_borrow_mut()
                        && let Some((session, taps)) = state.as_mut()
                        && taps.update(down, injected, event.time)
                    {
                        session.stop();
                    }
                });
            }
        }
    }
    unsafe { CallNextHookEx(None, code, wparam, lparam) }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn missing_heartbeat_latches_stop_even_if_heartbeat_recovers() {
        let session = Session {
            generation: 1, started: Instant::now(), heartbeat: AtomicU64::new(0),
            installed: AtomicBool::new(true), stopped: AtomicBool::new(false),
            exit: AtomicBool::new(false),
        };
        assert!(!session.armed());
        session.pulse();
        assert!(!session.armed());
    }
}
