use serde::Serialize;
use std::sync::{Mutex, OnceLock, mpsc};
use serde_json::Value;

use super::{dictation_edit, dpi, focus, read_error::{Failure, Read}, read_session::Session, security, tree, uwp};
use crate::pointer::{PinRequest, PinnedWindow, Rect, TargetClick, TargetInvoke, VisualClick, VisualScroll};
use crate::policy::{Target, TextRequest, text_batches};
use ::windows::Win32::Foundation::{HWND, POINT};
use ::windows::core::Interface;
use ::windows::Win32::UI::Accessibility::{IUIAutomation, IUIAutomation2, IUIAutomationInvokePattern,
    UIA_ButtonControlTypeId, UIA_InvokePatternId};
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
    Pin(PinRequest, mpsc::SyncSender<Result<PinnedWindow, &'static str>>),
    ReadPinned(String, mpsc::SyncSender<Inspection>),
    Unpin(mpsc::SyncSender<()>),
    Invoke(TargetInvoke, mpsc::SyncSender<Result<(), &'static str>>),
    Click(TargetClick, mpsc::SyncSender<Result<(), &'static str>>),
    Visual(VisualClick, mpsc::SyncSender<Result<(), &'static str>>),
    Scroll(VisualScroll, mpsc::SyncSender<Result<(), &'static str>>),
    Text(TextRequest, mpsc::SyncSender<Result<(), &'static str>>),
}

struct Pinned {
    window: PinnedWindow,
    image: String,
    hosted: Option<(u32, String)>,
}

fn hosted_identity(frame: HWND, pid: u32) -> Result<Option<(u32, String)>, &'static str> {
    if focus::window_class(frame)? != uwp::FRAME_CLASS { return Ok(None); }
    let process = security::ForegroundProcess { hwnd: frame, pid,
        thread: unsafe { ::windows::Win32::UI::WindowsAndMessaging::GetWindowThreadProcessId(frame, None) } };
    let hosted_pid = uwp::hosted_pid(process)?;
    Ok(Some((hosted_pid, security::process_image(hosted_pid)?)))
}

fn pin(request: PinRequest, automation: &IUIAutomation) -> Result<Pinned, &'static str> {
    if request.hwnd == 0 || request.frame_pid == 0 {
        return Err("invalid pinned window");
    }
    let frame = HWND(request.hwnd as *mut _);
    let session = Session::pinned(automation, frame, request.frame_pid).map_err(|_| "pinned window rejected")?;
    let (focused, _) = session.focused_path().map_err(|_| "pinned root unavailable")?;
    let image = security::process_image(request.frame_pid)?;
    let window = PinnedWindow { hwnd: request.hwnd, frame_pid: request.frame_pid,
        root_runtime_id: focused.target.runtime_id };
    let hosted = hosted_identity(frame, request.frame_pid)?;
    Ok(Pinned { window, image, hosted })
}

fn pinned_session(pinned: &Pinned, automation: &IUIAutomation) -> Result<Session, &'static str> {
    let window = &pinned.window;
    let frame = HWND(window.hwnd as *mut _);
    let session = Session::pinned(automation, frame, window.frame_pid).map_err(|_| "pinned window rejected")?;
    if security::process_image(window.frame_pid)? != pinned.image
        || hosted_identity(frame, window.frame_pid)? != pinned.hosted
        || session.focused_path().map_err(|_| "pinned root unavailable")?.0.target.runtime_id != window.root_runtime_id
    {
        return Err("pinned window identity changed");
    }
    Ok(session)
}

fn invoke_target(request: TargetInvoke, pinned: &Pinned, automation: &IUIAutomation) -> Result<(), &'static str> {
    if !request.valid() || request.window != pinned.window {
        return Err("invalid pinned target");
    }
    let stop = guard::action_session(request.generation)?;
    let _delivery = input::DELIVERY.lock().map_err(|_| "action delivery unavailable")?;
    let result = dpi::in_per_monitor_v2(|| {
        let automation2 = automation.cast::<IUIAutomation2>().map_err(|_| "background focus policy unavailable")?;
        unsafe { automation2.SetAutoSetFocus(false) }.map_err(|_| "background focus policy unavailable")?;
        let session = pinned_session(pinned, automation)?;
        let mut warnings = Vec::new();
        let tree = tree::read(&session, &mut warnings).map_err(|_| "pinned tree rejected")?;
        let element = tree.element(&request.runtime_id).ok_or("pinned node unavailable")?;
        let root = session.from_handle(session.scope.frame).map_err(|_| "pinned root unavailable")?;
        session.verify_branch(element, &root).map_err(|_| "pinned ancestry rejected")?;
        let role = unsafe { element.CurrentControlType() }.map_err(|_| "pinned role unavailable")?;
        let enabled = unsafe { element.CurrentIsEnabled() }.map_err(|_| "pinned enabled state unknown")?;
        let offscreen = unsafe { element.CurrentIsOffscreen() }.map_err(|_| "pinned visibility unknown")?;
        let cached = unsafe { element.BuildUpdatedCache(&session.cache) }
            .map_err(|_| "pinned bounds unavailable")?;
        let bounds = unsafe { cached.CachedBoundingRectangle() }.map_err(|_| "pinned bounds unavailable")?;
        let rect = Rect { left: bounds.left, top: bounds.top, right: bounds.right, bottom: bounds.bottom };
        if !matches_pinned_node(&request, &pinned.window, &focus::runtime_id(element)?, rect,
                                role.0, enabled.as_bool(), offscreen.as_bool()) {
            return Err("pinned node changed");
        }
        let pattern = unsafe { element.GetCurrentPattern(UIA_InvokePatternId) }
            .map_err(|_| "InvokePattern unavailable")?;
        let invoke: IUIAutomationInvokePattern = pattern.cast().map_err(|_| "InvokePattern unavailable")?;
        session.scope.verify_current().map_err(|_| "pinned window changed")?;
        session.verify_branch(element, &root).map_err(|_| "pinned ancestry changed")?;
        if !stop.armed() { return Err("stop guard is not armed"); }
        unsafe { invoke.Invoke() }.map_err(|_| "InvokePattern did not confirm delivery")
    });
    if result.is_err() { stop.stop(); }
    result
}

fn matches_action(request: &TargetClick, focus: &Target, id: &[i32], bounds: Rect, role: i32) -> bool {
    request.focus == *focus && request.runtime_id.as_slice() == id
        && request.bounds_physical == bounds && role == UIA_ButtonControlTypeId.0
}

fn matches_pinned_node(request: &TargetInvoke, window: &PinnedWindow, id: &[i32], bounds: Rect,
                       role: i32, enabled: bool, offscreen: bool) -> bool {
    request.valid() && &request.window == window && request.runtime_id == id
        && request.bounds_physical == bounds && role == UIA_ButtonControlTypeId.0 && enabled && !offscreen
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

fn verify_visual(session: &Session, request: &VisualClick, point: POINT) -> Result<(), &'static str> {
    session.scope.verify_current().map_err(|_| "visual window changed")?;
    let frame = session.scope.frame;
    let root = session.from_handle(frame).map_err(|_| "visual root unavailable")?;
    session.verify_element(&root).map_err(|_| "visual root rejected")?;
    let id = focus::runtime_id(&root).map_err(|_| "visual root unavailable")?;
    let cached = unsafe { root.BuildUpdatedCache(&session.cache) }.map_err(|_| "visual bounds unavailable")?;
    let bounds = unsafe { cached.CachedBoundingRectangle() }.map_err(|_| "visual bounds unavailable")?;
    let rect = Rect { left: bounds.left, top: bounds.top, right: bounds.right, bottom: bounds.bottom };
    if !matches_visual(request, frame.0 as usize, session.scope.frame_pid, &id, rect) {
        return Err("visual root or bounds changed");
    }
    let hwnd = unsafe { WindowFromPoint(point) };
    if hwnd.0.is_null() || unsafe { GetAncestor(hwnd, GA_ROOT) } != frame {
        return Err("visual point outside target window");
    }
    super::read_scope::verify_handle(frame, hwnd).map_err(|_| "visual point rejected")?;
    let hit = unsafe { session.automation.ElementFromPoint(point) }
        .map_err(|_| "visual point UIA element unavailable")?;
    session.verify_branch(&hit, &root).map_err(|_| "visual point UIA branch rejected")?;
    Ok(())
}

fn matches_visual(request: &VisualClick, hwnd: usize, pid: u32, id: &[i32], bounds: Rect) -> bool {
    request.valid() && request.hwnd == hwnd && request.frame_pid == pid
        && request.root_runtime_id == id && request.window_bounds == bounds
}

fn visual_click(request: VisualClick, automation: &IUIAutomation) -> Result<(), &'static str> {
    if !request.valid() { return Err("invalid visual target"); }
    let stop = guard::action_session(request.generation)?;
    let _delivery = input::DELIVERY.lock().map_err(|_| "action delivery unavailable")?;
    let result = dpi::in_per_monitor_v2(|| {
        let session = Session::new(automation).map_err(|_| "visual session unavailable")?;
        let point = POINT { x: request.x, y: request.y };
        verify_visual(&session, &request, point)?;
        input::require_released_modifiers()?;
        mouse::require_released_buttons()?;
        if !stop.armed() { return Err("stop guard is not armed"); }
        let actual = mouse::move_and_measure(point)?;
        if actual.x != point.x || actual.y != point.y { return Err("action pointer changed"); }
        verify_visual(&session, &request, point)?;
        input::require_released_modifiers()?;
        mouse::require_released_buttons()?;
        if !stop.armed() { return Err("stop guard is not armed"); }
        mouse::click()
    });
    result
}

fn visual_scroll(request: VisualScroll, automation: &IUIAutomation) -> Result<(), &'static str> {
    if !request.valid() { return Err("invalid visual scroll"); }
    let stop = guard::action_session(request.target.generation)?;
    let _delivery = input::DELIVERY.lock().map_err(|_| "action delivery unavailable")?;
    let result = dpi::in_per_monitor_v2(|| {
        let session = Session::new(automation).map_err(|_| "visual session unavailable")?;
        let point = POINT { x: request.target.x, y: request.target.y };
        verify_visual(&session, &request.target, point)?;
        input::require_released_modifiers()?;
        mouse::require_released_buttons()?;
        if !stop.armed() { return Err("stop guard is not armed"); }
        let actual = mouse::move_and_measure(point)?;
        if actual.x != point.x || actual.y != point.y { return Err("action pointer changed"); }
        verify_visual(&session, &request.target, point)?;
        input::require_released_modifiers()?;
        mouse::require_released_buttons()?;
        if !stop.armed() { return Err("stop guard is not armed"); }
        mouse::scroll(request.delta)
    });
    if result.is_err() { stop.stop(); }
    result
}

fn type_target(request: TextRequest, automation: &IUIAutomation) -> Result<(), &'static str> {
    let batches = text_batches(&request.text)?;
    let target = request.target;
    input::send_action(&target, request.generation, &batches, || {
        let session = Session::new(automation).map_err(|_| "dictation session unavailable")?;
        let (focused, path) = session.focused_path().map_err(|_| "dictation focus rejected")?;
        let element = path.last().ok_or("dictation focused element unavailable")?;
        dictation_edit::verify(element, focused.control_type)?;
        let root = path.first().ok_or("dictation root unavailable")?;
        let root_id = focus::runtime_id(root)?;
        session.verify_focus(&target, &root_id).map_err(|_| "dictation focus changed")?;
        Ok(focused.target)
    })
}

fn root_id(path: &[::windows::Win32::UI::Accessibility::IUIAutomationElement]) -> Read<Vec<i32>> {
    let root = path.first().ok_or_else(|| Failure::new("root", "root_missing"))?;
    focus::runtime_id(root).map_err(|reason| Failure::new("root_identity", reason))
}

fn inspect(operation: &str, session: &Session, warnings: &mut Vec<Failure>) -> Read<Value> {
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

fn execute(operation: &str, automation: &IUIAutomation, startup_warnings: &[Failure],
           pinned: Option<&Pinned>) -> Inspection {
    let mut warnings = startup_warnings.to_vec();
    let (result, failure) = match dpi::in_per_monitor_v2(|| {
        let session = match pinned {
            Some(pinned) => pinned_session(pinned, automation)
                .map_err(|reason| Failure::new("pinned_session", reason)),
            None => Session::new(automation),
        };
        Ok(session
            .and_then(|session| inspect(operation, &session, &mut warnings)))
    }) {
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
    let mut pinned: Option<Pinned> = None;
    for request in receiver {
        match request {
            Request::Read(operation, reply) => {
                let inspection = match &automation {
                    Ok(automation) => execute(&operation, automation, &startup_warnings, None),
                    Err(failure) => Inspection { result: None, failure: Some(failure.clone()),
                                                 warnings: startup_warnings.clone() },
                };
                let _ = reply.send(inspection);
            }
            Request::Pin(request, reply) => {
                pinned = None;
                let answer = automation.as_ref().map_err(|_| "UIA client unavailable")
                    .and_then(|automation| dpi::in_per_monitor_v2(|| pin(request, automation)));
                if let Ok(value) = &answer {
                    pinned = Some(Pinned { window: value.window.clone(), image: value.image.clone(),
                                          hosted: value.hosted.clone() });
                }
                let _ = reply.send(answer.map(|value| value.window));
            }
            Request::ReadPinned(operation, reply) => {
                let inspection = match (&automation, &pinned) {
                    (Ok(automation), Some(pinned)) => execute(&operation, automation, &startup_warnings, Some(pinned)),
                    _ => Inspection { result: None, failure: Some(Failure::new("pinned", "target_unavailable")),
                                      warnings: Vec::new() },
                };
                let _ = reply.send(inspection);
            }
            Request::Unpin(reply) => {
                pinned = None;
                let _ = reply.send(());
            }
            Request::Invoke(request, reply) => {
                let result = match (&automation, &pinned) {
                    (Ok(automation), Some(pinned)) => invoke_target(request, pinned, automation),
                    _ => Err("pinned target unavailable"),
                };
                let _ = reply.send(result);
            }
            Request::Click(request, reply) => {
                let result = automation.as_ref().map_err(|_| "UIA client unavailable")
                    .and_then(|automation| click_target(request, automation));
                let _ = reply.send(result);
            }
            Request::Visual(request, reply) => {
                let result = automation.as_ref().map_err(|_| "UIA client unavailable")
                    .and_then(|automation| visual_click(request, automation));
                let _ = reply.send(result);
            }
            Request::Scroll(request, reply) => {
                let result = automation.as_ref().map_err(|_| "UIA client unavailable")
                    .and_then(|automation| visual_scroll(request, automation));
                let _ = reply.send(result);
            }
            Request::Text(request, reply) => {
                let result = automation.as_ref().map_err(|_| "UIA client unavailable")
                    .and_then(|automation| type_target(request, automation));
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

pub(super) fn pin_window(request: PinRequest) -> Result<PinnedWindow, &'static str> {
    if request.hwnd == 0 || request.frame_pid == 0 { return Err("invalid pinned window"); }
    let _exclusive = READING.try_lock().map_err(|_| "UIA worker busy")?;
    let (reply, receiver) = mpsc::sync_channel(1);
    sender()?.send(Request::Pin(request, reply)).map_err(|_| "UIA worker unavailable")?;
    receiver.recv().map_err(|_| "UIA worker unavailable")?
}

pub(super) fn read_pinned(operation: &str) -> Result<Inspection, &'static str> {
    if !matches!(operation, "tree" | "geometry") { return Err("unknown pinned screen operation"); }
    let _exclusive = READING.try_lock().map_err(|_| "UIA worker busy")?;
    let (reply, receiver) = mpsc::sync_channel(1);
    sender()?.send(Request::ReadPinned(operation.into(), reply)).map_err(|_| "UIA worker unavailable")?;
    receiver.recv().map_err(|_| "UIA worker unavailable")
}

pub(super) fn unpin() -> Result<(), &'static str> {
    let _exclusive = READING.try_lock().map_err(|_| "UIA worker busy")?;
    let (reply, receiver) = mpsc::sync_channel(1);
    sender()?.send(Request::Unpin(reply)).map_err(|_| "UIA worker unavailable")?;
    receiver.recv().map_err(|_| "UIA worker unavailable")
}

pub(super) fn invoke(request: TargetInvoke) -> Result<(), &'static str> {
    if !cfg!(feature = "desktop-input") || std::env::var("AIRFLOW_ENABLE_SENDINPUT").as_deref() != Ok("1") {
        return Err("native desktop input is disabled");
    }
    if !request.valid() { return Err("invalid pinned target"); }
    let _exclusive = READING.try_lock().map_err(|_| "UIA worker busy")?;
    let (reply, receiver) = mpsc::sync_channel(1);
    sender()?.send(Request::Invoke(request, reply)).map_err(|_| "UIA worker unavailable")?;
    receiver.recv().map_err(|_| "UIA worker unavailable")?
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

pub(super) fn visual(request: VisualClick) -> Result<(), &'static str> {
    if !cfg!(feature = "desktop-input") || std::env::var("AIRFLOW_ENABLE_SENDINPUT").as_deref() != Ok("1") {
        return Err("native desktop input is disabled");
    }
    if !request.valid() { return Err("invalid visual target"); }
    let _exclusive = READING.try_lock().map_err(|_| "UIA worker busy")?;
    let (reply, receiver) = mpsc::sync_channel(1);
    sender()?.send(Request::Visual(request, reply)).map_err(|_| "UIA worker unavailable")?;
    receiver.recv().map_err(|_| "UIA worker unavailable")?
}

pub(super) fn scroll(request: VisualScroll) -> Result<(), &'static str> {
    if !cfg!(feature = "desktop-input") || std::env::var("AIRFLOW_ENABLE_SENDINPUT").as_deref() != Ok("1") {
        return Err("native desktop input is disabled");
    }
    if !request.valid() { return Err("invalid visual scroll"); }
    let _exclusive = READING.try_lock().map_err(|_| "UIA worker busy")?;
    let (reply, receiver) = mpsc::sync_channel(1);
    sender()?.send(Request::Scroll(request, reply)).map_err(|_| "UIA worker unavailable")?;
    receiver.recv().map_err(|_| "UIA worker unavailable")?
}

pub(super) fn type_text(request: TextRequest) -> Result<(), &'static str> {
    if !cfg!(feature = "desktop-input") || std::env::var("AIRFLOW_ENABLE_SENDINPUT").as_deref() != Ok("1") {
        return Err("native desktop input is disabled");
    }
    text_batches(&request.text)?;
    let _exclusive = READING.try_lock().map_err(|_| "UIA worker busy")?;
    let (reply, receiver) = mpsc::sync_channel(1);
    sender()?.send(Request::Text(request, reply)).map_err(|_| "UIA worker unavailable")?;
    receiver.recv().map_err(|_| "UIA worker unavailable")?
}

#[cfg(test)]
mod action_tests {
    use super::*;

    #[test]
    fn visual_action_rejects_changed_window_process_root_bounds_or_point() {
        let bounds = Rect { left: 10, top: 20, right: 30, bottom: 40 };
        let mut request = VisualClick { generation: 1, hwnd: 1, frame_pid: 2,
            root_runtime_id: vec![3], window_bounds: bounds, x: 15, y: 25 };
        assert!(matches_visual(&request, 1, 2, &[3], bounds));
        assert!(!matches_visual(&request, 4, 2, &[3], bounds));
        assert!(!matches_visual(&request, 1, 4, &[3], bounds));
        assert!(!matches_visual(&request, 1, 2, &[4], bounds));
        assert!(!matches_visual(&request, 1, 2, &[3], Rect { right: 31, ..bounds }));
        request.x = 30;
        assert!(!matches_visual(&request, 1, 2, &[3], bounds));
    }

    #[cfg(not(feature = "desktop-input"))]
    #[test]
    fn default_build_refuses_visual_input_before_accessing_desktop() {
        let request = VisualClick { generation: 1, hwnd: 1, frame_pid: 2, root_runtime_id: vec![3],
            window_bounds: Rect { left: 10, top: 20, right: 30, bottom: 40 }, x: 15, y: 25 };
        assert_eq!(visual(request), Err("native desktop input is disabled"));
    }

    #[cfg(not(feature = "desktop-input"))]
    #[test]
    fn default_build_refuses_visual_scroll_before_accessing_desktop() {
        let request = VisualScroll { target: VisualClick { generation: 1, hwnd: 1, frame_pid: 2,
            root_runtime_id: vec![3], window_bounds: Rect { left: 10, top: 20, right: 30, bottom: 40 },
            x: 15, y: 25 }, delta: -120 };
        assert_eq!(scroll(request), Err("native desktop input is disabled"));
    }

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

    #[test]
    fn pinned_invoke_rejects_changed_window_node_role_bounds_and_state() {
        let window = PinnedWindow { hwnd: 1, frame_pid: 2, root_runtime_id: vec![3] };
        let bounds = Rect { left: 10, top: 20, right: 30, bottom: 40 };
        let request = TargetInvoke { generation: 1, window: window.clone(), runtime_id: vec![4],
                                     bounds_physical: bounds };
        let accepts = |window: &PinnedWindow, id: &[i32], bounds: Rect, role: i32, enabled, offscreen| {
            matches_pinned_node(&request, window, id, bounds, role, enabled, offscreen)
        };
        assert!(accepts(&window, &[4], bounds, UIA_ButtonControlTypeId.0, true, false));
        assert!(!accepts(&PinnedWindow { hwnd: 9, ..window.clone() }, &[4], bounds,
                         UIA_ButtonControlTypeId.0, true, false));
        assert!(!accepts(&window, &[5], bounds, UIA_ButtonControlTypeId.0, true, false));
        assert!(!accepts(&window, &[4], Rect { right: 31, ..bounds }, UIA_ButtonControlTypeId.0, true, false));
        assert!(!accepts(&window, &[4], bounds, 50004, true, false));
        assert!(!accepts(&window, &[4], bounds, UIA_ButtonControlTypeId.0, false, false));
        assert!(!accepts(&window, &[4], bounds, UIA_ButtonControlTypeId.0, true, true));
    }

    #[cfg(not(feature = "desktop-input"))]
    #[test]
    fn default_build_refuses_background_invoke() {
        let request = TargetInvoke { generation: 1,
            window: PinnedWindow { hwnd: 1, frame_pid: 2, root_runtime_id: vec![3] },
            runtime_id: vec![4], bounds_physical: Rect { left: 1, top: 2, right: 3, bottom: 4 } };
        assert_eq!(invoke(request), Err("native desktop input is disabled"));
    }
}
