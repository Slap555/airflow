from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum

from runtime.audio import MicrophoneUnavailable

from .bridge import NativeCallError


class Reason(StrEnum):
    UIA_REJECTED = "windows_preview_uia_rejected"
    UIA_FAILED = "windows_preview_uia_failed"
    FOCUS_CHANGED = "windows_preview_focus_changed"
    NO_MICROPHONE = "windows_preview_no_microphone"
    MICROPHONE_DENIED = "windows_preview_microphone_denied"
    MICROPHONE_UNAVAILABLE = "windows_preview_microphone_unavailable"
    MODELS_MISSING = "windows_preview_models_missing"
    MODEL_LOAD = "windows_preview_model_load"
    VOICE_PROVIDER = "windows_preview_voice_provider"
    TRANSCRIPTION = "windows_preview_transcription"
    SELECTOR = "windows_preview_selector"
    STOP_GUARD = "windows_preview_stop_guard"
    INPUT_DISABLED = "windows_dictation_input_disabled"
    NO_SPEECH = "windows_preview_no_speech"
    NO_TARGET = "windows_preview_no_target"
    LANGUAGE = "windows_preview_language"
    BUSY = "windows_preview_busy"
    UNKNOWN = "windows_preview_unknown"


class PreviewFailure(Exception):
    def __init__(self, reason: Reason) -> None:
        self.reason = reason
        super().__init__(reason)


class TypedTurnReady(Exception):
    """A typed turn interrupted the microphone without cancelling the session."""


def observe[T](operation: Callable[[], T]) -> T:
    """Convert only native accessibility failures to fixed, private reason codes."""
    try:
        return operation()
    except NativeCallError as error:
        reason = Reason.UIA_REJECTED if error.status == 1 else Reason.UIA_FAILED
        raise PreviewFailure(reason) from error
    except PermissionError as error:
        raise PreviewFailure(Reason.FOCUS_CHANGED) from error
    except OSError as error:
        raise PreviewFailure(Reason.UIA_FAILED) from error


def model_step[T](operation: Callable[[], T], reason: Reason) -> T:
    """Never send text from a model or loader exception to the client."""
    try:
        return operation()
    except PreviewFailure:
        raise
    except TypedTurnReady:
        raise
    except FileNotFoundError as error:
        raise PreviewFailure(Reason.MODELS_MISSING) from error
    except PermissionError as error:
        raise PreviewFailure(Reason.VOICE_PROVIDER if reason == Reason.TRANSCRIPTION else reason) from error
    except Exception as error:  # noqa: BLE001  all model failures must stay private
        raise PreviewFailure(reason) from error


def explain_microphone(error: MicrophoneUnavailable) -> PreviewFailure:
    """Preserve a typed microphone-open refusal through Mic's stable error wrapper."""
    cause = error.__cause__
    if isinstance(cause, PreviewFailure):
        return cause
    return PreviewFailure(Reason.MICROPHONE_UNAVAILABLE)
