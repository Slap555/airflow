from __future__ import annotations

from dataclasses import replace

import pytest

from runtime.host.windows.preview_screen import project_screen
from runtime.host.windows.tars import ask, capture_window, selected_button
from tests.support.windows_preview import GEOMETRY, TREE


SCREEN = project_screen(TREE, GEOMETRY)


@pytest.mark.parametrize("raw", [
    "Action: click(start_box='(500,650)')",
    "Thought: button\nAction: click(start_box='<|box_start|>(500,650)<|box_end|>')",
])
def test_visual_point_selects_only_verified_uia_button(raw: str) -> None:
    assert selected_button(raw, SCREEN) == 3


@pytest.mark.parametrize("raw", [
    "Action: type(content='password')", "Action: click(start_box='(1001,650)')",
    "Action: click(start_box='(500,800)')", "Action: click(start_box='(100,120)')",
    "Action: click(start_box='(500,650)')\nAction: click(start_box='(500,650)')",
])
def test_visual_reply_cannot_inject_input_or_unverified_coordinates(raw: str) -> None:
    assert selected_button(raw, SCREEN) is None


def test_visual_request_requires_cloud_opt_in_before_capture(monkeypatch) -> None:
    monkeypatch.delenv("AIRFLOW_UI_TARS_ENABLED", raising=False)
    captured = []

    with pytest.raises(PermissionError):
        ask(SCREEN, None, "click Save", lambda: None, capture=lambda *_: captured.append(1))

    assert captured == []


def test_redacted_window_is_never_captured() -> None:
    private = replace(SCREEN, tree=replace(TREE, redacted_subtrees=1))

    with pytest.raises(PermissionError, match="redacted"):
        capture_window(private, None, grab=lambda **_: pytest.fail("screen read attempted"))


def test_visual_request_uses_modal_headers_and_never_exposes_them_in_reply(monkeypatch) -> None:
    monkeypatch.setenv("AIRFLOW_UI_TARS_ENABLED", "1")
    monkeypatch.setenv("AIRFLOW_CLOUD", "on")
    monkeypatch.setenv("MODAL_KEY", "test-key")
    monkeypatch.setenv("MODAL_SECRET", "test-secret")
    calls = []

    class Response:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"choices": [{"message": {"content": "Action: click(start_box='(500,650)')"}}]}

    class Reader:
        def confirm_window(self, screen) -> None:
            calls.append("confirm")

    def post(url, **kwargs):
        calls.append((url, kwargs))
        return Response()

    target = ask(SCREEN, Reader(), "click Save", lambda: None, post=post, capture=lambda *_: b"png")

    assert target == 3
    assert calls[0][1]["headers"] == {"Modal-Key": "test-key", "Modal-Secret": "test-secret"}
    assert calls[0][1]["json"]["model"] == "ByteDance-Seed/UI-TARS-1.5-7B"
    assert calls[1] == "confirm"
