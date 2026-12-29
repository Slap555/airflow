use std::cell::RefCell;
use std::sync::{Arc, atomic::Ordering, mpsc};
use std::thread;
use std::time::Duration;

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
use super::{Session, GUARD_ERROR};
use super::super::security::verify_desktop;

const LOOP_INTERVAL: Duration = Duration::from_millis(10);

thread_local! {
    static CALLBACK: RefCell<Option<(Arc<Session>, EscapeTap)>> = const { RefCell::new(None) };
}

pub(super) fn run(session: Arc<Session>, ready: mpsc::SyncSender<bool>) -> Result<(), &'static str> {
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

fn handle_escape(state: &mut (Arc<Session>, EscapeTap), event: &KBDLLHOOKSTRUCT, message: u32) {
    if event.vkCode != u32::from(VK_ESCAPE.0) {
        return;
    }
    let down = matches!(message, WM_KEYDOWN | WM_SYSKEYDOWN);
    let up = matches!(message, WM_KEYUP | WM_SYSKEYUP);
    if !down && !up {
        return;
    }
    let injected = event.flags.0 & (LLKHF_INJECTED.0 | LLKHF_LOWER_IL_INJECTED.0) != 0;
    let (session, taps) = state;
    if let Some(metrics) = &session.metrics {
        metrics.record(down, injected, event.time);
    }
    if taps.update(down, injected, event.time) {
        session.stop_from_escape();
    }
}

unsafe extern "system" fn callback(code: i32, wparam: WPARAM, lparam: LPARAM) -> LRESULT {
    if code == 0 && lparam.0 != 0 {
        let event = unsafe { &*(lparam.0 as *const KBDLLHOOKSTRUCT) };
        if event.vkCode == u32::from(VK_ESCAPE.0) {
            CALLBACK.with(|state| {
                if let Ok(mut state) = state.try_borrow_mut()
                    && let Some(state) = state.as_mut()
                {
                    handle_escape(state, event, wparam.0 as u32);
                }
            });
        }
    }
    unsafe { CallNextHookEx(None, code, wparam, lparam) }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicBool, AtomicU8, AtomicU64};
    use std::time::Instant;
    use super::super::{EscapeMetrics, RUNNING, ESCAPE_DETECTED};

    fn state() -> (Arc<Session>, EscapeTap) {
        (Arc::new(Session {
            generation: 1, test_target: None, metrics: Some(EscapeMetrics::new()),
            started: Instant::now(), heartbeat: AtomicU64::new(0),
            installed: AtomicBool::new(true), stop_reason: AtomicU8::new(RUNNING),
            exit: AtomicBool::new(false),
        }), EscapeTap::default())
    }

    fn counts(state: &(Arc<Session>, EscapeTap)) -> serde_json::Value {
        serde_json::to_value(state.0.metrics.as_ref().unwrap().snapshot().unwrap()).unwrap()
    }

    #[test]
    fn other_keys_and_unrecognized_messages_never_enter_escape_counters() {
        let mut state = state();
        let other = KBDLLHOOKSTRUCT { vkCode: 0x41, time: 10, ..Default::default() };
        handle_escape(&mut state, &other, WM_KEYDOWN);
        handle_escape(&mut state, &other, WM_KEYUP);
        let escape = KBDLLHOOKSTRUCT { vkCode: u32::from(VK_ESCAPE.0), time: 20, ..Default::default() };
        handle_escape(&mut state, &escape, WM_QUIT);
        assert_eq!(counts(&state)["events_total"], 0);
        assert_eq!(state.0.stop_reason.load(Ordering::Acquire), RUNNING);
    }

    #[test]
    fn diagnostics_count_injected_escape_without_arming_stop() {
        let mut state = state();
        let mut event = KBDLLHOOKSTRUCT {
            vkCode: u32::from(VK_ESCAPE.0), time: 100, flags: LLKHF_INJECTED, ..Default::default()
        };
        handle_escape(&mut state, &event, WM_KEYDOWN);
        handle_escape(&mut state, &event, WM_KEYUP);
        event.time = 200;
        handle_escape(&mut state, &event, WM_KEYDOWN);
        assert_eq!(counts(&state)["injected"]["distinct_down"], 2);
        assert_eq!(counts(&state)["physical"]["down"], 0);
        assert_eq!(state.0.stop_reason.load(Ordering::Acquire), RUNNING);
    }

    #[test]
    fn diagnostic_mode_preserves_the_exact_physical_escape_window() {
        for (interval, expected) in [(450, ESCAPE_DETECTED), (451, RUNNING)] {
            let mut state = state();
            let mut event = KBDLLHOOKSTRUCT {
                vkCode: u32::from(VK_ESCAPE.0), time: 100, ..Default::default()
            };
            handle_escape(&mut state, &event, WM_KEYDOWN);
            handle_escape(&mut state, &event, WM_KEYUP);
            event.time += interval;
            handle_escape(&mut state, &event, WM_KEYDOWN);
            assert_eq!(counts(&state)["physical"]["last_interval_ms"], interval);
            assert_eq!(state.0.stop_reason.load(Ordering::Acquire), expected);
        }
    }
}
