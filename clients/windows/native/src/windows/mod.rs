mod focus;
mod guard;
mod input;
mod security;
mod tree;

use serde::Deserialize;
use crate::{decode, encode, policy::{Batch, KeyRequest, TextRequest, text_batches}};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Empty {}

pub(super) fn dispatch(module: &str, operation: &str, payload: &[u8]) -> Result<Vec<u8>, &'static str> {
    match (module, operation) {
        ("screen", "focused") => {
            decode::<Empty>(payload)?;
            encode(&focus::read()?)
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
        ("guard", "status") => {
            decode::<Empty>(payload)?;
            encode(&guard::status()?)
        }
        ("guard", "stop") => {
            decode::<Empty>(payload)?;
            guard::stop()?;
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
