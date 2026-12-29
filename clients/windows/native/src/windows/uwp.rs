use std::mem::size_of;
use std::path::Path;

use ::windows::core::{PCWSTR, w};
use ::windows::Win32::Foundation::HWND;
use ::windows::Win32::System::SystemInformation::GetSystemDirectoryW;
use ::windows::Win32::UI::WindowsAndMessaging::{
    FindWindowExW, GA_ROOT, GetAncestor, GetGUIThreadInfo, GetWindowThreadProcessId,
    GUITHREADINFO, IsChild, IsWindowVisible,
};

use super::focus::{Foreground, verify_native_password, window_class};
use super::security::{ForegroundProcess, foreground_process, process_image, verify_desktop, verify_process};

pub(super) const FRAME_CLASS: &str = "ApplicationFrameWindow";
const CORE_CLASS: &str = "Windows.UI.Core.CoreWindow";
const FRAME_IMAGE: &str = "ApplicationFrameHost.exe";
const ERROR: &str = "hosted CoreWindow cannot be verified";

fn is_system_frame(image: &str, system: &str) -> bool {
    Path::new(system).join(FRAME_IMAGE).to_str()
        .is_some_and(|expected| expected.eq_ignore_ascii_case(image))
}

pub(super) fn verify_frame(frame: ForegroundProcess) -> Result<(), &'static str> {
    let mut directory = [0u16; 32768];
    let length = unsafe { GetSystemDirectoryW(Some(&mut directory)) } as usize;
    if length == 0 || length >= directory.len() {
        return Err(ERROR);
    }
    let directory = String::from_utf16(&directory[..length]).map_err(|_| ERROR)?;
    if window_class(frame.hwnd)? != FRAME_CLASS || !is_system_frame(&process_image(frame.pid)?, &directory) {
        return Err("foreground frame is not the verified system ApplicationFrameHost");
    }
    Ok(())
}

fn window_process(hwnd: HWND) -> Result<ForegroundProcess, &'static str> {
    let mut pid = 0;
    let thread = unsafe { GetWindowThreadProcessId(hwnd, Some(&mut pid)) };
    if hwnd.0.is_null() || pid == 0 || thread == 0 {
        return Err(ERROR);
    }
    Ok(ForegroundProcess { hwnd, pid, thread })
}

fn core_window(frame: HWND) -> Result<ForegroundProcess, &'static str> {
    let child = unsafe { FindWindowExW(Some(frame), None, w!("Windows.UI.Core.CoreWindow"), PCWSTR::null()) }
        .map_err(|_| "foreground frame has no direct CoreWindow child")?;
    // An ambiguous frame never grants a read of either child.
    if unsafe { FindWindowExW(Some(frame), Some(child), w!("Windows.UI.Core.CoreWindow"), PCWSTR::null()) }.is_ok()
        || window_class(child)? != CORE_CLASS || unsafe { GetAncestor(child, GA_ROOT) } != frame
        || !unsafe { IsWindowVisible(child) }.as_bool()
    {
        return Err("CoreWindow child is ambiguous, invisible or detached");
    }
    window_process(child)
}

fn verify_pair(frame: ForegroundProcess, core: ForegroundProcess,
               verify: impl Fn(u32) -> Result<(), &'static str>) -> Result<(), &'static str> {
    if frame.pid == core.pid || frame.pid == 0 || core.pid == 0 || frame.hwnd == core.hwnd {
        return Err(ERROR);
    }
    verify(frame.pid)?;
    verify(core.pid)
}

pub(super) fn verify_hosted_pair(frame: ForegroundProcess) -> Result<(), &'static str> {
    hosted_pid(frame).map(|_| ())
}

pub(super) fn hosted_pid(frame: ForegroundProcess) -> Result<u32, &'static str> {
    verify_frame(frame)?;
    let core = core_window(frame.hwnd)?;
    verify_pair(frame, core, verify_process)?;
    Ok(core.pid)
}

fn native_focus(frame: ForegroundProcess, core: ForegroundProcess) -> Result<HWND, &'static str> {
    let mut info = GUITHREADINFO { cbSize: size_of::<GUITHREADINFO>() as u32, ..Default::default() };
    unsafe { GetGUIThreadInfo(0, &mut info) }.map_err(|_| ERROR)?;
    if info.hwndActive != frame.hwnd && info.hwndActive != core.hwnd {
        return Err(ERROR);
    }
    if info.hwndFocus.0.is_null() {
        // The frame may delegate native focus to the hosted thread.
        unsafe { GetGUIThreadInfo(core.thread, &mut info) }.map_err(|_| ERROR)?;
        if info.hwndActive != frame.hwnd && info.hwndActive != core.hwnd {
            return Err(ERROR);
        }
    }
    let focused = window_process(info.hwndFocus)?;
    if unsafe { GetAncestor(focused.hwnd, GA_ROOT) } != frame.hwnd
        || (focused.pid != frame.pid && focused.pid != core.pid)
        || (focused.pid == core.pid && focused.hwnd != core.hwnd
            && !unsafe { IsChild(core.hwnd, focused.hwnd) }.as_bool())
    {
        return Err(ERROR);
    }
    verify_native_password(focused.hwnd)?;
    Ok(focused.hwnd)
}

/// Only read paths may use this scope; controlled keyboard and pointer paths still use foreground().
pub(super) fn resolve(frame: ForegroundProcess) -> Result<Foreground, &'static str> {
    verify_frame(frame)?;
    let core = core_window(frame.hwnd)?;
    verify_pair(frame, core, verify_process)?;
    let focused = native_focus(frame, core)?;
    verify_desktop()?;
    if foreground_process()? != frame || core_window(frame.hwnd)? != core {
        return Err(ERROR);
    }
    Ok(Foreground { hwnd: frame.hwnd, focus: core.hwnd, root: core.hwnd,
        pid: core.pid, frame_pid: frame.pid, native_focus: focused })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;

    fn process(hwnd: usize, pid: u32) -> ForegroundProcess {
        ForegroundProcess { hwnd: HWND(hwnd as *mut _), pid, thread: pid + 1 }
    }

    #[test]
    fn frame_identity_requires_the_system_directory_not_a_basename() {
        let system = r"C:\Windows\System32";
        assert!(is_system_frame(r"c:\windows\system32\ApplicationFrameHost.exe", system));
        assert!(!is_system_frame(r"C:\Users\test\ApplicationFrameHost.exe", system));
    }

    #[test]
    fn hosted_read_requires_both_tokens_and_a_distinct_process() {
        let verified = RefCell::new(Vec::new());
        let frame = process(1, 10);
        let core = process(2, 20);
        assert!(verify_pair(frame, core, |pid| { verified.borrow_mut().push(pid); Ok(()) }).is_ok());
        assert_eq!(*verified.borrow(), vec![10, 20]);
        for denied in [10, 20] {
            assert!(verify_pair(frame, core, |pid| if pid == denied { Err("restricted") } else { Ok(()) }).is_err());
        }
        assert!(verify_pair(frame, process(2, 10), |_| panic!("same process")).is_err());
    }
}
