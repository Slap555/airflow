use std::io;
use std::sync::{Arc, atomic::{AtomicBool, Ordering}, mpsc};
use std::thread::{self, JoinHandle};
use std::time::Duration;

use tauri::{AppHandle, Manager};

use crate::Core;

const HOTKEY_ID: i32 = 1;
const MOD_ALT: u32 = 0x0001;
const MOD_CONTROL: u32 = 0x0002;
const MOD_NOREPEAT: u32 = 0x4000;
const VK_SPACE: u32 = 0x20;
const WM_HOTKEY: u32 = 0x0312;
const PM_REMOVE: u32 = 0x0001;
const POLL: Duration = Duration::from_millis(30);

#[repr(C)]
#[derive(Default)]
struct Point { x: i32, y: i32 }

#[repr(C)]
#[derive(Default)]
struct Message {
    hwnd: isize,
    message: u32,
    wparam: usize,
    lparam: isize,
    time: u32,
    point: Point,
    private: u32,
}

#[link(name = "user32")]
unsafe extern "system" {
    fn RegisterHotKey(hwnd: isize, id: i32, modifiers: u32, key: u32) -> i32;
    fn UnregisterHotKey(hwnd: isize, id: i32) -> i32;
    fn PeekMessageW(message: *mut Message, hwnd: isize, first: u32, last: u32, remove: u32) -> i32;
}

pub struct Hotkey {
    stopping: Arc<AtomicBool>,
    thread: Option<JoinHandle<()>>,
}

impl Hotkey {
    pub fn install(app: AppHandle) -> io::Result<Self> {
        let stopping = Arc::new(AtomicBool::new(false));
        let worker_stop = Arc::clone(&stopping);
        let (ready, result) = mpsc::sync_channel(1);
        let thread = thread::Builder::new().name("airflow-global-hotkey".into())
            .spawn(move || run(app, worker_stop, ready))?;
        if result.recv_timeout(Duration::from_secs(2)) != Ok(true) {
            stopping.store(true, Ordering::Release);
            let _ = thread.join();
            return Err(io::Error::other("Ctrl+Alt+Space is unavailable"));
        }

        Ok(Self { stopping, thread: Some(thread) })
    }
}

impl Drop for Hotkey {
    fn drop(&mut self) {
        self.stopping.store(true, Ordering::Release);
        if let Some(thread) = self.thread.take() {
            let _ = thread.join();
        }
    }
}

fn run(app: AppHandle, stopping: Arc<AtomicBool>, ready: mpsc::SyncSender<bool>) {
    let registered = unsafe { RegisterHotKey(0, HOTKEY_ID, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_SPACE) } != 0;
    let _ = ready.send(registered);
    if !registered { return; }

    while !stopping.load(Ordering::Acquire) && !app.state::<Core>().closing.load(Ordering::Acquire) {
        let mut message = Message::default();
        while unsafe { PeekMessageW(&mut message, 0, 0, 0, PM_REMOVE) } != 0 {
            if message.message == WM_HOTKEY && message.wparam == HOTKEY_ID as usize {
                let _ = app.state::<Core>().start_voice(&app);
            }
        }
        thread::sleep(POLL);
    }
    unsafe { UnregisterHotKey(0, HOTKEY_ID); }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn hotkey_message_has_the_win32_layout_on_64_bit_windows() {
        assert_eq!(std::mem::size_of::<Message>(), 48);
    }
}
