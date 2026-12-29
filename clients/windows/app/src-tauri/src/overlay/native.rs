use std::ffi::c_void;

use tauri::WebviewWindow;

type Handle = *mut c_void;
const PM_V2: Handle = -4isize as Handle;
const HWND_TOPMOST: Handle = -1isize as Handle;
const GWL_EXSTYLE: i32 = -20;
const WS_EX_LAYERED: isize = 0x0008_0000;
const WS_EX_TRANSPARENT: isize = 0x0000_0020;
const WS_EX_NOACTIVATE: isize = 0x0800_0000;
const REQUIRED_STYLES: isize = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE;
const WS_EX_TOOLWINDOW: isize = 0x80;
const SWP_NOACTIVATE: u32 = 0x10;
const SWP_FRAMECHANGED: u32 = 0x20;
const SWP_NOOWNERZORDER: u32 = 0x200;
const SW_SHOWNOACTIVATE: i32 = 4;
const SW_HIDE: i32 = 0;
const WDA_EXCLUDEFROMCAPTURE: u32 = 0x11;

#[repr(C)]
#[derive(Default)]
struct Rect { left: i32, top: i32, right: i32, bottom: i32 }

#[link(name = "user32")]
unsafe extern "system" {
    fn SetThreadDpiAwarenessContext(context: Handle) -> Handle;
    fn GetWindowDpiAwarenessContext(window: Handle) -> Handle;
    fn AreDpiAwarenessContextsEqual(first: Handle, second: Handle) -> i32;
    fn GetDpiForWindow(window: Handle) -> u32;
    fn GetWindowLongPtrW(window: Handle, index: i32) -> isize;
    fn SetWindowLongPtrW(window: Handle, index: i32, value: isize) -> isize;
    fn SetWindowPos(window: Handle, after: Handle, x: i32, y: i32, width: i32, height: i32, flags: u32) -> i32;
    fn GetWindowRect(window: Handle, rect: *mut Rect) -> i32;
    fn GetClientRect(window: Handle, rect: *mut Rect) -> i32;
    fn IsWindowVisible(window: Handle) -> i32;
    fn ShowWindow(window: Handle, command: i32) -> i32;
    fn SetWindowDisplayAffinity(window: Handle, affinity: u32) -> i32;
    fn GetWindowDisplayAffinity(window: Handle, affinity: *mut u32) -> i32;
}

pub fn prepare_thread() {
    // Create both Tauri windows in the Per-Monitor V2 context from the start.
    unsafe { SetThreadDpiAwarenessContext(PM_V2); }
}

#[derive(Clone, Copy, PartialEq)]
pub struct Screen {
    pub width: f64,
    pub height: f64,
    pub capture_excluded: bool,
}

pub fn place(window: &WebviewWindow) -> Result<Screen, &'static str> {
    prepare_thread();
    let handle = window.hwnd().map_err(|_| "Overlay window unavailable.")?.0;
    if unsafe { AreDpiAwarenessContextsEqual(GetWindowDpiAwarenessContext(handle), PM_V2) } == 0 {
        return Err("Overlay requires Per-Monitor V2 DPI awareness.");
    }
    let previous = unsafe { GetWindowLongPtrW(handle, GWL_EXSTYLE) };
    let styles_changed = previous & REQUIRED_STYLES != REQUIRED_STYLES;
    if styles_changed {
        window.set_ignore_cursor_events(true).map_err(|_| "Overlay click-through unavailable.")?;
    }
    let monitor = window.primary_monitor().map_err(|_| "Primary monitor unavailable.")?
        .ok_or("Primary monitor unavailable.")?;
    let size = monitor.size();
    let position = monitor.position();
    let width = i32::try_from(size.width).map_err(|_| "Invalid monitor dimensions.")?;
    let height = i32::try_from(size.height).map_err(|_| "Invalid monitor dimensions.")?;
    if width <= 0 || height <= 0 {
        return Err("Invalid monitor dimensions.");
    }

    unsafe {
        if styles_changed {
            SetWindowLongPtrW(handle, GWL_EXSTYLE, previous | REQUIRED_STYLES | WS_EX_TOOLWINDOW);
        }
        if GetWindowLongPtrW(handle, GWL_EXSTYLE) & REQUIRED_STYLES != REQUIRED_STYLES {
            return Err("Overlay window styles could not be verified.");
        }
        let matches_bounds = || {
            let mut outer = Rect::default();
            let mut client = Rect::default();
            GetWindowRect(handle, &mut outer) != 0 && GetClientRect(handle, &mut client) != 0
                && outer.left == position.x && outer.top == position.y
                && outer.right - outer.left == width && outer.bottom - outer.top == height
                && client.right == width && client.bottom == height
        };
        if (styles_changed || !matches_bounds())
            && SetWindowPos(handle, HWND_TOPMOST, position.x, position.y, width, height,
                SWP_NOACTIVATE | SWP_FRAMECHANGED | SWP_NOOWNERZORDER) == 0
        {
            return Err("Overlay placement failed.");
        }
        if !matches_bounds() {
            return Err("Overlay physical bounds could not be verified.");
        }

        let dpi = GetDpiForWindow(handle);
        if dpi == 0 {
            return Err("Overlay DPI could not be verified.");
        }
        let scale = f64::from(dpi) / 96.0;
        let mut affinity = 0;
        let capture_excluded = (GetWindowDisplayAffinity(handle, &mut affinity) != 0
            && affinity == WDA_EXCLUDEFROMCAPTURE)
            || (SetWindowDisplayAffinity(handle, WDA_EXCLUDEFROMCAPTURE) != 0
                && GetWindowDisplayAffinity(handle, &mut affinity) != 0
                && affinity == WDA_EXCLUDEFROMCAPTURE);
        Ok(Screen { width: f64::from(width) / scale, height: f64::from(height) / scale, capture_excluded })
    }
}

pub fn visibility(window: &WebviewWindow, visible: bool) -> Result<(), &'static str> {
    let handle = window.hwnd().map_err(|_| "Overlay window unavailable.")?.0;
    unsafe {
        if visible && GetWindowLongPtrW(handle, GWL_EXSTYLE) & REQUIRED_STYLES != REQUIRED_STYLES {
            ShowWindow(handle, SW_HIDE);
            return Err("Overlay click-through styles were lost.");
        }
        if (IsWindowVisible(handle) != 0) != visible {
            ShowWindow(handle, if visible { SW_SHOWNOACTIVATE } else { SW_HIDE });
        }
    }
    Ok(())
}
