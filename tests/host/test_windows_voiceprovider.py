from __future__ import annotations

import numpy as np
import pytest

from runtime.host.windows.feedback import PreviewFailure, Reason, model_step
from runtime.host.windows.voiceprovider import select_speech
from transcription.portable.deepgram import DeepgramSpeech


class LocalSpeech:
    def transcribe(self, audio: np.ndarray, language: str) -> str:
        return "local"


def test_local_voice_is_default_even_when_a_cloud_key_exists() -> None:
    local = LocalSpeech()

    selected = select_speech(lambda: local, {"DEEPGRAM_API_KEY": "test-credential"})

    assert selected is local


def test_deepgram_requires_explicit_selection_and_ignores_an_offline_request() -> None:
    options = {"AIRFLOW_VOICE_PROVIDER": "deepgram", "DEEPGRAM_API_KEY": "test-credential"}

    with pytest.raises(PreviewFailure) as offline:
        select_speech(LocalSpeech, {**options, "AIRFLOW_CLOUD": "off"})
    with pytest.raises(PreviewFailure) as missing:
        select_speech(LocalSpeech, {"AIRFLOW_VOICE_PROVIDER": "deepgram"})
    assert offline.value.reason == missing.value.reason == Reason.VOICE_PROVIDER
    assert isinstance(select_speech(LocalSpeech, options), DeepgramSpeech)


def test_unknown_voice_provider_fails_closed() -> None:
    with pytest.raises(PreviewFailure) as error:
        select_speech(LocalSpeech, {"AIRFLOW_VOICE_PROVIDER": "other"})
    assert error.value.reason == Reason.VOICE_PROVIDER


def test_voice_provider_failure_keeps_its_specific_reason() -> None:
    def fail() -> None:
        raise PreviewFailure(Reason.VOICE_PROVIDER)

    with pytest.raises(PreviewFailure) as error:
        model_step(fail, Reason.MODEL_LOAD)

    assert error.value.reason == Reason.VOICE_PROVIDER


def test_offline_change_during_transcription_has_a_fixed_ui_reason() -> None:
    def fail() -> None:
        raise PermissionError("private cloud state")

    with pytest.raises(PreviewFailure) as error:
        model_step(fail, Reason.TRANSCRIPTION)

    assert error.value.reason == Reason.VOICE_PROVIDER
