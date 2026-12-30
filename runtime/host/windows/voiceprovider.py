from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Protocol

import numpy as np

from runtime import cloud

from .feedback import PreviewFailure, Reason


class Speech(Protocol):
    def transcribe(self, audio: np.ndarray, language: str) -> str: ...


def select_speech(local: Callable[[], Speech], environment: Mapping[str, str]) -> Speech:
    """Select cloud voice only after explicit opt-in without changing planner policy."""
    provider = environment.get("AIRFLOW_VOICE_PROVIDER", "whisper").strip().lower()
    if provider == "whisper":
        return local()
    if provider != "deepgram":
        raise PreviewFailure(Reason.VOICE_PROVIDER)
    if environment.get("AIRFLOW_CLOUD", "").strip().lower() in cloud.OFF:
        raise PreviewFailure(Reason.VOICE_PROVIDER)

    key = environment.get("DEEPGRAM_API_KEY", "")
    if not key:
        raise PreviewFailure(Reason.VOICE_PROVIDER)

    from transcription.portable.deepgram import DeepgramSpeech

    return DeepgramSpeech(key, allowed=lambda: cloud.chosen() is not False)
