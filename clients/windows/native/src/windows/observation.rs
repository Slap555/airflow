use serde::Serialize;
use std::sync::{Mutex, OnceLock, mpsc};
use serde_json::Value;

use super::{dpi, focus, read_error::{Failure, Read}, read_session::Session, tree};
use crate::pointer::Rect;
use crate::pointer::TargetClick;
use crate::policy::Target;
use ::windows::Win32::Foundation::POINT;
use ::windows::Win32::UI::Accessibility::{IUIAutomation, UIA_ButtonControlTypeId};
use ::windows::Win32::UI::WindowsAndMessaging::{GetAncestor, WindowFromPoint, GA_ROOT};
use super::{guard, input, mouse};

#[derive(Serialize)]
pub(super) struct Inspection {
    pub result: Option<Value>,
    pub failure: Option<Failure>,
    pub warnings: Vec<Failure>,
}

static READING: Mutex<()> = Mutex::new(());
static WORKER: OnceLock<Result<mpsc::Sender<Request>, &'static str>> = OnceLock::new();

enum Request {
    Read(String, mpsc::SyncSender<Inspection>),
    Click(TargetClick, mpsc::SyncSender<Result<(), &'static str>>),
}

fn matches_action(request: &TargetClick, focus: &Target, id: &[i32], bounds: Rect, role: i32) -> bool {
    request.focus == *focus && request.runtime_id.as_slice() == id
        && request.bounds_physical == bounds && role == UIA_ButtonControlTypeId.0
}

fn verify_node(session: &Session, request: &TargetClick, point: POINT) -> Result<(), &'static str> {
    let (focused, path) = session.focused_path().map_err(|_| "action focus unavailable")?;
    if focused.target != request.focus {
        return Err("action focus changed");
    }
    let root = path.first().ok_or("action root unavailable")?;
    session.verify_focus(&request.focus, &root_id(&path).map_err(|_| "action root unavailable")?)
        .map_err(|_| "action focus changed")?;
    let hwnd = unsafe { WindowFromPoint(point) };
    if hwnd.0.is_null() || unsafe { GetAncestor(hwnd, GA_ROOT) }.0 as usize != request.focus.hwnd {
        return Err("action window changed");
    }
    let hit = unsafe { session.automation.ElementFromPoint(point) }
        .map_err(|_| "action node unavailable")?;
    session.verify_element(&hit).map_err(|_| "action node rejected")?;
    session.verify_branch(&hit, root).map_err(|_| "action ancestry changed")?;
    let id = focus::runtime_id(&hit).map_err(|_| "action node unavailable")?;
    let role = unsafe { hit.CurrentControlType() }.map_err(|_| "action role unavailable")?;
    let cached = unsafe { hit.BuildUpdatedCache(&session.cache) }
        .map_err(|_| "action bounds unavailable")?;
    let bounds = unsafe { cached.CachedBoundingRectangle() }
        .map_err(|_| "action bounds unavailable")?;
    let bounds = Rect { left: bounds.left, top: bounds.top, right: bounds.right, bottom: bounds.bottom };
    if !matches_action(request, &focused.target, &id, bounds, role.0) {
        return Err("action node or bounds changed");
    }
    Ok(())
}

fn click_target(request: TargetClick, automation: &IUIAutomation) -> Result<(), &'static str> {
    if !cfg!(feature = "desktop-input") {
        return Err("native desktop input is disabled");
    }
    let (x, y) = request.validate()?;
    let stop = guard::action_session(request.generation)?;
    let _delivery = input::DELIVERY.lock().map_err(|_| "action delivery unavailable")?;
    let result = dpi::in_per_monitor_v2(|| {
        let session = Session::new(automation).map_err(|_| "action session unavailable")?;
        let point = POINT { x, y };
        dpi::from_physical(request.focus.clone(), request.bounds_physical)?;
        verify_node(&session, &request, point)?;
        input::require_released_modifiers()?;
        mouse::require_released_buttons()?;
        if !stop.armed() {
            return Err("stop guard is not armed");
        }
        let actual = mouse::move_and_measure(point)?;
        if actual.x != x || actual.y != y {
            return Err("action pointer changed");
        }
        verify_node(&session, &request, point)?;
        input::require_released_modifiers()?;
        mouse::require_released_buttons()?;
        if !stop.armed() {
            return Err("stop guard is not armed");
        }
        mouse::click()
    });
    if result.is_err() {
        stop.stop();
    }
    result
}

fn root_id(path: &[::windows::Win32::UI::Accessibility::IUIAutomationElement]) -> Read<Vec<i32>> {
    let root = path.first().ok_or_else(|| Failure::new("root", "root_missing"))?;
    focus::runtime_id(root).map_err(|reason| Failure::new("root_identity", reason))
}

fn inspect(operation: &str, automation: &::windows::Win32::UI::Accessibility::IUIAutomation,
           warnings: &mut Vec<Failure>) -> Read<Value> {
    let session = Session::new(automation)?;
    let result = (|| -> Read<Value> {
        let result = match operation {
            "focused" => {
                let (focused, path) = session.focused_path()?;
                session.verify_focus(&focused.target, &root_id(&path)?)?;
                serde_json::to_value(focused)
            }
            "tree" => serde_json::to_value(tree::read(&session, warnings)?),
            "geometry" => {
                let (focused, path) = session.focused_path()?;
                let element = path.last().ok_or_else(|| Failure::new("geometry", "focused_element_missing"))?;
                let cached = unsafe { element.BuildUpdatedCache(&session.cache) }
                    .map_err(|error| Failure::com("geometry_cache", error))?;
                let rect = unsafe { cached.CachedBoundingRectangle() }
                    .map_err(|error| Failure::com("geometry_bounds", error))?;
                let physical = Rect { left: rect.left, top: rect.top, right: rect.right, bottom: rect.bottom };
                let geometry = dpi::from_physical(focused.target.clone(), physical)
                    .map_err(|reason| Failure::new("geometry_monitor", reason))?;
                session.verify_focus(&focused.target, &root_id(&path)?)?;
                serde_json::to_value(geometry)
            }
            _ => return Err(Failure::new("operation", "unknown_screen_operation")),
        };
        result.map_err(|_| Failure::new("serialize", "snapshot_encoding_failed"))
    })();
    for warning in warnings.iter_mut() {
        *warning = warning.clone().context(session.scope.frame.0 as usize, session.scope.frame_pid);
    }
    result.map_err(|failure| failure.context(session.scope.frame.0 as usize, session.scope.frame_pid))
}

fn execute(operation: &str, automation: &::windows::Win32::UI::Accessibility::IUIAutomation,
           startup_warnings: &[Failure]) -> Inspection {
    let mut warnings = startup_warnings.to_vec();
    let (result, failure) = match dpi::in_per_monitor_v2(|| Ok(inspect(operation, automation, &mut warnings))) {
            Ok(Ok(result)) => (Some(result), None),
            Ok(Err(failure)) => (None, Some(failure)),
            Err(reason) => (None, Some(Failure::new("dpi_context", reason))),
    };
    Inspection { result, failure, warnings }
}

fn run(receiver: mpsc::Receiver<Request>) {
    let mut startup_warnings = Vec::new();
    let apartment = focus::Apartment::enter_checked().map_err(|error| Failure::com("com_apartment", error));
    let automation = match &apartment {
        Ok(_) => Session::open(&mut startup_warnings),
        Err(failure) => Err(failure.clone()),
    };
    for request in receiver {
        match request {
            Request::Read(operation, reply) => {
                let inspection = match &automation {
                    Ok(automation) => execute(&operation, automation, &startup_warnings),
                    Err(failure) => Inspection { result: None, failure: Some(failure.clone()),
                                                 warnings: startup_warnings.clone() },
                };
                let _ = reply.send(inspection);
            }
            Request::Click(request, reply) => {
                let result = automation.as_ref().map_err(|_| "UIA client unavailable")
                    .and_then(|automation| click_target(request, automation));
                let _ = reply.send(result);
            }
        }
    }
    drop(automation);
    drop(apartment);
}

fn sender() -> Result<&'static mpsc::Sender<Request>, &'static str> {
    WORKER.get_or_init(|| {
        let (sender, receiver) = mpsc::channel();
        std::thread::Builder::new().name("airflow-uia-mta".into())
            .spawn(move || run(receiver)).map_err(|_| "UIA worker unavailable")?;
        Ok(sender)
    }).as_ref().map_err(|reason| *reason)
}

pub(super) fn read(operation: &str) -> Result<Inspection, &'static str> {
    if !matches!(operation, "focused" | "tree" | "geometry") {
        return Err("unknown screen operation");
    }
    let Ok(_exclusive) = READING.try_lock() else {
        return Ok(Inspection { result: None, failure: Some(Failure::new("worker", "read_busy")), warnings: Vec::new() });
    };
    let (reply, receiver) = mpsc::sync_channel(1);
    sender()?.send(Request::Read(operation.into(), reply)).map_err(|_| "UIA worker unavailable")?;
    receiver.recv().map_err(|_| "UIA worker unavailable")
}

pub(super) fn click(request: TargetClick) -> Result<(), &'static str> {
    if !cfg!(feature = "desktop-input") || std::env::var("AIRFLOW_ENABLE_SENDINPUT").as_deref() != Ok("1") {
        return Err("native desktop input is disabled");
    }
    request.validate()?;
    let _exclusive = READING.try_lock().map_err(|_| "UIA worker busy")?;
    let (reply, receiver) = mpsc::sync_channel(1);
    sender()?.send(Request::Click(request, reply)).map_err(|_| "UIA worker unavailable")?;
    receiver.recv().map_err(|_| "UIA worker unavailable")?
}

#[cfg(test)]
mod action_tests {
    use super::*;

    #[test]
    fn changed_focus_node_role_or_bounds_refuses_action() {
        let focus = Target { hwnd: 1, pid: 2, focus_hwnd: 3, runtime_id: vec![4] };
        let bounds = Rect { left: 10, top: 20, right: 30, bottom: 40 };
        let request = TargetClick { generation: 1, focus: focus.clone(), runtime_id: vec![5],
                                    bounds_physical: bounds };
        assert!(matches_action(&request, &focus, &[5], bounds, UIA_ButtonControlTypeId.0));
        let mut changed = focus.clone();
        changed.hwnd = 9;
        assert!(!matches_action(&request, &changed, &[5], bounds, UIA_ButtonControlTypeId.0));
        assert!(!matches_action(&request, &focus, &[6], bounds, UIA_ButtonControlTypeId.0));
        assert!(!matches_action(&request, &focus, &[5], bounds, 50004));
        assert!(!matches_action(&request, &focus, &[5], Rect { right: 31, ..bounds },
                                UIA_ButtonControlTypeId.0));
    }

    #[test]
    fn default_build_refuses_action_before_desktop_access() {
        if cfg!(feature = "desktop-input") { return; }
        let request = TargetClick { generation: 1,
            focus: Target { hwnd: 1, pid: 2, focus_hwnd: 3, runtime_id: vec![4] },
            runtime_id: vec![5], bounds_physical: Rect { left: 10, top: 20, right: 30, bottom: 40 } };
        assert_eq!(click(request), Err("native desktop input is disabled"));
    }
}
