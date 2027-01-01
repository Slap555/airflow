from __future__ import annotations

import numpy as np
import pytest

from runtime.actions import Action
from runtime.host.windows.preview import VoicePreview, select_open
from runtime.overlaybridge import OverlayBridge
from tests.support.windows_preview import Host, PINNED, immediate_wait


class Apps:
    def __init__(self) -> None:
        self.opened: list[tuple[str, str]] = []

    def open(self, name: str, speech: str, check):
        check()
        self.opened.append((name, speech))
        return PINNED

    def resolve(self, name: str) -> tuple[str, str]:
        return name, "exact"


class Speech:
    def __init__(self) -> None:
        self.calls = 0

    def transcribe(self, audio: np.ndarray, language: str) -> str:
        self.calls += 1
        return "Open Calculator" if self.calls == 1 else "Press Save"


class Selector:
    def __init__(self) -> None:
        self.calls = 0

    def prime(self, snapshot) -> float:
        return 0.0

    def plan(self, language, transcript, snapshot, history):
        self.calls += 1
        yield Action("press", target=3)


@pytest.mark.parametrize("opted_in", [False, True])
def test_one_voice_session_opens_an_app_then_invokes_only_with_explicit_opt_in(
    monkeypatch: pytest.MonkeyPatch, opted_in: bool,
) -> None:
    if opted_in:
        monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    else:
        monkeypatch.delenv("AIRFLOW_ENABLE_SENDINPUT", raising=False)
    host = Host()
    host.diagnostics.input_enabled = True
    host.apps = Apps()
    speech, selector = Speech(), Selector()
    captured = 0

    def capture(check):
        nonlocal captured
        captured += 1
        if captured == 3:
            preview.stop()
            check()
        return np.ones(1280, dtype=np.float32)

    preview = VoicePreview(host, OverlayBridge(lambda _: None), lambda *_: None,
                           language="en", load=lambda: (speech, selector),
                           capture=capture, wait=immediate_wait)
    preview.start()
    preview._thread.join(2)

    assert not preview._thread.is_alive()
    assert host.apps.opened == ([("calculator", "Open Calculator")] if opted_in else [])
    assert selector.calls == 1
    assert len(host.diagnostics.invocations) == int(opted_in)
    if opted_in:
        assert host.diagnostics.invocations[0]["window"]["root_runtime_id"] == [42, 10]
    assert host.diagnostics.clicks == []
    assert host.diagnostics.unpinned == opted_in
    assert host.watcher.starts == 1


def test_open_action_rejects_extra_steps_and_nonmatching_verb() -> None:
    assert select_open([Action("open_app", text="Calculator"), Action("done")]) == "Calculator"
    assert select_open([Action("open_app", text="Calculator"), Action("press", target=1)]) is None
    assert select_open([Action("open_url", text="https://example.com")]) is None
