from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Protocol

import numpy as np
import yaml

from runtime import lang, models
from runtime.actions import Action
from runtime.audio import MicrophoneUnavailable
from runtime.host.locale import system_language_tags
from runtime.overlaybridge import OverlayBridge
from runtime.snapshot import Snapshot
from runtime.stopflag import StopFlag
from transcription.langid import detect

from .feedback import PreviewFailure, Reason, explain_microphone, model_step, observe
from .catalog import spoken_open
from .escape import NativeEscapeWatcher
from .host import WindowsHost
from .preview_audio import MAX_CAPTURE_SECONDS, record
from .preview_screen import PreviewScreen
from .voiceprovider import select_speech

FOCUS_DELAY_SECONDS = 3
RESULT_SECONDS = 8
CHECK_INTERVAL_SECONDS = 0.2
ACTION_PREVIEW_SECONDS = 0.4
RETRY_SECONDS = 1
LANGUAGES = ("en", "es")
RETRYABLE = frozenset({Reason.NO_SPEECH, Reason.NO_TARGET, Reason.FOCUS_CHANGED,
                       Reason.UIA_REJECTED, Reason.UIA_FAILED})
OnEvent = Callable[[str, dict], None]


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


def _copy(language: str) -> dict[str, str]:
    with (Path(lang.ROOT) / "data" / "windows_preview.yaml").open(encoding="utf-8") as stream:
        translations = yaml.safe_load(stream)

    return translations[language if language in LANGUAGES else
                        next((tag.split("-")[0] for tag in system_language_tags()
                              if tag.split("-")[0] in LANGUAGES), "en")]


def select_target(actions: Sequence[Action]) -> int | None:
    """Only a single checked press with optional done is a supported preview."""
    if not actions or len(actions) > 2:
        return None
    if actions[0].line() != f"press #{actions[0].target}" or actions[0].target is None:
        return None
    if len(actions) == 2 and actions[1].line() != "done":
        return None

    return actions[0].target


def select_open(actions: Sequence[Action]) -> str | None:
    """Allow one explicit application opening with an optional terminal done."""
    if not actions or len(actions) > 2 or actions[0].verb != "open_app" or not actions[0].text:
        return None
    if len(actions) == 2 and actions[1].line() != "done":
        return None
    return actions[0].text


class PreviewCancelled(Exception):
    pass


def wait_checked(seconds: float, check: Callable[[], None]) -> None:
    """Wait while checking cancellation and foreground identity."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        check()
        time.sleep(min(CHECK_INTERVAL_SECONDS, max(0, deadline - time.monotonic())))
    check()


class VoicePreview:
    def __init__(self, host: WindowsHost, overlay: OverlayBridge, on_event: OnEvent, *,
                 language: str = "auto", load: Callable[[], tuple[Speech, Selector]] = build_models,
                 capture: Callable[[Callable[[], None]], np.ndarray] = record,
                 wait: Callable[[float, Callable[[], None]], None] = wait_checked) -> None:
        self.host, self.overlay, self.on_event = host, overlay, on_event
        self.language = language
        self.load, self.capture, self.wait = load, capture, wait
        self.stop_flag = StopFlag()
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._models: tuple[Speech, Selector] | None = None
        self._closed = False
        self._requested_stop = False

    def build(self) -> None:
        """Refuse the server's desktop-oriented typed-command path."""
        raise PermissionError("Windows currently supports the explicit voice preview only")

    def start(self) -> None:
        """Start one opted-in local preview without blocking the wire reader."""
        with self._lock:
            if self._closed:
                raise PermissionError("the Windows voice preview is closed")
            if self._thread is not None and self._thread.is_alive():
                if not self.stop_flag.is_set():
                    return
                self._report(Reason.BUSY)
                return
            if self.language not in ("auto", *LANGUAGES):
                self._report(Reason.LANGUAGE)
                return

            self._requested_stop = False
            self.stop_flag.clear()
            self._thread = threading.Thread(target=self._run, args=(self.language,),
                                            name="airflow-windows-preview", daemon=True)
            self._thread.start()

    def request_language(self, language: str) -> None:
        """Apply a new language only to future explicitly started previews."""
        self.stop()
        with self._lock:
            self.language = language

    def stop(self) -> None:
        """Cancel the preview and withdraw any visible mark."""
        self._requested_stop = True
        self.stop_flag.set()
        with self._lock:
            self.overlay.clear()

    def close(self) -> None:
        """Stop listening and wait briefly for the preview worker."""
        with self._lock:
            self._closed = True
            thread = self._thread
        self.stop()
        if thread is not None:
            thread.join(1.0)

    def _check(self) -> None:
        if self.stop_flag.is_set():
            raise PreviewCancelled()

    def _note(self, message: str, seconds: float) -> None:
        with self._lock:
            self._check()
            self.overlay.clear()
            self.overlay.note(message, ms=seconds * 1000)

    def _report(self, reason: Reason) -> None:
        self.on_event("error", {"message": "Windows voice preview could not finish", "reason": reason.value})

    def _run(self, language: str) -> None:
        watcher = self.host.guards.escape_watcher(self.stop_flag, on_stop=self.stop)
        failure = None
        try:
            wording = _copy(language)
            if not watcher.start():
                raise PreviewFailure(Reason.STOP_GUARD)
            self._check()
            self.on_event("state", {"value": "loading"})
            self._note(wording["loading"], 120)
            if self._models is None:
                self._models = model_step(self.load, Reason.MODEL_LOAD)

            self._check()
            self._note(wording["focus"], FOCUS_DELAY_SECONDS)
            self.wait(FOCUS_DELAY_SECONDS, self._check)
            self._cycle(language, wording, watcher)
        except PreviewCancelled:
            pass
        except PreviewFailure as error:
            failure = error.reason
        except MicrophoneUnavailable as error:
            failure = explain_microphone(error).reason
        except Exception:  # noqa: BLE001  raw exceptions may carry audio, labels or paths
            failure = Reason.UNKNOWN
        finally:
            escaped = watcher.escape_detected
            if escaped or self._requested_stop:
                failure = None
            elif not watcher.is_healthy:
                failure = Reason.STOP_GUARD
            watcher.stop()
            try:
                self.host.preview_reader.unpin()
            except OSError:
                failure = Reason.UIA_FAILED
            with self._lock:
                self.overlay.clear()
                if failure is not None:
                    self._report(failure)
                self.on_event("state", {"value": "stopped" if escaped else "idle", "failed": failure is not None})

    def _cycle(self, language: str, wording: dict[str, str], watcher: NativeEscapeWatcher) -> None:
        while True:
            self._check()
            try:
                screen = observe(self.host.preview_reader.capture)
                self._listen(screen, language, wording, watcher)
            except PreviewFailure as error:
                if error.reason not in RETRYABLE or not watcher.is_healthy:
                    raise
                self._report(error.reason)
                self.wait(RETRY_SECONDS, self._check)

    def _require_focus(self, screen: PreviewScreen) -> None:
        self._check()
        observe(lambda: self.host.preview_reader.require_focus(screen.tree.target))

    def _listen(self, screen: PreviewScreen, language: str, wording: dict[str, str],
                watcher: NativeEscapeWatcher) -> None:
        speech, selector = self._models
        self.on_event("state", {"value": "listening"})
        self._note(wording["listening"], MAX_CAPTURE_SECONDS + 1)
        audio = self.capture(lambda: self._require_focus(screen))
        self._require_focus(screen)
        if audio.size == 0:
            raise PreviewFailure(Reason.NO_SPEECH)

        self.on_event("state", {"value": "thinking"})
        self._note(wording["thinking"], 120)
        text = model_step(lambda: speech.transcribe(audio, language), Reason.TRANSCRIPTION)
        self._require_focus(screen)
        if not text.strip():
            raise PreviewFailure(Reason.NO_SPEECH)

        from runtime.hush import is_stop_phrase
        if is_stop_phrase(text):
            self.stop_flag.set()
            return

        code = detect(text, list(LANGUAGES)) if language == "auto" else language
        from runtime.transcriptmask import HIDDEN_TEXT
        self.on_event("transcript", {"text": HIDDEN_TEXT, "lang": code})
        if (opening := spoken_open(text, code)) is not None:
            window = observe(lambda: self.host.apps.open(opening, text, self._check))
            observe(lambda: self.host.preview_reader.adopt(window))
            return
        model_step(lambda: selector.prime(screen.snapshot), Reason.SELECTOR)
        self._require_focus(screen)
        actions = model_step(lambda: list(selector.plan(code, text, screen.snapshot, [])), Reason.SELECTOR)
        self._require_focus(screen)
        if (name := select_open(actions)) is not None:
            window = observe(lambda: self.host.apps.open(name, text, self._check))
            observe(lambda: self.host.preview_reader.adopt(window))
            return
        self._show_target(screen, select_target(actions), wording, watcher)

    def _show_target(self, screen: PreviewScreen, target: int | None, wording: dict[str, str],
                     watcher: NativeEscapeWatcher) -> None:
        if target is None:
            raise PreviewFailure(Reason.NO_TARGET)

        frame = observe(lambda: self.host.preview_reader.confirm(screen, target))
        will_click = observe(self.host.actions.is_enabled)
        with self._lock:
            self._check()
            self.overlay.clear()
            self.overlay.ring(frame, ms=RESULT_SECONDS * 1000)
            self.overlay.note(wording["pressing" if will_click else "suggested"], frame,
                              ms=RESULT_SECONDS * 1000)

        if will_click:
            self.wait(ACTION_PREVIEW_SECONDS, lambda: self._require_focus(screen))
            self._require_focus(screen)
            action = self.host.actions.invoke if self.host.preview_reader.pinned is not None else self.host.actions.click
            observe(lambda: action(screen, target, watcher.generation))
            return

        self.wait(RESULT_SECONDS, lambda: self._require_focus(screen))
