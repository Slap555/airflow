use serde::Serialize;
use std::sync::Mutex;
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

fn root_id(path: &[::windows::Win32::UI::Accessibility::IUIAutomationElement]) -> Read<Vec<i32>> {
    let root = path.first().ok_or_else(|| Failure::new("root", "root_missing"))?;
    focus::runtime_id(root).map_err(|reason| Failure::new("root_identity", reason))
}

fn inspect(operation: &str, warnings: &mut Vec<Failure>) -> Read<Value> {
    let session = Session::new(warnings)?;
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

pub(super) fn read(operation: &str) -> Result<Inspection, &'static str> {
    if !matches!(operation, "focused" | "tree" | "geometry") {
        return Err("unknown screen operation");
    }
    let Ok(_exclusive) = READING.try_lock() else {
        return Ok(Inspection { result: None, failure: Some(Failure::new("worker", "read_busy")), warnings: Vec::new() });
    };
    // No UIA interface crosses the apartment boundary; the worker is joined before returning
    // so a caller cannot unload the DLL while its COM calls are still executing.
    std::thread::scope(|scope| scope.spawn(|| {
        let mut warnings = Vec::new();
        let (result, failure) = match dpi::in_per_monitor_v2(|| Ok(inspect(operation, &mut warnings))) {
            Ok(Ok(result)) => (Some(result), None),
            Ok(Err(failure)) => (None, Some(failure)),
            Err(reason) => (None, Some(Failure::new("dpi_context", reason))),
        };
        Inspection { result, failure, warnings }
    }).join()).map_err(|_| "UIA worker failed")
}
