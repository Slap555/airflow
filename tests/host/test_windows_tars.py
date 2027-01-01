from __future__ import annotations

from dataclasses import replace

import pytest

from runtime.host.windows.preview_screen import project_screen
from runtime.host.windows.tars import ask, capture_window, decision, selected_button, VisualAnswer, VisualDecision
from tests.support.windows_preview import GEOMETRY, TREE, Host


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


def test_visual_click_accepts_an_unmatched_point_inside_the_verified_window() -> None:
    assert decision("Action: click(start_box='(100,120)')", SCREEN) == VisualDecision((100, 96), None)
    assert decision("Action: click(start_box='(1001,650)')", SCREEN) is None
    assert decision("Action: type(content='password')", SCREEN) is None


def test_visual_question_returns_only_one_short_answer() -> None:
    assert decision("Action: finished(content='Hay siete botones')", SCREEN) == VisualAnswer("Hay siete botones")
    assert decision("Action: finished(content='" + "a" * 181 + "')", SCREEN) is None
    assert decision("Action: finished(content='answer')\nAction: click(start_box='(1,1)')", SCREEN) is None


def test_opted_in_visual_click_sends_current_window_identity_and_physical_point(monkeypatch) -> None:
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.diagnostics.input_enabled = True
    public = replace(SCREEN, tree=replace(TREE, redacted_subtrees=0))
    host.diagnostics.tree = public.tree

    host.actions.click_visual(public, VisualDecision((100, 96), None), 7)

    assert host.diagnostics.visual_clicks == [{
        "generation": 7, "hwnd": 10, "frame_pid": 13, "root_runtime_id": [42, 10],
        "window_bounds": {"left": 0, "top": 0, "right": 1000, "bottom": 800}, "x": 100, "y": 96,
    }]


def test_visual_click_refuses_disabled_input_or_changed_window(monkeypatch) -> None:
    host = Host()
    visual = VisualDecision((100, 96), None)
    with pytest.raises(PermissionError, match="not armed"):
        host.actions.click_visual(SCREEN, visual, 7)

    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.diagnostics.input_enabled = True
    host.diagnostics.tree = replace(TREE, nodes=(replace(TREE.nodes[0], runtime_id=(42, 99)), *TREE.nodes[1:]))
    with pytest.raises(PermissionError):
        host.actions.click_visual(SCREEN, visual, 7)
    assert host.diagnostics.visual_clicks == []


def test_visual_click_refuses_an_elevated_target_even_with_input_opt_in(monkeypatch) -> None:
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.diagnostics.input_enabled = True
    host.diagnostics.restricted = True
    public = replace(SCREEN, tree=replace(TREE, redacted_subtrees=0))
    host.diagnostics.tree = public.tree

    with pytest.raises(PermissionError, match="security"):
        host.actions.click_visual(public, VisualDecision((100, 96), None), 7)

    assert host.diagnostics.visual_clicks == []


def test_visual_click_propagates_native_hit_test_refusal_without_retrying_input(monkeypatch) -> None:
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.diagnostics.input_enabled = True
    public = replace(SCREEN, tree=replace(SCREEN.tree, redacted_subtrees=0))

    def refuse(_payload):
        raise OSError("visual point UIA branch rejected")

    host.diagnostics.click_visual = refuse
    with pytest.raises(OSError):
        host.actions.click_visual(public, VisualDecision((100, 96), None), 7)
    assert host.diagnostics.clicks == []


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

    assert target == VisualDecision((500, 520), 3)
    assert calls[0][1]["headers"] == {"Modal-Key": "test-key", "Modal-Secret": "test-secret"}
    assert calls[0][1]["json"]["model"] == "ByteDance-Seed/UI-TARS-1.5-7B"
    assert calls[1] == "confirm"


def test_visual_question_returns_text_but_ignores_click(monkeypatch) -> None:
    monkeypatch.setenv("AIRFLOW_UI_TARS_ENABLED", "1")
    monkeypatch.setenv("AIRFLOW_CLOUD", "on")
    monkeypatch.setenv("MODAL_KEY", "test-key")
    monkeypatch.setenv("MODAL_SECRET", "test-secret")

    class Reader:
        def confirm_window(self, screen):
            return None

    class Response:
        def __init__(self, content):
            self.content = content

        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": self.content}}]}

    text = ask(SCREEN, Reader(), "¿Qué ves?", lambda: None,
               post=lambda *args, **kwargs: Response("Veo una ventana con un botón."),
               capture=lambda *_: b"png", question=True)
    click = ask(SCREEN, Reader(), "¿Qué ves?", lambda: None,
                post=lambda *args, **kwargs: Response("Action: click(start_box='(500,650)')"),
                capture=lambda *_: b"png", question=True)

    assert text == VisualAnswer("Veo una ventana con un botón.")
    assert click is None
