use std::mem::size_of;
use std::sync::Mutex;

use ::windows::Win32::UI::Input::KeyboardAndMouse::{
    GetAsyncKeyState, INPUT, INPUT_0, INPUT_KEYBOARD, KEYBDINPUT, KEYBD_EVENT_FLAGS,
    KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE, SendInput, VIRTUAL_KEY,
    VK_BACK, VK_CONTROL, VK_DELETE, VK_DOWN, VK_END, VK_HOME, VK_LEFT, VK_LWIN,
    VK_MENU, VK_RETURN, VK_RIGHT, VK_RWIN, VK_SHIFT, VK_SPACE, VK_TAB, VK_UP,
};

use crate::policy::{Batch, Key, Target, deliver};
use super::{focus, guard};

pub(super) static DELIVERY: Mutex<()> = Mutex::new(());

pub(super) fn send(target: &Target, generation: u64, batches: &[Batch]) -> Result<(), &'static str> {
    if !cfg!(feature = "desktop-input") {
        return Err("native desktop input is disabled");
    }
    let session = guard::session(generation, target)?;
    let _delivery = DELIVERY.lock().map_err(|_| "keyboard delivery unavailable")?;
    let result = deliver(target, batches, || session.armed(),
        || focus::read().map(|focused| focused.target),
        |batch| {
            require_released_modifiers()?;
            focus::verify_window(target)?;
            let events = events(batch);
            if !session.armed() {
                return Err("stop guard is not armed");
            }
            let count = unsafe { SendInput(&events, size_of::<INPUT>() as i32) };
            if count as usize != events.len() {
                return Err("keyboard input rejected or partial");
            }
            Ok(())
        });
    if result.is_err() {
        session.stop();
    }
    result
}

pub(super) fn drain() -> Result<(), &'static str> {
    let _delivery = DELIVERY.lock().map_err(|_| "keyboard delivery unavailable")?;
    Ok(())
}

pub(super) fn require_released_modifiers() -> Result<(), &'static str> {
    for key in [VK_CONTROL, VK_MENU, VK_SHIFT, VK_LWIN, VK_RWIN] {
        if unsafe { GetAsyncKeyState(i32::from(key.0)) } < 0 {
            return Err("keyboard modifier is held");
        }
    }
    Ok(())
}

fn events(batch: Batch) -> Vec<INPUT> {
    match batch {
        Batch::Key(key) => {
            let (key, flags) = virtual_key(key);
            vec![keyboard(key, 0, flags), keyboard(key, 0, flags | KEYEVENTF_KEYUP)]
        }
        Batch::Unicode(character) => {
            let mut units = [0u16; 2];
            character.encode_utf16(&mut units).iter().flat_map(|&unit| [
                keyboard(VIRTUAL_KEY(0), unit, KEYEVENTF_UNICODE),
                keyboard(VIRTUAL_KEY(0), unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP),
            ]).collect()
        }
    }
}

fn virtual_key(key: Key) -> (VIRTUAL_KEY, KEYBD_EVENT_FLAGS) {
    match key {
        Key::Enter => (VK_RETURN, KEYBD_EVENT_FLAGS(0)),
        Key::Tab => (VK_TAB, KEYBD_EVENT_FLAGS(0)),
        Key::Backspace => (VK_BACK, KEYBD_EVENT_FLAGS(0)),
        Key::Space => (VK_SPACE, KEYBD_EVENT_FLAGS(0)),
        Key::Delete => (VK_DELETE, KEYEVENTF_EXTENDEDKEY),
        Key::Left => (VK_LEFT, KEYEVENTF_EXTENDEDKEY),
        Key::Right => (VK_RIGHT, KEYEVENTF_EXTENDEDKEY),
        Key::Up => (VK_UP, KEYEVENTF_EXTENDEDKEY),
        Key::Down => (VK_DOWN, KEYEVENTF_EXTENDEDKEY),
        Key::Home => (VK_HOME, KEYEVENTF_EXTENDEDKEY),
        Key::End => (VK_END, KEYEVENTF_EXTENDEDKEY),
    }
}

fn keyboard(key: VIRTUAL_KEY, scan: u16, flags: KEYBD_EVENT_FLAGS) -> INPUT {
    INPUT {
        r#type: INPUT_KEYBOARD,
        Anonymous: INPUT_0 {
            ki: KEYBDINPUT { wVk: key, wScan: scan, dwFlags: flags, time: 0, dwExtraInfo: 0 },
        },
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sends_paired_key_events_and_complete_surrogate_pairs() {
        let key = events(Batch::Key(Key::Left));
        assert_eq!(key.len(), 2);
        let down = unsafe { key[0].Anonymous.ki };
        let up = unsafe { key[1].Anonymous.ki };
        assert_eq!(down.wVk, VK_LEFT);
        assert_eq!(down.dwFlags, KEYEVENTF_EXTENDEDKEY);
        assert_eq!(up.dwFlags, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP);

        let unicode = events(Batch::Unicode('😀'));
        assert_eq!(unicode.len(), 4);
        let scans: Vec<_> = unicode.iter().map(|event| unsafe { event.Anonymous.ki.wScan }).collect();
        assert_eq!(scans, [0xd83d, 0xd83d, 0xde00, 0xde00]);
    }
}
