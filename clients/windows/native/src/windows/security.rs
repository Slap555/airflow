use std::mem::size_of;

use ::windows::Win32::Foundation::{CloseHandle, HANDLE};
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
    PROCESS_QUERY_LIMITED_INFORMATION,
};

const ACCESS_DENIED: &str = "process security cannot be verified";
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

pub(super) fn verify_process(pid: u32) -> Result<(), &'static str> {
    let caller = integrity(unsafe { GetCurrentProcessId() })?;
    let target = integrity(pid)?;
    if target > caller {
        return Err("target integrity exceeds caller");
    }
    Ok(())
}

fn integrity(pid: u32) -> Result<u32, &'static str> {
    let process = OwnedHandle(unsafe { OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid) }
        .map_err(|_| ACCESS_DENIED)?);
    let mut token = HANDLE::default();
    unsafe { OpenProcessToken(process.0, TOKEN_QUERY, &mut token) }.map_err(|_| ACCESS_DENIED)?;
    let token = OwnedHandle(token);

    if token_flag(token.0, TokenElevation)? != 0 || token_flag(token.0, TokenUIAccess)? != 0 {
        return Err("elevated or UIAccess process is refused");
    }

    let rid = integrity_rid(token.0)?;
    if rid >= HIGH_INTEGRITY_RID {
        return Err("high integrity process is refused");
    }
    Ok(rid)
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
