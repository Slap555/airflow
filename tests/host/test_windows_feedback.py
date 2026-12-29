from __future__ import annotations

import pytest

from runtime.audio import MicrophoneUnavailable
from runtime.host.windows.bridge import NativeCallError
from runtime.host.windows.feedback import Reason, PreviewFailure, explain_microphone, model_step, observe


def fail(error: Exception) -> None:
    raise error


@pytest.mark.parametrize(("error", "reason"), [
    (NativeCallError(1), Reason.UIA_REJECTED),
    (NativeCallError(2), Reason.UIA_FAILED),
    (PermissionError("private focus"), Reason.FOCUS_CHANGED),
    (OSError("private window"), Reason.UIA_FAILED),
])
def test_accessibility_feedback_has_a_fixed_reason(error: Exception, reason: Reason) -> None:
    with pytest.raises(PreviewFailure) as refused:
        observe(lambda: fail(error))
    assert refused.value.reason == reason
    assert "private" not in str(refused.value)


def test_microphone_wrapper_preserves_only_the_typed_reason() -> None:
    error = MicrophoneUnavailable("private device name")
    error.__cause__ = PreviewFailure(Reason.NO_MICROPHONE)
    assert explain_microphone(error).reason == Reason.NO_MICROPHONE
    error.__cause__ = OSError("private device name")
    assert explain_microphone(error).reason == Reason.MICROPHONE_UNAVAILABLE


def test_model_errors_never_forward_exception_text() -> None:
    with pytest.raises(PreviewFailure) as refused:
        model_step(lambda: fail(RuntimeError("private transcript")), Reason.TRANSCRIPTION)
    assert refused.value.reason == Reason.TRANSCRIPTION
    assert "private" not in str(refused.value)
