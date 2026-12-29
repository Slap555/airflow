use ::windows::Win32::Foundation::{POINT, RECT};
use ::windows::Win32::Graphics::Gdi::{GetMonitorInfoW, MONITORINFO, MONITOR_DEFAULTTONULL, MonitorFromPoint};
use ::windows::Win32::UI::HiDpi::{
    AreDpiAwarenessContextsEqual, DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2, GetThreadDpiAwarenessContext,
    SetThreadDpiAwarenessContext,
};
use ::windows::Win32::UI::Shell::GetScaleFactorForMonitor;
use ::windows::Win32::UI::WindowsAndMessaging::{
    GetSystemMetrics, SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN,
};

use crate::pointer::{Geometry, Rect};
use super::focus;

const ERROR: &str = "physical monitor geometry cannot be verified";

pub(super) fn in_per_monitor_v2<T>(read: impl FnOnce() -> Result<T, &'static str>) -> Result<T, &'static str> {
    let previous = unsafe { SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2) };
    if previous.0.is_null() {
        return Err(ERROR);
    }
    let result = if unsafe {
        AreDpiAwarenessContextsEqual(GetThreadDpiAwarenessContext(), DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)
    }.as_bool() { read() } else { Err(ERROR) };
    if unsafe { SetThreadDpiAwarenessContext(previous) }.0.is_null() {
        return Err(ERROR);
    }
    result
}

fn rect(value: RECT) -> Rect {
    Rect { left: value.left, top: value.top, right: value.right, bottom: value.bottom }
}

fn virtual_desktop() -> Result<Rect, &'static str> {
    let (left, top, width, height) = unsafe {
        (GetSystemMetrics(SM_XVIRTUALSCREEN), GetSystemMetrics(SM_YVIRTUALSCREEN),
         GetSystemMetrics(SM_CXVIRTUALSCREEN), GetSystemMetrics(SM_CYVIRTUALSCREEN))
    };
    let result = Rect { left, top, right: left.checked_add(width).ok_or(ERROR)?,
                       bottom: top.checked_add(height).ok_or(ERROR)? };
    if !result.valid() {
        return Err(ERROR);
    }
    Ok(result)
}

pub(super) fn read() -> Result<Geometry, &'static str> {
    read_with(focus::read)
}

fn read_with(read_focus: impl Fn() -> Result<focus::Focused, &'static str>) -> Result<Geometry, &'static str> {
    let target = read_focus()?.target;
    let _apartment = focus::Apartment::enter()?;
    let automation = focus::automation()?;
    let element = unsafe { automation.GetFocusedElement() }.map_err(|_| ERROR)?;
    if focus::runtime_id(&element)? != target.runtime_id {
        return Err(ERROR);
    }
    let focus_physical = rect(unsafe { element.CurrentBoundingRectangle() }.map_err(|_| ERROR)?);
    if !focus_physical.valid() {
        return Err(ERROR);
    }
    let geometry = from_physical(target.clone(), focus_physical)?;
    if read_focus()?.target != target {
        return Err(ERROR);
    }
    Ok(geometry)
}

pub(super) fn from_physical(target: crate::policy::Target, focus_physical: Rect) -> Result<Geometry, &'static str> {
    if !focus_physical.valid() { return Err(ERROR); }
    let monitor = unsafe { MonitorFromPoint(POINT { x: focus_physical.left, y: focus_physical.top }, MONITOR_DEFAULTTONULL) };
    if monitor.0.is_null() {
        return Err(ERROR);
    }
    let mut info = MONITORINFO { cbSize: std::mem::size_of::<MONITORINFO>() as u32, ..Default::default() };
    if !unsafe { GetMonitorInfoW(monitor, &mut info) }.as_bool() {
        return Err(ERROR);
    }
    let monitor_physical = rect(info.rcMonitor);
    if !monitor_physical.contains(focus_physical.right - 1, focus_physical.bottom - 1) {
        return Err("focused control spans monitors or is offscreen");
    }
    let scale_percent = unsafe { GetScaleFactorForMonitor(monitor) }.map_err(|_| ERROR)?.0;
    let scale_percent = u32::try_from(scale_percent).map_err(|_| ERROR)?;
    if !(100..=500).contains(&scale_percent) {
        return Err(ERROR);
    }
    Ok(Geometry { target, monitor: monitor.0 as usize, monitor_physical,
                  virtual_physical: virtual_desktop()?, focus_physical, scale_percent })
}
