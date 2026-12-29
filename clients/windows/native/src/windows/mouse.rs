use ::windows::Win32::Foundation::{POINT, HWND};
use ::windows::Win32::UI::Input::KeyboardAndMouse::{
    GetAsyncKeyState, INPUT, INPUT_0, INPUT_MOUSE, MOUSEINPUT, MOUSE_EVENT_FLAGS,
    MOUSEEVENTF_ABSOLUTE, MOUSEEVENTF_MOVE, MOUSEEVENTF_VIRTUALDESK,
    MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP, SendInput, VK_LBUTTON, VK_RBUTTON,
    VK_MBUTTON, VK_XBUTTON1, VK_XBUTTON2,
};
use ::windows::Win32::UI::WindowsAndMessaging::{GA_ROOT, GetAncestor, WindowFromPoint};

use crate::pointer::{MouseAction, MouseRequest};
use super::{dpi, focus, guard, input};

const ERROR: &str = "pointer destination cannot be verified";

pub(super) fn send(request: MouseRequest) -> Result<(), &'static str> {
    if !cfg!(feature = "desktop-input") {
        return Err("native desktop input is disabled");
    }
    let target = &request.geometry.target;
    let session = guard::session(request.generation, target)?;
    let _delivery = input::DELIVERY.lock().map_err(|_| ERROR)?;
    let result = dpi::in_per_monitor_v2(|| {
        if !session.armed() || dpi::read()? != request.geometry {
            return Err(ERROR);
        }
        let (x, y) = request.geometry.physical_point(request.x, request.y)?;
        let (absolute_x, absolute_y) = request.geometry.absolute_point(x, y)?;
        let point = POINT { x, y };
        verify_hit(point, target)?;
        input::require_released_modifiers()?;
        require_released_buttons()?;
        if dpi::read()? != request.geometry || !session.armed() {
            return Err(ERROR);
        }
        verify_hit(point, target)?;
        if !session.armed() {
            return Err(ERROR);
        }
        let events = events(request.action, absolute_x, absolute_y);
        let count = unsafe { SendInput(&events, std::mem::size_of::<INPUT>() as i32) };
        if count as usize != events.len() {
            // Never replay an action. Release only a down event that was accepted without its up.
            if count == 2 && matches!(request.action, MouseAction::LeftClick) {
                let _ = unsafe { SendInput(&[mouse(0, 0, MOUSEEVENTF_LEFTUP)], std::mem::size_of::<INPUT>() as i32) };
            }
            return Err("pointer input rejected or partial");
        }
        Ok(())
    });
    if result.is_err() {
        session.stop();
    }
    result
}

fn verify_hit(point: POINT, target: &crate::policy::Target) -> Result<(), &'static str> {
    focus::verify_window(target)?;
    let hwnd = unsafe { WindowFromPoint(point) };
    if hwnd.0.is_null() || unsafe { GetAncestor(hwnd, GA_ROOT) } != HWND(target.hwnd as *mut _) {
        return Err(ERROR);
    }
    let _apartment = focus::Apartment::enter()?;
    let automation = focus::automation()?;
    let hit = unsafe { automation.ElementFromPoint(point) }.map_err(|_| ERROR)?;
    let window = focus::foreground()?;
    focus::verify_ancestry(&automation, &hit, window)?;
    if focus::runtime_id(&hit)? != target.runtime_id || focus::read()?.target != *target {
        return Err(ERROR);
    }
    Ok(())
}

fn require_released_buttons() -> Result<(), &'static str> {
    for button in [VK_LBUTTON, VK_RBUTTON, VK_MBUTTON, VK_XBUTTON1, VK_XBUTTON2] {
        if unsafe { GetAsyncKeyState(i32::from(button.0)) } < 0 {
            return Err("mouse button is held");
        }
    }
    Ok(())
}

fn events(action: MouseAction, x: i32, y: i32) -> Vec<INPUT> {
    let mut events = vec![mouse(x, y, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK)];
    if matches!(action, MouseAction::LeftClick) {
        events.extend([mouse(0, 0, MOUSEEVENTF_LEFTDOWN), mouse(0, 0, MOUSEEVENTF_LEFTUP)]);
    }
    events
}

fn mouse(x: i32, y: i32, flags: MOUSE_EVENT_FLAGS) -> INPUT {
    INPUT { r#type: INPUT_MOUSE, Anonymous: INPUT_0 { mi: MOUSEINPUT {
        dx: x, dy: y, mouseData: 0, dwFlags: flags, time: 0, dwExtraInfo: 0,
    }}}
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn clicks_are_paired_and_absolute_moves_address_virtual_desktop() {
        let events = events(MouseAction::LeftClick, 10, 20);
        assert_eq!(events.len(), 3);
        assert_eq!(unsafe { events[0].Anonymous.mi }.dwFlags,
                   MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK);
        assert_eq!(unsafe { events[1].Anonymous.mi }.dwFlags, MOUSEEVENTF_LEFTDOWN);
        assert_eq!(unsafe { events[2].Anonymous.mi }.dwFlags, MOUSEEVENTF_LEFTUP);
    }
}
