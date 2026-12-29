use serde::Serialize;
use std::sync::{Mutex, OnceLock, mpsc};
use serde_json::Value;

use super::{dpi, focus, read_error::{Failure, Read}, read_session::Session, tree};
use crate::pointer::Rect;

#[derive(Serialize)]
pub(super) struct Inspection {
    pub result: Option<Value>,
    pub failure: Option<Failure>,
    pub warnings: Vec<Failure>,
}

static READING: Mutex<()> = Mutex::new(());
static WORKER: OnceLock<Result<mpsc::Sender<Request>, &'static str>> = OnceLock::new();

struct Request {
    operation: String,
    reply: mpsc::SyncSender<Inspection>,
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
        let inspection = match &automation {
            Ok(automation) => execute(&request.operation, automation, &startup_warnings),
            Err(failure) => Inspection { result: None, failure: Some(failure.clone()),
                                         warnings: startup_warnings.clone() },
        };
        let _ = request.reply.send(inspection);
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
    sender()?.send(Request { operation: operation.into(), reply }).map_err(|_| "UIA worker unavailable")?;
    receiver.recv().map_err(|_| "UIA worker unavailable")
}
