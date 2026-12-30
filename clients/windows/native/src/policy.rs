use serde::{Deserialize, Serialize};

const STOP_WINDOW_MS: u32 = 450;
const MAX_TEXT_CHARS: usize = 256;
pub(crate) const MAX_RUNTIME_ID: usize = 64;

#[derive(Debug, Clone, PartialEq, Eq, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Target {
    pub hwnd: usize,
    pub pid: u32,
    pub focus_hwnd: usize,
    pub runtime_id: Vec<i32>,
}

#[derive(Debug, Clone, Copy, Deserialize)]
#[serde(rename_all = "snake_case")]
pub(crate) enum Key {
    Enter,
    Tab,
    Backspace,
    Delete,
    Left,
    Right,
    Up,
    Down,
    Home,
    End,
    Space,
}

#[derive(Debug, Clone, Copy)]
pub(crate) enum Batch {
    Key(Key),
    Unicode(char),
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct KeyRequest {
    pub generation: u64,
    pub target: Target,
    pub key: Key,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct TextRequest {
    pub generation: u64,
    pub target: Target,
    pub text: String,
}

pub(crate) fn text_batches(text: &str) -> Result<Vec<Batch>, &'static str> {
    let mut batches = Vec::new();
    for character in text.chars() {
        if character.is_control() || batches.len() == MAX_TEXT_CHARS {
            return Err("unsupported keyboard text");
        }
        batches.push(Batch::Unicode(character));
    }
    if batches.is_empty() {
        return Err("empty keyboard text");
    }
    Ok(batches)
}

pub(crate) fn deliver(
    target: &Target,
    batches: &[Batch],
    armed: impl Fn() -> bool,
    mut read: impl FnMut() -> Result<Target, &'static str>,
    mut send: impl FnMut(Batch) -> Result<(), &'static str>,
) -> Result<(), &'static str> {
    if target.hwnd == 0 || target.focus_hwnd == 0 || target.pid == 0 || target.runtime_id.is_empty()
        || target.runtime_id.len() > MAX_RUNTIME_ID || batches.is_empty()
    {
        return Err("invalid keyboard target");
    }

    for &batch in batches {
        if !armed() {
            return Err("stop guard is not armed");
        }
        if read()? != *target {
            return Err("keyboard target changed");
        }
        if !armed() {
            return Err("stop guard is not armed");
        }
        send(batch)?;
    }
    Ok(())
}

#[derive(Default)]
pub(crate) struct EscapeTap {
    down: bool,
    previous: Option<u32>,
}

impl EscapeTap {
    pub fn update(&mut self, down: bool, injected: bool, time_ms: u32) -> bool {
        if injected {
            return false;
        }
        if !down {
            self.down = false;
            return false;
        }
        if self.down {
            return false;
        }
        self.down = true;
        let double = self.previous.is_some_and(|previous| {
            time_ms.wrapping_sub(previous) <= STOP_WINDOW_MS
        });
        self.previous = if double { None } else { Some(time_ms) };
        double
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::Cell;

    fn target() -> Target {
        Target { hwnd: 1, pid: 2, focus_hwnd: 1, runtime_id: vec![3, 4] }
    }

    #[test]
    fn unknown_security_or_password_state_never_sends() {
        for failure in ["unknown permission", "elevated process", "password field"] {
            assert_eq!(deliver(
                &target(), &[Batch::Key(Key::Enter)], || true,
                || Err(failure), |_| panic!("unsafe send"),
            ), Err(failure));
        }
    }

    #[test]
    fn unicode_dictation_refuses_restricted_focus_and_stopped_generation() {
        let batches = text_batches("siete").unwrap();
        for reason in ["elevated process", "UIAccess process", "password_editability unknown"] {
            assert_eq!(deliver(&target(), &batches, || true, || Err(reason),
                |_| panic!("restricted text delivered")), Err(reason));
        }
        assert_eq!(deliver(&target(), &batches, || false, || Ok(target()),
            |_| panic!("stopped text delivered")), Err("stop guard is not armed"));
    }

    #[test]
    fn target_change_and_stop_during_probe_never_send() {
        let mut changed = target();
        changed.runtime_id.push(5);
        assert!(deliver(&target(), &[Batch::Key(Key::Enter)], || true,
            || Ok(changed.clone()), |_| panic!("unsafe send")).is_err());

        let armed = Cell::new(true);
        assert!(deliver(&target(), &[Batch::Key(Key::Enter)], || armed.get(),
            || { armed.set(false); Ok(target()) }, |_| panic!("unsafe send")).is_err());
    }

    #[test]
    fn partial_failure_aborts_remaining_text_without_retry() {
        let sent = Cell::new(0);
        let result = deliver(&target(), &text_batches("abc").unwrap(), || true, || Ok(target()),
            |_| { sent.set(sent.get() + 1); Err("partial input") });
        assert_eq!(result, Err("partial input"));
        assert_eq!(sent.get(), 1);
    }

    #[test]
    fn validates_entire_text_before_input_and_groups_unicode_scalars() {
        for text in ["", "hello\nthere", "a\u{0}"] {
            assert!(text_batches(text).is_err());
        }
        assert!(text_batches(&"x".repeat(257)).is_err());
        assert!(matches!(text_batches("é😀").unwrap().as_slice(),
            [Batch::Unicode('é'), Batch::Unicode('😀')]));
    }

    #[test]
    fn double_escape_ignores_auto_repeat_and_injected_events() {
        let mut taps = EscapeTap::default();
        assert!(!taps.update(true, false, 100));
        assert!(!taps.update(true, false, 120));
        assert!(!taps.update(false, true, 130));
        assert!(!taps.update(true, true, 140));
        assert!(!taps.update(false, false, 150));
        assert!(taps.update(true, false, 550));
    }

    #[test]
    fn tap_window_expires_and_handles_wrapping_clock() {
        let mut taps = EscapeTap::default();
        assert!(!taps.update(true, false, 0));
        assert!(!taps.update(false, false, 1));
        assert!(!taps.update(true, false, 451));
        let mut taps = EscapeTap::default();
        assert!(!taps.update(true, false, u32::MAX - 20));
        assert!(!taps.update(false, false, u32::MAX - 10));
        assert!(taps.update(true, false, 20));
    }
}
