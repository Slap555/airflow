mod dpi;
mod dictation_edit;
mod focus;
mod guard;
mod input;
mod mouse;
mod observation;
mod read_error;
mod read_password;
mod read_scope;
mod read_session;
mod security;
mod tree;
mod uwp;

use serde::Deserialize;
use crate::{decode, encode, policy::{Batch, KeyRequest, TextRequest, Target, text_batches}};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Empty {}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Probe {
    operation: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Generation {
    generation: u64,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct StartTest {
    enable_input: bool,
    target: Target,
}

pub(super) fn dispatch(module: &str, operation: &str, payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    match (module, operation) {
        ("screen", "focused" | "geometry" | "tree") => {
            decode::<Empty>(payload)?;
            let inspection = observation::read(operation)?;
            encode(&inspection.result.ok_or_else(|| inspection.failure.map_or("UIA read failed", |failure| failure.reason))?)
        }
        ("screen", "inspect") => {
            let request: Probe = decode(payload)?;
            encode(&observation::read(&request.operation)?)
        }
        ("screen", "probe") => {
            let request: Probe = decode(payload)?;
            let inspection = observation::read(&request.operation)?;
            encode(&inspection.failure.map(|failure| failure.reason))
        }
        ("screen", "pin") => encode(&observation::pin_window(decode(payload)?)?),
        ("screen", "unpin") => {
            decode::<Empty>(payload)?;
            observation::unpin()?;
            encode(&true)
        }
        ("screen", "pinned_tree" | "pinned_geometry") => {
            decode::<Empty>(payload)?;
            let operation = operation.strip_prefix("pinned_").ok_or("unknown pinned operation")?;
            let inspection = observation::read_pinned(operation)?;
            encode(&inspection.result.ok_or_else(||
                inspection.failure.map_or("pinned read failed", |failure| failure.reason))?)
        }
        ("screen", "inspect_pinned") => {
            let request: Probe = decode(payload)?;
            encode(&observation::read_pinned(&request.operation)?)
        }
        ("security", "foreground") => {
            decode::<Empty>(payload)?;
            encode(&security::read_foreground_security()?)
        }
        ("guard", "start") => {
            decode::<Empty>(payload)?;
            encode(&guard::start()?)
        }
        ("guard", "start_test") => {
            let request: StartTest = decode(payload)?;
            encode(&guard::start_test(request.target, request.enable_input)?)
        }
        ("guard", "status") => {
            decode::<Empty>(payload)?;
            encode(&guard::status()?)
        }
        ("guard", "stop_owned") => {
            let request: Generation = decode(payload)?;
            guard::stop_owned(request.generation)?;
            encode(&true)
        }
        ("guard", "stop") => {
            decode::<Empty>(payload)?;
            guard::stop()?;
            encode(&true)
        }
        ("input", "mouse") => {
            mouse::send(decode(payload)?)?;
            encode(&true)
        }
        ("input", "target_click") => {
            observation::click(decode(payload)?)?;
            encode(&true)
        }
        ("input", "visual_click") => {
            observation::visual(decode(payload)?)?;
            encode(&true)
        }
        ("input", "visual_scroll") => {
            observation::scroll(decode(payload)?)?;
            encode(&true)
        }
        ("input", "target_text") => {
            observation::type_text(decode(payload)?)?;
            encode(&true)
        }
        ("input", "target_invoke") => {
            observation::invoke(decode(payload)?)?;
            encode(&true)
        }
        ("input", "key") => {
            let request: KeyRequest = decode(payload)?;
            input::send(&request.target, request.generation, &[Batch::Key(request.key)])?;
            encode(&true)
        }
        ("input", "text") => {
            let request: TextRequest = decode(payload)?;
            let batches = text_batches(&request.text)?;
            input::send(&request.target, request.generation, &batches)?;
            encode(&true)
        }
        _ => Err("unknown operation"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn idle_guard_is_closed_and_input_is_refused_without_installing_hook() {
        let status = dispatch("guard", "status", b"{}").unwrap();
        let status: serde_json::Value = serde_json::from_slice(&status).unwrap();
        assert_eq!(status["armed"], false);
        assert_eq!(status["stopped"], true);
        assert_eq!(status["escape_detected"], false);
        assert_eq!(status["generation"], serde_json::Value::Null);
        let request = br#"{"generation":1,"target":{"hwnd":1,"focus_hwnd":1,"pid":1,"runtime_id":[1]},"key":"enter"}"#;
        assert!(dispatch("input", "key", request).is_err());
    }

    #[cfg(not(feature = "desktop-input"))]
    #[test]
    fn default_build_refuses_input_before_accessing_any_guard_or_desktop() {
        let request = br#"{"generation":1,"target":{"hwnd":1,"focus_hwnd":1,"pid":1,"runtime_id":[1]},"key":"enter"}"#;
        assert_eq!(dispatch("input", "key", request), Err("native desktop input is disabled"));
        let request = br#"{"generation":1,"target":{"hwnd":1,"focus_hwnd":1,"pid":1,"runtime_id":[1]},"text":"hello"}"#;
        assert_eq!(dispatch("input", "text", request), Err("native desktop input is disabled"));
        assert_eq!(dispatch("input", "target_text", request), Err("native desktop input is disabled"));
        assert_eq!(crate::dispatch("system.input_enabled", b"{}"), Ok(b"false".to_vec()));
    }

    #[test]
    fn explicit_false_test_flag_refuses_before_desktop_access() {
        let request = br#"{"enable_input":false,"target":{"hwnd":1,"focus_hwnd":1,"pid":1,"runtime_id":[1]}}"#;
        assert_eq!(dispatch("guard", "start_test", request), Err("native desktop input is disabled"));
    }

    #[cfg(not(feature = "desktop-input"))]
    #[test]
    fn explicit_true_test_flag_cannot_enable_default_dll() {
        let request = br#"{"enable_input":true,"target":{"hwnd":1,"focus_hwnd":1,"pid":1,"runtime_id":[1]}}"#;
        assert_eq!(dispatch("guard", "start_test", request), Err("native desktop input is disabled"));
    }

    #[test]
    fn invalid_payloads_are_rejected_before_desktop_access() {
        assert!(dispatch("screen", "focused", br#"{"pid":1}"#).is_err());
        assert!(dispatch("screen", "probe", br#"{"operation":"input"}"#).is_err());
        assert!(dispatch("security", "foreground", br#"{"pid":1}"#).is_err());
        assert!(dispatch("guard", "start", br#"{"unexpected":true}"#).is_err());
        assert!(dispatch("input", "text",
            br#"{"generation":1,"target":{"hwnd":1,"focus_hwnd":1,"pid":1,"runtime_id":[1]},"text":"a\nb"}"#).is_err());
        assert!(dispatch("input", "key",
            br#"{"generation":1,"target":{"hwnd":1,"focus_hwnd":1,"pid":1,"runtime_id":[1]},"key":"win"}"#).is_err());
    }
}
