use std::mem::size_of;

use ::windows::Win32::Foundation::HWND;
use ::windows::Win32::UI::WindowsAndMessaging::{
    GA_PARENT, GA_ROOT, GetAncestor, GetGUIThreadInfo, GetWindowThreadProcessId, GUITHREADINFO, IsWindowVisible,
};
use super::{focus, security, uwp};
use super::read_error::{Failure, Read};

#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) struct Scope {
    pub frame: HWND,
    pub frame_pid: u32,
    pub focus: HWND,
    pub root: HWND,
    pub pinned: bool,
}

fn native_process(hwnd: HWND) -> Read<u32> {
    let mut pid = 0;
    if hwnd.0.is_null() || unsafe { GetWindowThreadProcessId(hwnd, Some(&mut pid)) } == 0 || pid == 0 {
        return Err(Failure::new("native_window", "window_process_unknown"));
    }
    Ok(pid)
}

pub(super) fn verify_token(pid: u32, hwnd: HWND) -> Read<()> {
    security::verify_process(pid).map_err(|reason| Failure::new("token", reason).window(hwnd.0 as usize, pid))
}

pub(super) fn verify_handle(frame: HWND, mut hwnd: HWND) -> Read<()> {
    if hwnd.0.is_null() || unsafe { GetAncestor(hwnd, GA_ROOT) } != frame {
        return Err(Failure::new("native_ancestry", "window_outside_foreground"));
    }
    for _ in 0..32 {
        let pid = native_process(hwnd)?;
        verify_token(pid, hwnd)?;
        focus::verify_native_password(hwnd).map_err(|reason|
            Failure::new("native_password", reason).window(hwnd.0 as usize, pid))?;
        if hwnd == frame {
            return Ok(());
        }
        hwnd = unsafe { GetAncestor(hwnd, GA_PARENT) };
        if hwnd.0.is_null() {
            break;
        }
    }
    Err(Failure::new("native_ancestry", "window_ancestry_unverified"))
}

pub(super) fn capture() -> Read<Scope> {
    security::verify_desktop().map_err(|reason| Failure::new("desktop", reason))?;
    let frame = security::foreground_process().map_err(|reason| Failure::new("foreground", reason))?;
    verify_token(frame.pid, frame.hwnd)?;
    let class = focus::window_class(frame.hwnd).map_err(|reason| Failure::new("window_class", reason))?;
    let mut info = GUITHREADINFO { cbSize: size_of::<GUITHREADINFO>() as u32, ..Default::default() };
    unsafe { GetGUIThreadInfo(0, &mut info) }.map_err(|error| Failure::com("gui_thread", error))?;
    let has_native_focus = !info.hwndActive.0.is_null() && !info.hwndFocus.0.is_null()
        && unsafe { GetAncestor(info.hwndActive, GA_ROOT) } == frame.hwnd
        && unsafe { GetAncestor(info.hwndFocus, GA_ROOT) } == frame.hwnd;
    let (focused, root) = if class == uwp::FRAME_CLASS {
        uwp::verify_frame(frame).map_err(|reason|
            Failure::new("hosted_frame_identity", reason).window(frame.hwnd.0 as usize, frame.pid))?;
        match uwp::resolve(frame) {
            Ok(hosted) => (hosted.native_focus, hosted.root),
            // The general path still verifies every HWND and provider PID. Multiple or nested
            // hosted children are acceptable only when the real UIA chain reaches the frame.
            Err(_) if has_native_focus => (info.hwndFocus, frame.hwnd),
            Err(reason) => return Err(Failure::new("hosted_window", reason).window(frame.hwnd.0 as usize, frame.pid)),
        }
    } else if has_native_focus {
        (info.hwndFocus, frame.hwnd)
    } else {
        return Err(Failure::new("gui_thread", "native_focus_not_in_foreground").window(frame.hwnd.0 as usize, frame.pid));
    };
    verify_handle(frame.hwnd, focused)?;
    verify_handle(frame.hwnd, root)?;
    let current = security::foreground_process().map_err(|reason| Failure::new("foreground", reason))?;
    if current != frame {
        return Err(Failure::new("foreground", "foreground_changed").window(frame.hwnd.0 as usize, frame.pid));
    }
    Ok(Scope { frame: frame.hwnd, frame_pid: frame.pid, focus: focused, root, pinned: false })
}

pub(super) fn capture_pinned(frame: HWND, frame_pid: u32) -> Read<Scope> {
    security::verify_desktop().map_err(|reason| Failure::new("desktop", reason))?;
    if frame.0.is_null() || frame_pid == 0 || !unsafe { IsWindowVisible(frame) }.as_bool()
        || unsafe { GetAncestor(frame, GA_ROOT) } != frame || native_process(frame)? != frame_pid
    {
        return Err(Failure::new("pinned_window", "window_identity_changed"));
    }
    verify_handle(frame, frame)?;
    if focus::window_class(frame).map_err(|reason| Failure::new("window_class", reason))? == uwp::FRAME_CLASS {
        let hosted = security::ForegroundProcess { hwnd: frame, pid: frame_pid,
            thread: unsafe { GetWindowThreadProcessId(frame, None) } };
        uwp::verify_hosted_pair(hosted).map_err(|reason| Failure::new("hosted_window", reason))?;
    }
    Ok(Scope { frame, frame_pid, focus: frame, root: frame, pinned: true })
}

impl Scope {
    pub fn verify_current(self) -> Read<()> {
        let current = if self.pinned { capture_pinned(self.frame, self.frame_pid)? } else { capture()? };
        if current != self {
            return Err(Failure::new("foreground", "foreground_changed").window(self.frame.0 as usize, self.frame_pid));
        }
        Ok(())
    }
}
