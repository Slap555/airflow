use airflow_wire::{CloudPolicy, Ready, Vendor, encode_command};
use serde_json::{Value, json};

const INVALID: &str = "Invalid protocol v1 preference change.";
const CONSENT: &str = "Explicit consent is required for cloud or privacy-sensitive settings.";

pub fn offline_override() -> bool {
    let value = std::env::var("AIRFLOW_CLOUD").or_else(|_| std::env::var("CHE_CLOUD"));
    value.is_ok_and(|value| matches!(value.trim().to_ascii_lowercase().as_str(),
                                    "0" | "false" | "no" | "off"))
}

pub fn vendor<'a>(ready: &'a Ready, name: &str) -> Result<&'a Vendor, &'static str> {
    ready.accounts.vendors.as_ref().and_then(|vendors| vendors.iter().find(|vendor| vendor.name == name))
        .ok_or("The provider was not reported by the core.")
}

pub fn settings_line(ready: &Ready, changes: Value, consent: bool, offline: bool)
    -> Result<Vec<u8>, &'static str>
{
    let mut changes = changes.as_object().filter(|map| !map.is_empty()).ok_or(INVALID)?.clone();
    let initial = encode_command(&serde_json::to_vec(&json!({
        "v": 1, "type": "settings_set", "changes": changes
    })).map_err(|_| INVALID)?).map_err(|_| INVALID)?;
    let canonical: Value = serde_json::from_slice(&initial).map_err(|_| INVALID)?;
    let validated = canonical["changes"].as_object().ok_or(INVALID)?;
    if changes.keys().any(|key| !validated.contains_key(key)) {
        return Err(INVALID);
    }

    if let Some(language) = changes.get("language").and_then(Value::as_str) {
        if language != "auto" && !ready.languages.iter().any(|known| known == language) {
            return Err(INVALID);
        }
    }
    if let Some(account) = changes.get("account").and_then(Value::as_str) {
        let name = account.split(':').next().ok_or(INVALID)?;
        if !matches!(name, "auto" | "none") {
            vendor(ready, name)?;
        }
        if account == "none" {
            changes.insert("cloud".into(), json!("off"));
        } else {
            changes.entry("cloud").or_insert(json!(ready.settings.cloud));
        }
    }

    let cloud = changes.get("cloud").and_then(Value::as_str).unwrap_or(ready.settings.cloud.as_str());
    if cloud == "auto" && offline {
        return Err("The environment requires offline mode.");
    }
    let conversation = changes.get("conversation").and_then(Value::as_str);
    if conversation.is_some_and(|value| value != "off") && cloud != "auto" {
        return Err("Enable cloud explicitly before enabling conversation.");
    }
    let sensitive = changes.get("cloud") == Some(&json!("auto"))
        || (cloud == "auto" && changes.contains_key("account"))
        || conversation.is_some_and(|value| value != "off")
        || changes.get("look") == Some(&json!(true))
        || changes.get("look_always") == Some(&json!(true))
        || changes.get("look_strict") == Some(&json!(false));
    if sensitive && !consent {
        return Err(CONSENT);
    }
    if cloud == "off" && changes.contains_key("cloud") {
        changes.insert("conversation".into(), json!("off"));
    }

    encode_command(&serde_json::to_vec(&json!({
        "v": 1, "type": "settings_set", "changes": changes
    })).map_err(|_| INVALID)?).map_err(|_| INVALID)
}

pub fn allow_models(ready: &Ready, name: &str, consent: bool, offline: bool)
    -> Result<(), &'static str>
{
    let provider = vendor(ready, name)?;
    if !consent {
        return Err("Confirm model discovery before contacting the provider.");
    }
    if !provider.local && (offline || ready.settings.cloud != CloudPolicy::Auto) {
        return Err("Cloud model discovery is disabled in offline mode.");
    }
    Ok(())
}

pub fn valid_key(value: &str) -> bool {
    !value.is_empty() && value.len() <= 2560 && !value.chars().any(char::is_control)
}
