use std::time::{Duration, Instant};

use airflow_wire::CoreState;
use serde::Serialize;

const RESULT: Duration = Duration::from_secs(6);

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Stage {
    Idle, Loading, Listening, Processing, Success, Cancelled, Error,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Reason {
    Escape, Manual, Cancelled, UiaRejected, UiaFailed, FocusChanged, NoMicrophone,
    MicrophoneDenied, MicrophoneUnavailable, ModelsMissing, ModelLoad, Transcription,
    Selector, StopGuard, NoSpeech, NoTarget, Language, Busy, OverlayUnavailable, VoiceProvider,
    InputDisabled, Unknown,
}

impl Reason {
    pub fn retryable(reason: Option<&str>) -> bool {
        matches!(reason, Some(
            "windows_preview_no_speech" | "windows_preview_no_target" |
            "windows_preview_focus_changed" | "windows_preview_uia_rejected" |
            "windows_preview_uia_failed" | "windows_preview_transcription" |
            "windows_preview_selector"
        ))
    }

    fn from_core(reason: Option<&str>) -> Self {
        match reason {
            Some("windows_preview_uia_rejected") => Self::UiaRejected,
            Some("windows_preview_uia_failed") => Self::UiaFailed,
            Some("windows_preview_focus_changed") => Self::FocusChanged,
            Some("windows_preview_no_microphone") => Self::NoMicrophone,
            Some("windows_preview_microphone_denied") => Self::MicrophoneDenied,
            Some("windows_preview_microphone_unavailable") => Self::MicrophoneUnavailable,
            Some("windows_preview_models_missing") => Self::ModelsMissing,
            Some("windows_preview_model_load") => Self::ModelLoad,
            Some("windows_preview_voice_provider") => Self::VoiceProvider,
            Some("windows_preview_transcription") => Self::Transcription,
            Some("windows_preview_selector") => Self::Selector,
            Some("windows_preview_stop_guard") => Self::StopGuard,
            Some("windows_dictation_input_disabled") => Self::InputDisabled,
            Some("windows_preview_no_speech") => Self::NoSpeech,
            Some("windows_preview_no_target") => Self::NoTarget,
            Some("windows_preview_language") => Self::Language,
            Some("windows_preview_busy") => Self::Busy,
            Some("windows_preview_overlay") => Self::OverlayUnavailable,
            _ => Self::Unknown,
        }
    }
}

#[derive(Clone, Debug, Serialize)]
pub struct Feedback {
    pub stage: Stage,
    pub reason: Option<Reason>,
    #[serde(skip)]
    visible_until: Option<Instant>,
}

impl Default for Feedback {
    fn default() -> Self {
        Self { stage: Stage::Idle, reason: None, visible_until: None }
    }
}

impl Feedback {
    pub fn begin(&mut self) {
        *self = Self { stage: Stage::Loading, ..Self::default() };
    }

    pub fn is_visible(&self, active: bool, now: Instant) -> bool {
        active || self.visible_until.is_some_and(|until| now < until)
    }

    fn terminal(&mut self, stage: Stage, reason: Option<Reason>, now: Instant) {
        *self = Self { stage, reason, visible_until: Some(now + RESULT), ..Self::default() };
    }

    pub fn success(&mut self, now: Instant) {
        self.terminal(Stage::Success, None, now);
    }

    pub fn cancel(&mut self, reason: Reason, now: Instant) {
        self.terminal(Stage::Cancelled, Some(reason), now);
    }

    pub fn fail(&mut self, reason: Option<&str>, now: Instant) {
        self.terminal(Stage::Error, Some(Reason::from_core(reason)), now);
    }

    /// Return true only when the wire acknowledges a terminal state.
    pub fn receive(&mut self, state: CoreState, failed: bool, now: Instant) -> bool {
        if matches!(state, CoreState::Idle | CoreState::Stopped) {
            if matches!(self.stage, Stage::Cancelled | Stage::Error) {
                self.visible_until = Some(now + RESULT);
            } else if state == CoreState::Stopped {
                self.cancel(Reason::Escape, now);
            } else if failed {
                self.fail(None, now);
            } else if self.stage == Stage::Success {
                self.visible_until = Some(now + RESULT);
            } else {
                self.cancel(Reason::Cancelled, now);
            }
            return true;
        }
        if self.stage == Stage::Error && state == CoreState::Listening {
            self.begin();
        }
        if self.stage == Stage::Cancelled || self.stage == Stage::Error {
            return false;
        }
        match state {
            CoreState::Loading => self.begin(),
            CoreState::Listening => {
                self.stage = Stage::Listening;
            }
            CoreState::Thinking | CoreState::Acting => {
                self.stage = Stage::Processing;
            }
            _ => {}
        }
        false
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn listening_remains_active_until_the_core_changes_state() {
        let now = Instant::now();
        let mut feedback = Feedback::default();
        feedback.begin();
        feedback.receive(CoreState::Listening, false, now);
        feedback.receive(CoreState::Listening, false, now + Duration::from_secs(2));
        assert_eq!(feedback.stage, Stage::Listening);
        feedback.receive(CoreState::Listening, false, now + Duration::from_secs(7));
        assert_eq!(feedback.stage, Stage::Listening);
        feedback.receive(CoreState::Thinking, false, now + Duration::from_secs(7));
        assert_eq!(feedback.stage, Stage::Processing);
    }

    #[test]
    fn terminal_states_do_not_confuse_escape_manual_cancel_or_success() {
        let now = Instant::now();
        let mut feedback = Feedback::default();
        feedback.begin();
        feedback.success(now);
        assert!(feedback.receive(CoreState::Idle, false, now));
        assert_eq!(feedback.stage, Stage::Success);
        feedback.begin();
        assert!(feedback.receive(CoreState::Stopped, false, now));
        assert_eq!(feedback.reason, Some(Reason::Escape));
        feedback.begin();
        feedback.cancel(Reason::Manual, now);
        feedback.receive(CoreState::Thinking, false, now);
        assert!(feedback.receive(CoreState::Stopped, false, now));
        assert_eq!(feedback.reason, Some(Reason::Manual));
    }

    #[test]
    fn a_failed_turn_keeps_the_session_but_a_lost_guard_ends_it() {
        assert!(Reason::retryable(Some("windows_preview_transcription")));
        assert!(Reason::retryable(Some("windows_preview_selector")));
        assert!(!Reason::retryable(Some("windows_preview_stop_guard")));
        assert!(!Reason::retryable(Some("windows_preview_voice_provider")));
    }

    #[test]
    fn errors_expose_only_a_fixed_reason_never_the_supplied_text() {
        let mut feedback = Feedback::default();
        feedback.fail(Some("windows_preview_uia_rejected"), Instant::now());
        assert_eq!(feedback.reason, Some(Reason::UiaRejected));
        feedback.fail(Some("windows_preview_voice_provider"), Instant::now());
        assert_eq!(feedback.reason, Some(Reason::VoiceProvider));
        feedback.fail(Some("private password or transcript"), Instant::now());
        assert_eq!(feedback.reason, Some(Reason::Unknown));
        assert!(!serde_json::to_string(&feedback).unwrap().contains("private"));
    }
}
