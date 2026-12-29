mod dpi;
mod focus;
mod guard;
mod input;
mod mouse;
mod security;
mod tree;

use serde::Deserialize;
use crate::{decode, encode, policy::{Batch, KeyRequest, TextRequest, Target, text_batches}};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Empty {}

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
        ("screen", "focused") => {
            decode::<Empty>(payload)?;
            encode(&focus::read()?)
        }
        ("screen", "geometry") => {
            decode::<Empty>(payload)?;
            encode(&dpi::in_per_monitor_v2(dpi::read)?)
        }
        ("screen", "tree") => {
            decode::<Empty>(payload)?;
            encode(&tree::read()?)
        }
        ("security", "foreground") => {
            decode::<Empty>(payload)?;
            encode(&security::read_foreground_security()?)
        }
        ("guard", "start") => {
            decode::<Empty>(payload)?;
            encode(&guard::start()?)
        }
        ("guard", "start_diagnostic") => {
            decode::<Empty>(payload)?;
            encode(&guard::start_diagnostic()?)
        }
        ("guard", "escape_diagnostics") => {
            let request: Generation = decode(payload)?;
            encode(&guard::diagnostic_status(request.generation)?)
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
    fn diagnostics_are_generation_bound_and_cannot_read_an_idle_hook() {
        assert!(dispatch("guard", "escape_diagnostics", br#"{"generation":1}"#).is_err());
        assert!(dispatch("guard", "escape_diagnostics", b"{}").is_err());
        assert!(dispatch("guard", "start_diagnostic", br#"{"input":true}"#).is_err());
    }

    #[cfg(feature = "desktop-input")]
    #[test]
    fn escape_diagnostics_refuse_the_input_enabled_dll_without_installing_hook() {
        assert_eq!(dispatch("guard", "start_diagnostic", b"{}"),
                   Err("Escape diagnostics require a DLL without desktop input"));
    }

    #[test]
    fn invalid_payloads_are_rejected_before_desktop_access() {
        assert!(dispatch("screen", "focused", br#"{"pid":1}"#).is_err());
        assert!(dispatch("security", "foreground", br#"{"pid":1}"#).is_err());
        assert!(dispatch("guard", "start", br#"{"unexpected":true}"#).is_err());
        assert!(dispatch("input", "text",
            br#"{"generation":1,"target":{"hwnd":1,"focus_hwnd":1,"pid":1,"runtime_id":[1]},"text":"a\nb"}"#).is_err());
        assert!(dispatch("input", "key",
            br#"{"generation":1,"target":{"hwnd":1,"focus_hwnd":1,"pid":1,"runtime_id":[1]},"key":"win"}"#).is_err());
    }
}
