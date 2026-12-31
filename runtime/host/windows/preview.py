from __future__ import annotations

import threading
from collections.abc import Callable

import numpy as np

from runtime.audio import MicrophoneUnavailable
from runtime.overlaybridge import OverlayBridge
from runtime.stopflag import StopFlag
from transcription.langid import detect

from .feedback import PreviewFailure, Reason, explain_microphone, model_step, observe
from .catalog import spoken_open
from .dictation import separate_turn
from .openflow import OpenRequest, open_app
from .escape import NativeEscapeWatcher
from .host import WindowsHost
from .preview_audio import MAX_CAPTURE_SECONDS, record, record_stream
from .preview_screen import PreviewScreen
from .selection import select_open, select_target
from . import tars
from .preview_setup import Speech, Selector, build_models, build_speech, copy as _copy, wait_checked, LANGUAGES

FOCUS_DELAY_SECONDS = 3
RESULT_SECONDS = 8
ACTION_PREVIEW_SECONDS = 0.4
RETRY_SECONDS = 1
RETRYABLE = frozenset({Reason.NO_SPEECH, Reason.NO_TARGET, Reason.FOCUS_CHANGED,
                       Reason.UIA_REJECTED, Reason.UIA_FAILED})
OnEvent = Callable[[str, dict], None]


class PreviewCancelled(Exception):
    pass


class VoicePreview:
    def __init__(self, host: WindowsHost, overlay: OverlayBridge, on_event: OnEvent, *,
                 language: str = "auto", load: Callable[[], tuple[Speech, Selector]] = build_models,
                 load_speech: Callable[[], Speech] = build_speech,
                 capture: Callable[[Callable[[], None]], np.ndarray] = record,
                 wait: Callable[[float, Callable[[], None]], None] = wait_checked) -> None:
        self.host, self.overlay, self.on_event = host, overlay, on_event
        self.language = language
        self.load, self.load_speech, self.capture, self.wait = load, load_speech, capture, wait
        self.stop_flag = StopFlag()
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._models: tuple[Speech, Selector] | None = None
        self._speech: Speech | None = None
        self._dictation = False
        self._closed = False
        self._requested_stop = False
        self._dictation_target = None
        self._dictation_needs_space = False

    def build(self) -> None:
        """Refuse the server's desktop-oriented typed-command path."""
        raise PermissionError("Windows currently supports the explicit voice preview only")

    def start(self) -> None:
        """Start one opted-in local preview without blocking the wire reader."""
        self._start(False)

    def start_dictation(self) -> None:
        """Start an explicit text-only session with native input opt-in."""
        self._start(True)

    def _start(self, dictation: bool) -> None:
        if dictation and not self.host.actions.is_enabled():
            self._report(Reason.INPUT_DISABLED)
            self.on_event("state", {"value": "idle", "failed": True})
            return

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
            self._dictation = dictation
            self._dictation_target = None
            self._dictation_needs_space = False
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
            if self._dictation:
                if self._speech is None:
                    self._speech = model_step(self.load_speech, Reason.MODEL_LOAD)
            elif self._models is None:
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
                if self._dictation:
                    self._dictate(language, wording, watcher)
                else:
                    screen = observe(self.host.preview_reader.capture)
                    self._listen(screen, language, wording, watcher)
            except PreviewFailure as error:
                if error.reason not in RETRYABLE or not watcher.is_healthy:
                    raise
                self._report(error.reason)
                self.wait(RETRY_SECONDS, self._check)

    def _dictate(self, language: str, wording: dict[str, str], watcher: NativeEscapeWatcher) -> None:
        focused = observe(self.host.diagnostics.read_focused)
        if focused.control_type not in (50004, 50030):
            raise PreviewFailure(Reason.NO_TARGET)

        def check() -> None:
            self._check()
            current = observe(self.host.diagnostics.read_focused)
            if current != focused:
                raise PreviewFailure(Reason.FOCUS_CHANGED)

        speech = self._speech
        self.on_event("state", {"value": "listening"})
        self._note(wording["listening"], MAX_CAPTURE_SECONDS + 1)
        from transcription.portable.deepgram import DeepgramSpeech
        if isinstance(speech, DeepgramSpeech):
            text = model_step(lambda: record_stream(check, lambda chunks: speech.stream(chunks, language, check)),
                              Reason.TRANSCRIPTION)
        else:
            audio = self.capture(check)
            check()
            if audio.size == 0:
                raise PreviewFailure(Reason.NO_SPEECH)
            text = model_step(lambda: speech.transcribe(audio, language), Reason.TRANSCRIPTION)

        check()
        if not text.strip():
            raise PreviewFailure(Reason.NO_SPEECH)
        self.on_event("state", {"value": "thinking"})
        self._note(wording["thinking"], 120)
        check()
        typed = separate_turn(text, self._dictation_needs_space and self._dictation_target == focused.target)
        observe(lambda: self.host.actions.type_text(focused.target, typed, watcher.generation))
        self._dictation_target = focused.target
        self._dictation_needs_space = not typed.endswith((" ", "\n"))

    def _require_focus(self, screen: PreviewScreen) -> None:
        self._check()
        observe(lambda: self.host.preview_reader.require_focus(screen.tree.target))

    def _listen(self, screen: PreviewScreen, language: str, wording: dict[str, str],
                watcher: NativeEscapeWatcher) -> None:
        speech, selector = self._models
        self.on_event("state", {"value": "listening"})
        self._note(wording["listening"], MAX_CAPTURE_SECONDS + 1)
        from transcription.portable.deepgram import DeepgramSpeech
        if isinstance(speech, DeepgramSpeech):
            text = model_step(lambda: record_stream(
                lambda: self._require_focus(screen),
                lambda chunks: speech.stream(chunks, language, lambda: self._require_focus(screen))),
                Reason.TRANSCRIPTION)
        else:
            audio = self.capture(lambda: self._require_focus(screen))
            self._require_focus(screen)
            if audio.size == 0:
                raise PreviewFailure(Reason.NO_SPEECH)
            text = model_step(lambda: speech.transcribe(audio, language), Reason.TRANSCRIPTION)

        self.on_event("state", {"value": "thinking"})
        self._note(wording["thinking"], 120)
        self._check()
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
            open_app(self, OpenRequest(opening, text, None))
            return
        model_step(lambda: selector.prime(screen.snapshot), Reason.SELECTOR)
        self._check()
        actions = model_step(lambda: list(selector.plan(code, text, screen.snapshot, [])), Reason.SELECTOR)
        if (name := select_open(actions)) is not None:
            open_app(self, OpenRequest(name, text, getattr(getattr(selector, "last", None), "text", None)))
            return
        target = select_target(actions)
        if target is None and tars.enabled():
            target = model_step(lambda: tars.ask(screen, self.host.preview_reader, text,
                                                 lambda: self._require_focus(screen)), Reason.SELECTOR)
        self._show_target(screen, target, wording, watcher)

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
