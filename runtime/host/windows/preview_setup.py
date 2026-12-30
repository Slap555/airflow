from __future__ import annotations

import os
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Protocol

import numpy as np
import yaml

from runtime import lang, models
from runtime.actions import Action
from runtime.host.locale import system_language_tags
from runtime.snapshot import Snapshot

from .voiceprovider import select_speech

LANGUAGES = ("en", "es")
CHECK_INTERVAL_SECONDS = 0.2


class Speech(Protocol):
    def transcribe(self, audio: np.ndarray, language: str) -> str: ...


class Selector(Protocol):
    def prime(self, snapshot: Snapshot) -> float: ...
    def plan(self, language: str, transcript: str, snapshot: Snapshot, history: list[str]) -> Iterator[Action]: ...


def build_models() -> tuple[Speech, Selector]:
    """Load only the local, CPU models; never instantiate a planner or executor."""
    from action.prefilter import Prefilter
    from action.torch_selector import TorchSelector
    from transcription.portable.whisper import WhisperCPU, model_folder

    selector, prefilter = models.path("selector"), models.path("prefilter")
    if not selector or not prefilter:
        raise FileNotFoundError("local selector or prefilter pack missing")

    speech = select_speech(lambda: WhisperCPU(model_folder()), os.environ)
    return speech, TorchSelector(selector, prefilter=Prefilter(prefilter, local_only=True))


def build_speech() -> Speech:
    """Load only the configured speech model for dictation."""
    from transcription.portable.whisper import WhisperCPU, model_folder

    return select_speech(lambda: WhisperCPU(model_folder()), os.environ)


def copy(language: str) -> dict[str, str]:
    with (Path(lang.ROOT) / "data" / "windows_preview.yaml").open(encoding="utf-8") as stream:
        translations = yaml.safe_load(stream)

    return translations[language if language in LANGUAGES else
                        next((tag.split("-")[0] for tag in system_language_tags()
                              if tag.split("-")[0] in LANGUAGES), "en")]


def wait_checked(seconds: float, check: Callable[[], None]) -> None:
    """Wait while checking cancellation and foreground identity."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        check()
        time.sleep(min(CHECK_INTERVAL_SECONDS, max(0, deadline - time.monotonic())))
    check()
