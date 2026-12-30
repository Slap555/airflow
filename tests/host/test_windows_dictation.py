from __future__ import annotations

from dataclasses import replace

import numpy as np

from runtime.host.windows.preview import VoicePreview
from runtime.host.windows.dictation import separate_turn
from runtime.overlaybridge import OverlayBridge
from tests.support.windows_preview import TARGET, Host, Speech, immediate_wait


def test_dictation_refuses_input_without_both_opt_ins() -> None:
    host = Host()
    events = []
    preview = VoicePreview(host, OverlayBridge(lambda _: None), lambda kind, data: events.append((kind, data)),
                           language="en")

    preview.start_dictation()

    assert preview._thread is None
    assert host.diagnostics.typed == []
    assert events[-1] == ("state", {"value": "idle", "failed": True})


def test_dictation_writes_only_after_rechecking_focus_and_skips_selector(monkeypatch) -> None:
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.diagnostics.input_enabled = True
    captures = 0

    def capture(check):
        nonlocal captures
        if captures:
            preview.stop()
            check()
        captures += 1
        return np.ones(1280, dtype=np.float32)

    preview = VoicePreview(host, OverlayBridge(lambda _: None), lambda *_: None, language="en",
                           load=lambda: (_ for _ in ()).throw(AssertionError("Qwen loaded")),
                           load_speech=Speech, capture=capture, wait=immediate_wait)
    preview.start_dictation()
    preview._thread.join(2)

    assert len(host.diagnostics.typed) == 1
    assert host.diagnostics.typed[0]["text"] == "Press Save"


def test_dictation_refuses_focus_change_before_writing(monkeypatch) -> None:
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.diagnostics.input_enabled = True

    def capture(check):
        host.diagnostics.focus = replace(TARGET, hwnd=99)
        check()
        return np.ones(1280, dtype=np.float32)

    preview = VoicePreview(host, OverlayBridge(lambda _: None), lambda *_: None, language="en",
                           load_speech=Speech, capture=capture,
                           wait=lambda seconds, check: preview.stop() if seconds == 1 else check())
    preview.start_dictation()
    preview._thread.join(2)

    assert host.diagnostics.typed == []


def test_dictation_sends_focused_document_for_native_editability_check(monkeypatch) -> None:
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.diagnostics.input_enabled = True
    host.diagnostics.focus_control_type = 50030
    captures = 0

    def capture(check):
        nonlocal captures
        if captures:
            preview.stop()
            check()
        captures += 1
        return np.ones(1280, dtype=np.float32)

    preview = VoicePreview(host, OverlayBridge(lambda _: None), lambda *_: None, language="en",
                           load_speech=Speech, capture=capture, wait=immediate_wait)

    preview.start_dictation()
    preview._thread.join(2)

    assert len(host.diagnostics.typed) == 1
    assert host.diagnostics.typed[0]["text"] == "Press Save"


def test_document_rejected_by_native_editability_or_password_guard_never_types(monkeypatch) -> None:
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.diagnostics.input_enabled = True
    host.diagnostics.focus_control_type = 50030
    host.diagnostics.refuse_text = True
    preview = VoicePreview(host, OverlayBridge(lambda _: None), lambda *_: None, language="en",
                           load_speech=Speech, capture=lambda check: np.ones(1280, dtype=np.float32),
                           wait=lambda seconds, check: preview.stop() if seconds == 1 else check())

    preview.start_dictation()
    preview._thread.join(2)

    assert host.diagnostics.typed == []


def test_consecutive_dictation_turns_insert_one_space_after_success(monkeypatch) -> None:
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.diagnostics.input_enabled = True
    captures = 0

    def capture(check):
        nonlocal captures
        captures += 1
        if captures == 3:
            preview.stop()
            check()
        return np.ones(1280, dtype=np.float32)

    preview = VoicePreview(host, OverlayBridge(lambda _: None), lambda *_: None, language="en",
                           load_speech=Speech, capture=capture, wait=immediate_wait)

    preview.start_dictation()
    preview._thread.join(2)

    assert [entry["text"] for entry in host.diagnostics.typed] == ["Press Save", " Press Save"]


def test_turn_separator_preserves_punctuation_and_existing_whitespace() -> None:
    assert separate_turn(". Next", True) == ". Next"
    assert separate_turn(", next", True) == ", next"
    assert separate_turn("; next", True) == "; next"
    assert separate_turn(": next", True) == ": next"
    assert separate_turn("? next", True) == "? next"
    assert separate_turn("! next", True) == "! next"
    assert separate_turn(" next", True) == " next"
    assert separate_turn("Next", False) == "Next"
