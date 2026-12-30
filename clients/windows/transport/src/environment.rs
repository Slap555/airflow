use std::process::Command;

const PYTHON_VARIABLES: [&str; 5] = [
    "PYTHONPATH",
    "PYTHONHOME",
    "PYTHONSTARTUP",
    "PYTHONEXECUTABLE",
    "PYTHONUSERBASE",
];

const VENDOR_KEY_VARIABLES: [&str; 16] = [
    "OPENROUTER_API_KEY",
    "GEMINI_API_KEY",
    "AI_GATEWAY_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "DEEPSEEK_API_KEY",
    "GROQ_API_KEY",
    "XAI_API_KEY",
    "MISTRAL_API_KEY",
    "TOGETHER_API_KEY",
    "FIREWORKS_API_KEY",
    "CEREBRAS_API_KEY",
    "NVIDIA_API_KEY",
    "HF_TOKEN",
    "COMPATIBLE_API_KEY",
    "DEEPGRAM_API_KEY",
];

const VENDOR_ENDPOINT_VARIABLES: [&str; 5] = [
    "OPENAI_BASE_URL",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_BASE_URL",
    "CLAUDE_CODE_OAUTH_TOKEN",
    "CODEX_API_KEY",
];

const CONFIGURATION_VARIABLES: [&str; 17] = [
    "AIRFLOW_BRAIN",
    "AIRFLOW_PLANNER",
    "AIRFLOW_MODEL",
    "AIRFLOW_BASE_URL",
    "AIRFLOW_ESCALATION_MODEL",
    "AIRFLOW_LOOK_MODEL",
    "AIRFLOW_TRACE",
    "AIRFLOW_SETTINGS",
    "AIRFLOW_VOICE_PROVIDER",
    "CHE_BRAIN",
    "CHE_PLANNER",
    "CHE_MODEL",
    "CHE_BASE_URL",
    "CHE_ESCALATION_MODEL",
    "CHE_LOOK_MODEL",
    "CHE_TRACE",
    "CHE_SETTINGS",
];

/// Drops the variables that must not reach the core from the client's environment.
#[cfg_attr(not(windows), allow(dead_code))]
pub(crate) fn scrub_environment(command: &mut Command) {
    let names = PYTHON_VARIABLES
        .iter()
        .chain(VENDOR_KEY_VARIABLES.iter())
        .chain(VENDOR_ENDPOINT_VARIABLES.iter())
        .chain(CONFIGURATION_VARIABLES.iter());

    for name in names {
        command.env_remove(name);
    }
}

#[cfg_attr(not(windows), allow(dead_code))]
pub(crate) fn configure_voice(command: &mut Command, provider: Option<&str>, key: Option<&str>) {
    if let Some(provider) = provider {
        command.env("AIRFLOW_VOICE_PROVIDER", provider);
    }
    if provider == Some("deepgram") {
        if let Some(key) = key {
            command.env("DEEPGRAM_API_KEY", key);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn is_removed(command: &Command, variable: &str) -> bool {
        command
            .get_envs()
            .any(|(name, value)| name.to_string_lossy() == variable && value.is_none())
    }

    #[test]
    fn removes_every_vendor_key_from_the_child_environment() {
        let mut command = Command::new("python");
        for name in VENDOR_KEY_VARIABLES {
            command.env(name, "secret");
        }

        scrub_environment(&mut command);

        for name in VENDOR_KEY_VARIABLES {
            assert!(is_removed(&command, name), "{name} reached the child");
        }
    }

    #[test]
    fn removes_the_python_and_configuration_variables() {
        let mut command = Command::new("python");
        command.env("PYTHONPATH", "/tmp");
        command.env("AIRFLOW_MODEL", "a-model");

        scrub_environment(&mut command);

        assert!(is_removed(&command, "PYTHONPATH"));
        assert!(is_removed(&command, "AIRFLOW_MODEL"));
    }

    #[test]
    fn passes_cloud_voice_key_only_for_an_explicit_deepgram_session() {
        let mut command = Command::new("python");
        scrub_environment(&mut command);
        configure_voice(&mut command, None, Some("test-secret"));
        assert!(is_removed(&command, "DEEPGRAM_API_KEY"));

        configure_voice(&mut command, Some("deepgram"), Some("test-secret"));
        assert!(command.get_envs().any(|(name, value)|
            name.to_string_lossy() == "DEEPGRAM_API_KEY" && value.is_some()
        ));
    }
}
