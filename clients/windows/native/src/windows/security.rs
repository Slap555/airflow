use std::mem::size_of;

use serde::Serialize;

use ::windows::Win32::Foundation::{CloseHandle, HANDLE, HWND};
use ::windows::Win32::Security::{
    GetTokenInformation, TOKEN_INFORMATION_CLASS, TOKEN_MANDATORY_LABEL, TOKEN_QUERY,
    TokenElevation, TokenIntegrityLevel, TokenUIAccess,
};
use ::windows::Win32::System::StationsAndDesktops::{
    CloseDesktop, DESKTOP_CONTROL_FLAGS, DESKTOP_READOBJECTS, GetThreadDesktop,
    GetUserObjectInformationW, HDESK, OpenInputDesktop, UOI_NAME,
};
use ::windows::Win32::System::Threading::{
    GetCurrentProcessId, GetCurrentThreadId, OpenProcess, OpenProcessToken,
    PROCESS_QUERY_LIMITED_INFORMATION, PROCESS_NAME_WIN32, QueryFullProcessImageNameW,
};

use ::windows::core::PWSTR;
use ::windows::Win32::UI::WindowsAndMessaging::{GetForegroundWindow, GetWindowThreadProcessId};

const ACCESS_DENIED: &str = "process security cannot be verified";
const FOREGROUND_DENIED: &str = "foreground process cannot be verified";
const DESKTOP_DENIED: &str = "input desktop cannot be verified";
const HIGH_INTEGRITY_RID: u32 = 0x3000;
const MANDATORY_AUTHORITY: [u8; 6] = [0, 0, 0, 0, 0, 16];

struct OwnedHandle(HANDLE);
impl Drop for OwnedHandle {
    fn drop(&mut self) {
        unsafe { let _ = CloseHandle(self.0); }
    }
}

struct InputDesktop(HDESK);
impl Drop for InputDesktop {
    fn drop(&mut self) {
        unsafe { let _ = CloseDesktop(self.0); }
    }
}

pub(super) fn verify_desktop() -> Result<(), &'static str> {
    let input = InputDesktop(unsafe {
        OpenInputDesktop(DESKTOP_CONTROL_FLAGS(0), false, DESKTOP_READOBJECTS)
    }.map_err(|_| DESKTOP_DENIED)?);
    let thread = unsafe { GetThreadDesktop(GetCurrentThreadId()) }
        .map_err(|_| DESKTOP_DENIED)?;

    if desktop_name(input.0)? != "Default" || desktop_name(thread)? != "Default" {
        return Err(DESKTOP_DENIED);
    }
    Ok(())
}

fn desktop_name(desktop: HDESK) -> Result<String, &'static str> {
    let mut name = [0u16; 256];
    let mut bytes = 0;
    unsafe {
        GetUserObjectInformationW(HANDLE(desktop.0), UOI_NAME,
            Some(name.as_mut_ptr().cast()), size_of::<[u16; 256]>() as u32, Some(&mut bytes))
    }.map_err(|_| DESKTOP_DENIED)?;
    let units = bytes as usize / size_of::<u16>();
    if bytes % 2 != 0 || units == 0 || units > name.len() || name[units - 1] != 0 {
        return Err(DESKTOP_DENIED);
    }
    String::from_utf16(&name[..units - 1]).map_err(|_| DESKTOP_DENIED)
}

#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) struct ForegroundProcess {
    pub hwnd: HWND,
    pub pid: u32,
    pub thread: u32,
}

#[derive(Serialize)]
struct ProcessSecurity {
    pid: u32,
    elevated: bool,
    ui_access: bool,
    integrity_rid: u32,
}

#[derive(Serialize)]
pub(super) struct ForegroundSecurity {
    hwnd: usize,
    caller: ProcessSecurity,
    target: ProcessSecurity,
    passes_token_check: bool,
}

pub(super) fn foreground_process() -> Result<ForegroundProcess, &'static str> {
    let hwnd = unsafe { GetForegroundWindow() };
    if hwnd.0.is_null() {
        return Err(FOREGROUND_DENIED);
    }
    let mut pid = 0;
    let thread = unsafe { GetWindowThreadProcessId(hwnd, Some(&mut pid)) };
    if thread == 0 || pid == 0 {
        return Err(FOREGROUND_DENIED);
    }
    Ok(ForegroundProcess { hwnd, pid, thread })
}

pub(super) fn read_foreground_security() -> Result<ForegroundSecurity, &'static str> {
    verify_desktop()?;
    let before = foreground_process()?;
    let caller = read_process_security(unsafe { GetCurrentProcessId() })?;
    let target = read_process_security(before.pid)?;
    let passes_token_check = verify_tokens(&caller, &target).is_ok();

    verify_desktop()?;
    if foreground_process()? != before {
        return Err(FOREGROUND_DENIED);
    }
    Ok(ForegroundSecurity {
        hwnd: before.hwnd.0 as usize, caller, target, passes_token_check,
    })
}

pub(super) fn verify_process(pid: u32) -> Result<(), &'static str> {
    let caller = read_process_security(unsafe { GetCurrentProcessId() }).map_err(|_| "caller_token_unknown")?;
    let target = read_process_security(pid).map_err(|_| "target_token_unknown")?;
    verify_tokens(&caller, &target)
}

pub(super) fn verify_test_process(pid: u32) -> Result<(), &'static str> {
    verify_process(pid)?;
    let path = process_image(pid)?;
    if !std::path::Path::new(&path).file_name().and_then(|name| name.to_str())
        .is_some_and(|name| name.eq_ignore_ascii_case("notepad.exe"))
    {
        return Err("controlled test input is restricted to Notepad");
    }
    Ok(())
}

pub(super) fn process_image(pid: u32) -> Result<String, &'static str> {
    let process = OwnedHandle(unsafe { OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid) }
        .map_err(|_| ACCESS_DENIED)?);
    let mut path = [0u16; 32768];
    let mut length = path.len() as u32;
    unsafe { QueryFullProcessImageNameW(process.0, PROCESS_NAME_WIN32, PWSTR(path.as_mut_ptr()), &mut length) }
        .map_err(|_| ACCESS_DENIED)?;
    if length == 0 || length as usize >= path.len() {
        return Err(ACCESS_DENIED);
    }
    let path = String::from_utf16(&path[..length as usize]).map_err(|_| ACCESS_DENIED)?;
    Ok(path)
}

fn verify_tokens(caller: &ProcessSecurity, target: &ProcessSecurity) -> Result<(), &'static str> {
    if caller.elevated {
        return Err("caller_elevated");
    }
    if target.elevated {
        return Err("target_elevated");
    }
    if caller.ui_access {
        return Err("caller_uiaccess");
    }
    if target.ui_access {
        return Err("target_uiaccess");
    }
    if caller.integrity_rid >= HIGH_INTEGRITY_RID {
        return Err("caller_high_integrity");
    }
    if target.integrity_rid >= HIGH_INTEGRITY_RID {
        return Err("target_high_integrity");
    }
    if target.integrity_rid > caller.integrity_rid {
        return Err("target_integrity_exceeds_caller");
    }
    Ok(())
}

fn read_process_security(pid: u32) -> Result<ProcessSecurity, &'static str> {
    let process = OwnedHandle(unsafe { OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid) }
        .map_err(|_| ACCESS_DENIED)?);
    let mut token = HANDLE::default();
    unsafe { OpenProcessToken(process.0, TOKEN_QUERY, &mut token) }.map_err(|_| ACCESS_DENIED)?;
    let token = OwnedHandle(token);

    Ok(ProcessSecurity {
        pid,
        elevated: token_flag(token.0, TokenElevation)? != 0,
        ui_access: token_flag(token.0, TokenUIAccess)? != 0,
        integrity_rid: integrity_rid(token.0)?,
    })
}

fn token_flag(token: HANDLE, class: TOKEN_INFORMATION_CLASS) -> Result<u32, &'static str> {
    let mut flag = 0u32;
    let mut bytes = 0;
    unsafe {
        GetTokenInformation(token, class, Some((&mut flag as *mut u32).cast()),
            size_of::<u32>() as u32, &mut bytes)
    }.map_err(|_| ACCESS_DENIED)?;
    if bytes as usize != size_of::<u32>() {
        return Err(ACCESS_DENIED);
    }
    Ok(flag)
}

fn integrity_rid(token: HANDLE) -> Result<u32, &'static str> {
    // Use aligned storage for the mandatory label and its embedded SID.
    let mut storage = [0usize; 128];
    let mut bytes = 0u32;
    unsafe {
        GetTokenInformation(token, TokenIntegrityLevel, Some(storage.as_mut_ptr().cast()),
            size_of::<[usize; 128]>() as u32, &mut bytes)
    }.map_err(|_| ACCESS_DENIED)?;

    let length = bytes as usize;
    if length < size_of::<TOKEN_MANDATORY_LABEL>() || length > size_of::<[usize; 128]>() {
        return Err(ACCESS_DENIED);
    }

    let label = unsafe { &*storage.as_ptr().cast::<TOKEN_MANDATORY_LABEL>() };
    let offset = (label.Label.Sid.0 as usize).checked_sub(storage.as_ptr() as usize)
        .ok_or(ACCESS_DENIED)?;
    let storage = unsafe { std::slice::from_raw_parts(storage.as_ptr().cast::<u8>(), length) };
    let sid = storage.get(offset..).and_then(|tail| tail.get(..12)).ok_or(ACCESS_DENIED)?;
    if offset < size_of::<TOKEN_MANDATORY_LABEL>() || sid[0] != 1 || sid[1] != 1
        || sid[2..8] != MANDATORY_AUTHORITY
    {
        return Err(ACCESS_DENIED);
    }
    Ok(u32::from_le_bytes(sid[8..12].try_into().map_err(|_| ACCESS_DENIED)?))
}


#[cfg(test)]
mod tests {
    use super::*;

    fn token(integrity_rid: u32, elevated: bool, ui_access: bool) -> ProcessSecurity {
        ProcessSecurity { pid: 1, elevated, ui_access, integrity_rid }
    }

    #[test]
    fn token_policy_refuses_elevated_high_integrity_uiaccess_and_higher_targets() {
        let medium = token(0x2000, false, false);
        let low = token(0x1000, false, false);
        assert!(verify_tokens(&medium, &medium).is_ok());
        assert!(verify_tokens(&medium, &low).is_ok());
        assert!(verify_tokens(&low, &medium).is_err());
        for restricted in [token(0x2000, true, false), token(0x2000, false, true),
            token(HIGH_INTEGRITY_RID, false, false)] {
            assert!(verify_tokens(&medium, &restricted).is_err());
            assert!(verify_tokens(&restricted, &medium).is_err());
        }
    }
}
