from __future__ import annotations

import numpy as np
import pytest

from runtime import wire
from runtime.host.windows.preview import VoicePreview
from runtime.overlaybridge import OverlayBridge
from tests.support.windows_preview import Host, Selector, Speech, immediate_wait

@pytest.mark.parametrize("opted_in", [False, True])
def test_one_start_handles_two_commands_and_retains_the_same_escape_guard(
    monkeypatch: pytest.MonkeyPatch, opted_in: bool,
) -> None:
    if opted_in:
        monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    else:
        monkeypatch.delenv("AIRFLOW_ENABLE_SENDINPUT", raising=False)
    host = Host()
    host.diagnostics.input_enabled = True
    records: list[object] = []
    events: list[tuple[str, dict]] = []
    captures = 0

    def capture(check):
        nonlocal captures
        if captures == 2:
            preview.stop()
            check()
        captures += 1
        return np.ones(1280, dtype=np.float32)

    selector = Selector(host)
    preview = VoicePreview(host, OverlayBridge(records.append), lambda kind, data: events.append((kind, data)),
                           language="en", load=lambda: (Speech(), selector),
                           capture=capture, wait=immediate_wait)
    preview.start()
    preview._thread.join(2)

    assert not preview._thread.is_alive()
    assert len(selector.requests) == 2
    assert len([record for record in records if isinstance(record, wire.Overlay) and record.op == "ring"]) == 2
    assert len(host.diagnostics.clicks) == (2 if opted_in else 0)
    assert [data["value"] for kind, data in events if kind == "state"].count("listening") == 3
    assert host.watcher.starts == 1


def test_double_escape_after_first_click_refuses_the_next_utterance(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.diagnostics.input_enabled = True
    events: list[tuple[str, dict]] = []
    captures = 0

    def capture(check):
        nonlocal captures
        if captures:
            host.watcher.escape_detected = True
            preview.stop()
            check()
        captures += 1
        return np.ones(1280, dtype=np.float32)

    preview = VoicePreview(host, OverlayBridge(lambda *_: None), lambda kind, data: events.append((kind, data)),
                           language="en", load=lambda: (Speech(), Selector(host)),
                           capture=capture, wait=immediate_wait)
    preview.start()
    preview._thread.join(2)

    assert not preview._thread.is_alive()
    assert len(host.diagnostics.clicks) == 1
    assert events[-1] == ("state", {"value": "stopped", "failed": False})


def test_silent_utterance_does_not_end_the_session_before_the_next_command() -> None:
    host = Host()
    events: list[tuple[str, dict]] = []
    captures = 0
    selector = Selector(host)

    def capture(check):
        nonlocal captures
        captures += 1
        if captures == 1:
            return np.empty(0, dtype=np.float32)
        if captures == 3:
            preview.stop()
            check()
        return np.ones(1280, dtype=np.float32)

    preview = VoicePreview(host, OverlayBridge(lambda *_: None), lambda kind, data: events.append((kind, data)),
                           language="en", load=lambda: (Speech(), selector),
                           capture=capture, wait=immediate_wait)
    preview.start()
    preview._thread.join(2)

    assert not preview._thread.is_alive()
    assert len(selector.requests) == 1
    assert host.watcher.starts == 1
    assert not any(kind == "error" for kind, data in events)
    assert [data["value"] for kind, data in events if kind == "state"].count("listening") == 3
    assert [data["value"] for kind, data in events if kind == "state"].count("thinking") == 1


class ScriptedSpeech:
    def __init__(self, outcomes: list[str]) -> None:
        self.outcomes = outcomes

    def transcribe(self, audio: np.ndarray, language: str) -> str:
        outcome = self.outcomes.pop(0)
        if outcome == "fail":
            raise RuntimeError("private provider detail")
        return outcome


def run_scripted(
    outcomes: list[str], wait=lambda preview, seconds, check: check(),
) -> tuple[Selector, list[tuple[str, dict]]]:
    host = Host()
    events: list[tuple[str, dict]] = []
    selector = Selector(host)
    speech = ScriptedSpeech(outcomes)

    def capture(check):
        if not speech.outcomes:
            preview.stop()
            check()
        return np.ones(1280, dtype=np.float32)

    preview = VoicePreview(host, OverlayBridge(lambda *_: None), lambda kind, data: events.append((kind, data)),
                           language="en", load=lambda: (speech, selector), capture=capture,
                           wait=lambda seconds, check: wait(preview, seconds, check))
    preview.start()
    preview._thread.join(2)

    assert not preview._thread.is_alive()
    assert host.watcher.starts == 1
    return selector, events


def error_reasons(events: list[tuple[str, dict]]) -> list[str]:
    return [data["reason"] for kind, data in events if kind == "error"]


def test_one_transcription_failure_keeps_the_session_for_the_next_command() -> None:
    selector, events = run_scripted(["fail", "Press Save"])

    assert len(selector.requests) == 1
    assert error_reasons(events) == ["windows_preview_transcription"]


def test_the_third_consecutive_technical_failure_ends_the_session() -> None:
    selector, events = run_scripted(["fail", "fail", "fail", "Press Save"])

    assert selector.requests == []
    assert error_reasons(events) == ["windows_preview_transcription"] * 3
    assert events[-1] == ("state", {"value": "idle", "failed": True})


def test_a_working_turn_forgets_earlier_technical_failures() -> None:
    selector, events = run_scripted(["fail", "fail", "Press Save", "fail", "fail", "Press Save"])

    assert len(selector.requests) == 2
    assert events[-1] == ("state", {"value": "idle", "failed": False})


def test_stop_during_a_retry_wait_refuses_the_next_utterance() -> None:
    def stop_while_waiting(preview, seconds, check):
        preview.stop()
        check()

    selector, events = run_scripted(["fail", "Press Save"], wait=stop_while_waiting)

    assert selector.requests == []
    assert events[-1] == ("state", {"value": "idle", "failed": False})


