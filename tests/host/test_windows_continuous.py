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
    assert any(kind == "error" and data["reason"] == "windows_preview_no_speech" for kind, data in events)
    assert [data["value"] for kind, data in events if kind == "state"].count("listening") == 3


