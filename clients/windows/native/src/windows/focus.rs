use std::mem::size_of;

use serde::Serialize;
use ::windows::Win32::Foundation::HWND;
use ::windows::Win32::System::Com::{
    CLSCTX_INPROC_SERVER, COINIT_MULTITHREADED, CoCreateInstance, CoInitializeEx,
    CoUninitialize, SAFEARRAY,
};
use ::windows::Win32::System::Ole::{
    SafeArrayDestroy, SafeArrayGetDim, SafeArrayGetElement, SafeArrayGetLBound,
    SafeArrayGetUBound, SafeArrayGetVartype,
};
use ::windows::Win32::System::Variant::{VT_BOOL, VT_I4};
use ::windows::Win32::UI::Accessibility::{
    CUIAutomation, IUIAutomation, IUIAutomationElement, UIA_IsPasswordPropertyId,
    UIA_HasKeyboardFocusPropertyId, UIA_IsEnabledPropertyId, UIA_PROPERTY_ID,
};
use ::windows::Win32::UI::WindowsAndMessaging::{
    ES_PASSWORD, GWL_STYLE, GUITHREADINFO, GetClassNameW,
    GetGUIThreadInfo, GetWindowLongW, GetWindowThreadProcessId,
};

use crate::policy::{MAX_RUNTIME_ID, Target};
use super::security::{foreground_process, verify_desktop, verify_process};

const UNVERIFIED: &str = "focused element cannot be verified";
const MAX_ANCESTORS: usize = 32;

#[derive(Serialize)]
pub(super) struct Focused {
    pub target: Target,
    pub control_type: i32,
}

#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) struct Foreground {
    pub(super) hwnd: HWND,
    focus: HWND,
    pub(super) pid: u32,
}

pub(super) struct Apartment;
impl Apartment {
    pub(super) fn enter() -> Result<Self, &'static str> {
        unsafe { CoInitializeEx(None, COINIT_MULTITHREADED).ok() }.map_err(|_| UNVERIFIED)?;
        Ok(Self)
    }
}
impl Drop for Apartment {
    fn drop(&mut self) {
        unsafe { CoUninitialize(); }
    }
}

struct RuntimeId(*mut SAFEARRAY);
impl Drop for RuntimeId {
    fn drop(&mut self) {
        unsafe { let _ = SafeArrayDestroy(self.0); }
    }
}

pub(super) fn foreground() -> Result<Foreground, &'static str> {
    verify_desktop()?;
    let process = foreground_process()?;
    let (hwnd, pid, thread) = (process.hwnd, process.pid, process.thread);
    verify_process(pid)?;

    let mut info = GUITHREADINFO { cbSize: size_of::<GUITHREADINFO>() as u32, ..Default::default() };
    unsafe { GetGUIThreadInfo(thread, &mut info) }.map_err(|_| UNVERIFIED)?;
    let mut focus_pid = 0;
    if info.hwndFocus.0.is_null() || info.hwndActive != hwnd
        || unsafe { GetWindowThreadProcessId(info.hwndFocus, Some(&mut focus_pid)) } == 0
        || focus_pid != pid
    {
        return Err(UNVERIFIED);
    }
    verify_native_password(info.hwndFocus)?;
    Ok(Foreground { hwnd, focus: info.hwndFocus, pid })
}

fn verify_native_password(hwnd: HWND) -> Result<(), &'static str> {
    let mut class = [0u16; 256];
    let count = unsafe { GetClassNameW(hwnd, &mut class) };
    if count <= 0 || count as usize >= class.len() - 1 {
        return Err(UNVERIFIED);
    }
    let class = String::from_utf16(&class[..count as usize]).map_err(|_| UNVERIFIED)?;
    let class = class.to_ascii_lowercase();
    if class == "edit" || class.starts_with("richedit") {
        let style = unsafe { GetWindowLongW(hwnd, GWL_STYLE) };
        if style == 0 || style & ES_PASSWORD != 0 {
            return Err("password or unknown native edit field");
        }
    }
    Ok(())
}

pub(super) fn automation() -> Result<IUIAutomation, &'static str> {
    unsafe { CoCreateInstance(&CUIAutomation, None, CLSCTX_INPROC_SERVER) }.map_err(|_| UNVERIFIED)
}

pub(super) fn read() -> Result<Focused, &'static str> {
    let before = foreground()?;
    let _apartment = Apartment::enter()?;
    let automation = automation()?;
    let element = unsafe { automation.GetFocusedElement() }.map_err(|_| UNVERIFIED)?;

    verify_element(&automation, &element, before)?;
    let runtime_id = runtime_id(&element)?;
    let control_type = unsafe { element.CurrentControlType() }.map_err(|_| UNVERIFIED)?.0;
    if control_type <= 0 {
        return Err(UNVERIFIED);
    }

    let current = unsafe { automation.GetFocusedElement() }.map_err(|_| UNVERIFIED)?;
    if !unsafe { automation.CompareElements(&element, &current) }.map_err(|_| UNVERIFIED)?.as_bool()
        || foreground()? != before
    {
        return Err(UNVERIFIED);
    }
    verify_element(&automation, &current, before)?;
    let final_element = unsafe { automation.GetFocusedElement() }.map_err(|_| UNVERIFIED)?;
    if !unsafe { automation.CompareElements(&element, &final_element) }.map_err(|_| UNVERIFIED)?.as_bool()
        || bool_property(&final_element, UIA_IsPasswordPropertyId)?
        || foreground()? != before
    {
        return Err(UNVERIFIED);
    }

    Ok(Focused {
        target: Target {
            hwnd: before.hwnd.0 as usize,
            focus_hwnd: before.focus.0 as usize,
            pid: before.pid,
            runtime_id,
        },
        control_type,
    })
}

fn verify_element(automation: &IUIAutomation, element: &IUIAutomationElement,
    window: Foreground) -> Result<(), &'static str>
{
    if !bool_property(element, UIA_HasKeyboardFocusPropertyId)?
        || !bool_property(element, UIA_IsEnabledPropertyId)?
    {
        return Err(UNVERIFIED);
    }

    verify_ancestry(automation, element, window)
}

pub(super) fn verify_ancestry(automation: &IUIAutomation, element: &IUIAutomationElement,
    window: Foreground) -> Result<(), &'static str>
{
    let root = unsafe { automation.ElementFromHandle(window.hwnd) }.map_err(|_| UNVERIFIED)?;
    let walker = unsafe { automation.RawViewWalker() }.map_err(|_| UNVERIFIED)?;
    let mut ancestor = element.clone();
    for _ in 0..MAX_ANCESTORS {
        let pid = unsafe { ancestor.CurrentProcessId() }.map_err(|_| UNVERIFIED)?;
        if u32::try_from(pid).ok() != Some(window.pid) {
            return Err(UNVERIFIED);
        }
        if bool_property(&ancestor, UIA_IsPasswordPropertyId)? {
            return Err("password field");
        }
        if unsafe { automation.CompareElements(&ancestor, &root) }.map_err(|_| UNVERIFIED)?.as_bool() {
            return Ok(());
        }
        ancestor = unsafe { walker.GetParentElement(&ancestor) }.map_err(|_| UNVERIFIED)?;
    }
    Err(UNVERIFIED)
}

pub(super) fn bool_property(element: &IUIAutomationElement, property: UIA_PROPERTY_ID) -> Result<bool, &'static str> {
    // Ignoring defaults is required: unsupported IsPassword must not become false.
    let value = unsafe { element.GetCurrentPropertyValueEx(property, true) }.map_err(|_| UNVERIFIED)?;
    if value.vt() != VT_BOOL {
        return Err(UNVERIFIED);
    }
    bool::try_from(&value).map_err(|_| UNVERIFIED)
}

pub(super) fn runtime_id(element: &IUIAutomationElement) -> Result<Vec<i32>, &'static str> {
    let array = unsafe { element.GetRuntimeId() }.map_err(|_| UNVERIFIED)?;
    if array.is_null() {
        return Err(UNVERIFIED);
    }
    let array = RuntimeId(array);
    if unsafe { SafeArrayGetDim(array.0) } != 1
        || unsafe { SafeArrayGetVartype(array.0) }.map_err(|_| UNVERIFIED)? != VT_I4
    {
        return Err(UNVERIFIED);
    }
    let low = unsafe { SafeArrayGetLBound(array.0, 1) }.map_err(|_| UNVERIFIED)?;
    let high = unsafe { SafeArrayGetUBound(array.0, 1) }.map_err(|_| UNVERIFIED)?;
    if high < low || i64::from(high) - i64::from(low) >= MAX_RUNTIME_ID as i64 {
        return Err(UNVERIFIED);
    }

    let mut id = Vec::new();
    for index in low..=high {
        let mut value = 0i32;
        unsafe { SafeArrayGetElement(array.0, &index, (&mut value as *mut i32).cast()) }
            .map_err(|_| UNVERIFIED)?;
        id.push(value);
    }
    Ok(id)
}

pub(super) fn verify_window(target: &Target) -> Result<(), &'static str> {
    let current = foreground()?;
    if current.hwnd.0 as usize != target.hwnd || current.focus.0 as usize != target.focus_hwnd
        || current.pid != target.pid
    {
        return Err(UNVERIFIED);
    }
    Ok(())
}
