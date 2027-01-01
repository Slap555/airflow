use ::windows::Win32::Foundation::{POINT, HWND};
use ::windows::Win32::UI::Input::KeyboardAndMouse::{
    GetAsyncKeyState, INPUT, INPUT_0, INPUT_MOUSE, MOUSEINPUT, MOUSE_EVENT_FLAGS,
    MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP, MOUSEEVENTF_WHEEL, SendInput, VK_LBUTTON, VK_RBUTTON,
    VK_MBUTTON, VK_XBUTTON1, VK_XBUTTON2,
};
use ::windows::Win32::UI::WindowsAndMessaging::{
    GA_ROOT, GetAncestor, GetPhysicalCursorPos, SetPhysicalCursorPos, WindowFromPoint,
};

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
        deliver_physical(point, move_and_measure, |point| finish_delivery(&request, &session, point))
    });
    if result.is_err() {
        session.stop();
    }
    result
}

fn finish_delivery(request: &MouseRequest, session: &guard::Session, point: POINT) -> Result<(), &'static str> {
    if !session.armed() || dpi::read()? != request.geometry {
        return Err(ERROR);
    }
    verify_hit(point, &request.geometry.target)?;
    input::require_released_modifiers()?;
    require_released_buttons()?;
    verify_position(point, physical_position()?)?;
    if !session.armed() {
        return Err(ERROR);
    }
    if matches!(request.action, MouseAction::LeftClick) {
        return click();
    }
    Ok(())
}

fn physical_position() -> Result<POINT, &'static str> {
    let mut point = POINT::default();
    unsafe { GetPhysicalCursorPos(&mut point) }.map_err(|_| ERROR)?;
    Ok(point)
}

pub(super) fn move_and_measure(point: POINT) -> Result<POINT, &'static str> {
    // Avoid DPI-dependent normalization through absolute SendInput coordinates.
    unsafe { SetPhysicalCursorPos(point.x, point.y) }.map_err(|_| ERROR)?;
    physical_position()
}

fn verify_position(expected: POINT, actual: POINT) -> Result<(), &'static str> {
    if (expected.x, expected.y) != (actual.x, actual.y) {
        return Err("physical cursor did not reach verified point");
    }
    Ok(())
}

fn deliver_physical(
    point: POINT,
    move_and_measure: impl FnOnce(POINT) -> Result<POINT, &'static str>,
    finish: impl FnOnce(POINT) -> Result<(), &'static str>,
) -> Result<(), &'static str> {
    verify_position(point, move_and_measure(point)?)?;
    finish(point)
}

pub(super) fn click() -> Result<(), &'static str> {
    deliver_click(|events| unsafe { SendInput(events, std::mem::size_of::<INPUT>() as i32) })
}

pub(super) fn scroll(delta: i32) -> Result<(), &'static str> {
    if !matches!(delta, -120 | 120) { return Err("invalid scroll distance"); }
    let event = INPUT { r#type: INPUT_MOUSE, Anonymous: INPUT_0 { mi: MOUSEINPUT {
        dx: 0, dy: 0, mouseData: delta as u32, dwFlags: MOUSEEVENTF_WHEEL,
        time: 0, dwExtraInfo: 0,
    }}};
    if unsafe { SendInput(&[event], std::mem::size_of::<INPUT>() as i32) } != 1 {
        return Err("pointer scroll rejected");
    }
    Ok(())
}

fn deliver_click(mut send_events: impl FnMut(&[INPUT]) -> u32) -> Result<(), &'static str> {
    let events = click_events();
    let count = send_events(&events);
    if count as usize != events.len() {
        // Release only an accepted down event, never replay a click.
        if count == 1 {
            let _ = send_events(&events[1..]);
        }
        return Err("pointer input rejected or partial");
    }
    Ok(())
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

pub(super) fn require_released_buttons() -> Result<(), &'static str> {
    for button in [VK_LBUTTON, VK_RBUTTON, VK_MBUTTON, VK_XBUTTON1, VK_XBUTTON2] {
        if unsafe { GetAsyncKeyState(i32::from(button.0)) } < 0 {
            return Err("mouse button is held");
        }
    }
    Ok(())
}

fn click_events() -> [INPUT; 2] {
    [mouse_button(MOUSEEVENTF_LEFTDOWN), mouse_button(MOUSEEVENTF_LEFTUP)]
}

fn mouse_button(flags: MOUSE_EVENT_FLAGS) -> INPUT {
    INPUT { r#type: INPUT_MOUSE, Anonymous: INPUT_0 { mi: MOUSEINPUT {
        dx: 0, dy: 0, mouseData: 0, dwFlags: flags, time: 0, dwExtraInfo: 0,
    }}}
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn clicks_are_paired_without_any_normalized_movement() {
        let events = click_events();
        assert_eq!(events.len(), 2);
        assert_eq!(unsafe { events[0].Anonymous.mi }.dwFlags, MOUSEEVENTF_LEFTDOWN);
        assert_eq!(unsafe { events[1].Anonymous.mi }.dwFlags, MOUSEEVENTF_LEFTUP);
        for event in events {
            let mouse = unsafe { event.Anonymous.mi };
            assert_eq!((mouse.dx, mouse.dy), (0, 0));
        }
    }

    #[test]
    fn partial_click_only_releases_the_accepted_down_event() {
        let mut batches = Vec::new();
        let result = deliver_click(|events| {
            batches.push(events.iter().map(|event| unsafe { event.Anonymous.mi }.dwFlags)
                .collect::<Vec<_>>());
            1
        });
        assert_eq!(result, Err("pointer input rejected or partial"));
        assert_eq!(batches, vec![vec![MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP],
                                  vec![MOUSEEVENTF_LEFTUP]]);
    }

    #[test]
    fn wheel_motion_requires_exactly_one_detent() {
        assert_eq!(scroll(0), Err("invalid scroll distance"));
        assert_eq!(scroll(240), Err("invalid scroll distance"));
    }

    #[test]
    fn pointer_request_without_an_explicit_armed_session_is_refused() {
        let request: MouseRequest = serde_json::from_str(r#"{
            "generation": 1,
            "geometry": {
                "target": {"hwnd": 1, "focus_hwnd": 3, "pid": 2, "runtime_id": [4]},
                "monitor": 1, "scale_percent": 125,
                "monitor_physical": {"left": 0, "top": 0, "right": 1000, "bottom": 1000},
                "virtual_physical": {"left": 0, "top": 0, "right": 1000, "bottom": 1000},
                "focus_physical": {"left": 0, "top": 0, "right": 1000, "bottom": 1000}
            },
            "x": 256, "y": 424, "action": "left_click"
        }"#).unwrap();
        let expected = if cfg!(feature = "desktop-input") {
            "stop guard unavailable"
        } else {
            "native desktop input is disabled"
        };
        assert_eq!(send(request), Err(expected));
    }

    #[test]
    fn physical_delivery_refuses_inverse_scale_positions_before_click() {
        for (expected, actual) in [
            (POINT { x: 320, y: 530 }, POINT { x: 256, y: 424 }),
            (POINT { x: 320, y: 528 }, POINT { x: 213, y: 352 }),
        ] {
            let result = deliver_physical(expected, |point| {
                assert_eq!((point.x, point.y), (expected.x, expected.y));
                Ok(actual)
            }, |_| panic!("incorrect cursor position must not permit a click"));
            assert_eq!(result, Err("physical cursor did not reach verified point"));
        }
    }

    #[test]
    fn physical_delivery_uses_unscaled_signed_screen_coordinates() {
        let destination = POINT { x: -1770, y: -350 };
        let mut finished = false;
        let result = deliver_physical(destination, |point| {
            assert_eq!((point.x, point.y), (-1770, -350));
            Ok(point)
        }, |point| {
            assert_eq!((point.x, point.y), (-1770, -350));
            finished = true;
            Ok(())
        });
        assert_eq!(result, Ok(()));
        assert!(finished);
    }

    #[test]
    fn failed_move_cannot_permit_click() {
        let result = deliver_physical(POINT { x: 320, y: 530 }, |_| Err(ERROR),
            |_| panic!("failed movement must not permit a click"));
        assert_eq!(result, Err(ERROR));
    }
}
