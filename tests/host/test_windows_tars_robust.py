from __future__ import annotations

from dataclasses import replace

import httpx
import numpy as np
import pytest

from runtime import wire
from runtime.host.windows.preview import VoicePreview
from runtime.host.windows.preview_setup import copy
from runtime.host.windows.preview_screen import project_screen
from runtime.host.windows.preview_visual import show_visual
from runtime.host.windows.tars import VisualDecision, ask, decision
from runtime.overlaybridge import OverlayBridge
from tests.support.windows_preview import GEOMETRY, TREE, Host, immediate_wait


class Reader:
    def confirm_window(self, screen) -> None:
        return None


def reply(status: int, payload: object = None) -> httpx.Response:
    return httpx.Response(status, request=httpx.Request("POST", "https://example.invalid"),
                          json=payload if payload is not None else
                          {"choices": [{"message": {"content": "Action: click(start_box='(100,120)')"}}]})


@pytest.mark.parametrize("status", [502, 503, 504])
def test_visual_request_retries_one_cold_start_then_rechecks_window(monkeypatch, status: int) -> None:
    monkeypatch.setenv("AIRFLOW_UI_TARS_ENABLED", "1")
    monkeypatch.setenv("AIRFLOW_CLOUD", "on")
    monkeypatch.setenv("MODAL_KEY", "fake-key")
    monkeypatch.setenv("MODAL_SECRET", "fake-secret")
    responses = iter((reply(status), reply(200)))
    calls = []

    result = ask(project_screen(TREE, GEOMETRY), Reader(), "click Save",
                 lambda: calls.append("check"),
                 post=lambda *_args, **_kwargs: (calls.append("post"), next(responses))[1],
                 capture=lambda *_: b"png")

    assert result == VisualDecision((100, 96), None)
    assert calls.count("post") == 2
    assert calls.index("check") < calls.index("post")


@pytest.mark.parametrize("status", [401, 502])
def test_visual_request_stops_after_bounded_failure(monkeypatch, status: int) -> None:
    monkeypatch.setenv("AIRFLOW_UI_TARS_ENABLED", "1")
    monkeypatch.setenv("AIRFLOW_CLOUD", "on")
    monkeypatch.setenv("MODAL_KEY", "fake-key")
    monkeypatch.setenv("MODAL_SECRET", "fake-secret")
    calls = []

    def post(*_args, **_kwargs):
        calls.append(status)
        return reply(status)

    with pytest.raises(httpx.HTTPStatusError):
        ask(project_screen(TREE, GEOMETRY), Reader(), "click Save", lambda: None,
            post=post, capture=lambda *_: b"png")

    assert len(calls) == (2 if status == 502 else 1)


def test_cancel_during_cold_start_refuses_retry(monkeypatch) -> None:
    monkeypatch.setenv("AIRFLOW_UI_TARS_ENABLED", "1")
    monkeypatch.setenv("AIRFLOW_CLOUD", "on")
    monkeypatch.setenv("MODAL_KEY", "fake-key")
    monkeypatch.setenv("MODAL_SECRET", "fake-secret")
    checks = 0
    posts = []

    def check():
        nonlocal checks
        checks += 1
        if checks == 4:
            raise RuntimeError("stopped")

    def post(*_args, **_kwargs):
        posts.append(1)
        return reply(503)

    with pytest.raises(RuntimeError, match="stopped"):
        ask(project_screen(TREE, GEOMETRY), Reader(), "click Save", check,
            post=post, capture=lambda *_: b"png")

    assert posts == [1]


def test_visual_timeout_and_malformed_reply_never_yield_a_click(monkeypatch) -> None:
    monkeypatch.setenv("AIRFLOW_UI_TARS_ENABLED", "1")
    monkeypatch.setenv("AIRFLOW_CLOUD", "on")
    monkeypatch.setenv("MODAL_KEY", "fake-key")
    monkeypatch.setenv("MODAL_SECRET", "fake-secret")
    screen = project_screen(TREE, GEOMETRY)
    calls = []

    def timed_out(*_args, **_kwargs):
        calls.append("timeout")
        raise httpx.ReadTimeout("provider unavailable")

    with pytest.raises(httpx.ReadTimeout):
        ask(screen, Reader(), "click Save", lambda: None, post=timed_out, capture=lambda *_: b"png")
    with pytest.raises(ValueError, match="invalid visual provider reply"):
        ask(screen, Reader(), "click Save", lambda: None,
            post=lambda *_args, **_kwargs: reply(200, {"choices": []}), capture=lambda *_: b"png")

    assert calls == ["timeout"]
    assert decision("Action: click(start_box='(1000,120)')", screen) is None
    assert decision("Action: click(start_box='(100,1000)')", screen) is None


def test_visual_question_with_bad_provider_json_shows_safe_reply_and_keeps_listening(monkeypatch) -> None:
    monkeypatch.setenv("AIRFLOW_UI_TARS_ENABLED", "1")
    monkeypatch.setenv("AIRFLOW_CLOUD", "on")
    records = []
    events = []
    turns = 0

    class Speech:
        def transcribe(self, _audio, _language):
            return "¿Qué ves aquí?"

    def capture(check):
        nonlocal turns
        turns += 1
        if turns == 2:
            preview.stop()
            check()
        return np.ones(1280, dtype=np.float32)

    preview = VoicePreview(Host(), OverlayBridge(records.append),
                           lambda kind, payload: events.append((kind, payload)), language="es",
                           load=lambda: (Speech(), None), capture=capture, wait=immediate_wait,
                           ask_visual=lambda *_args, **_kwargs: (_ for _ in ()).throw(ValueError("private JSON")))
    preview.start()
    preview._thread.join(2)

    assert turns == 2
    assert any(isinstance(record, wire.Overlay) and record.text == copy("es")["unavailable_screen"]
               for record in records)
    assert not any(kind == "error" or "private" in str(payload) for kind, payload in events)


@pytest.mark.parametrize("percent", [100, 125, 150])
def test_visual_point_is_physical_and_overlay_mark_is_logical_at_each_dpi(percent: int) -> None:
    geometry = replace(GEOMETRY, scale_percent=percent)
    screen = project_screen(TREE, geometry)
    visual = decision("Action: click(start_box='(100,120)')", screen)
    records = []
    host = Host()
    preview = VoicePreview(host, OverlayBridge(records.append), lambda *_: None, wait=immediate_wait)

    show_visual(preview, screen, visual, {"suggested": "Ready"}, host.watcher)

    scale = percent / 100
    assert visual.point == (100, 96)
    assert next(record.frame for record in records if isinstance(record, wire.Overlay)
                and record.op == "ring") == ((100 / scale - 16), (96 / scale - 16), 32.0, 32.0)


@pytest.mark.parametrize("restricted", ["elevated", "ui_access", "password"])
def test_visual_click_refuses_restricted_target_without_native_delivery(monkeypatch, restricted: str) -> None:
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.diagnostics.input_enabled = True
    screen = project_screen(replace(TREE, redacted_subtrees=0), GEOMETRY)
    host.diagnostics.tree = screen.tree
    if restricted == "password":
        screen = replace(screen, tree=replace(screen.tree, redacted_subtrees=1))
    else:
        setattr(host.diagnostics, "restricted" if restricted == "elevated" else "ui_access", True)

    with pytest.raises(PermissionError):
        host.actions.click_visual(screen, VisualDecision((100, 96), None), 7)

    assert host.diagnostics.visual_clicks == []
