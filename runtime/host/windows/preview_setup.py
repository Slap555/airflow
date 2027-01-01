from __future__ import annotations

import os
import threading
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


class DeferredSelector:
    def __init__(self, load: Callable[[], Selector]) -> None:
        self._load = load
        self._lock = threading.Lock()
        self._selector: Selector | None = None

    def _get(self) -> Selector:
        with self._lock:
            if self._selector is None:
                self._selector = self._load()
            return self._selector

    @property
    def last(self) -> object | None:
        return getattr(self._selector, "last", None)

    def prime(self, snapshot: Snapshot) -> float:
        """Load the selector only when the screen needs model inference."""
        return self._get().prime(snapshot)

    def plan(self, language: str, transcript: str, snapshot: Snapshot, history: list[str]) -> Iterator[Action]:
        """Reuse one initialized selector across later turns."""
        yield from self._get().plan(language, transcript, snapshot, history)


def build_models() -> tuple[Speech, Selector]:
    """Prepare local speech and defer Qwen until a turn needs inference."""
    from transcription.portable.whisper import WhisperCPU, model_folder

    selector, prefilter = models.path("selector"), models.path("prefilter")
    if not selector or not prefilter:
        raise FileNotFoundError("local selector or prefilter pack missing")

    def load_selector() -> Selector:
        from action.prefilter import Prefilter
        from action.torch_selector import TorchSelector

        return TorchSelector(selector, prefilter=Prefilter(prefilter, local_only=True))

    speech = select_speech(lambda: WhisperCPU(model_folder()), os.environ)
    return speech, DeferredSelector(load_selector)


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
