from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from runtime import wire
from runtime.host.windows.fastscroll import ScrollDecision, quick_scroll
from runtime.host.windows.preview import PreviewCancelled, VoicePreview
from runtime.host.windows.preview_screen import project_screen
from runtime.host.windows.preview_setup import DeferredSelector, copy
from runtime.host.windows.preview_visual import show_scroll
from runtime.overlaybridge import OverlayBridge
from tests.support.windows_preview import GEOMETRY, TREE, Host, immediate_wait

PUBLIC = replace(TREE, redacted_subtrees=0)
SCREEN = project_screen(PUBLIC, GEOMETRY)


@pytest.mark.parametrize(("language", "utterance", "delta"), [
    ("es", "Desplázate hacia abajo", -120),
    ("es", "Sube", 120),
    ("en", "Scroll down", -120),
    ("en", "Please scroll up", 120),
])
def test_local_scroll_routes_exact_speech_without_a_model(language: str, utterance: str, delta: int) -> None:
    assert quick_scroll(utterance, SCREEN, copy(language)) == ScrollDecision((500, 400), delta)


def test_local_scroll_refuses_compound_question_redacted_or_unbounded_window() -> None:
    assert quick_scroll("Desplaza hacia abajo y escribe algo", SCREEN, copy("es")) is None
    assert quick_scroll("¿Puedes desplazar hacia abajo?", SCREEN, copy("es")) is None
    assert quick_scroll("Desplaza hacia abajo", project_screen(TREE, GEOMETRY), copy("es")) is None
    unbounded = replace(PUBLIC, nodes=(replace(PUBLIC.nodes[0], bounds_physical=None), *PUBLIC.nodes[1:]))
    assert quick_scroll("Desplaza hacia abajo", project_screen(unbounded, GEOMETRY), copy("es")) is None


def test_local_scroll_preserves_preview_without_input_opt_in() -> None:
    host = Host()
    host.diagnostics.tree = PUBLIC
    records = []
    turns = 0

    class Speech:
        def transcribe(self, _audio, _language):
            return "Desplázate hacia abajo"

    def capture(check):
        nonlocal turns
        turns += 1
        if turns == 2:
            preview.stop()
            check()
        return np.ones(1280, dtype=np.float32)

    preview = VoicePreview(host, OverlayBridge(records.append), lambda *_: None, language="es",
                           load=lambda: (Speech(), DeferredSelector(lambda: pytest.fail("model loaded"))),
                           capture=capture, wait=immediate_wait)
    preview.start()
    preview._thread.join(2)

    assert any(isinstance(record, wire.Overlay) and record.op == "ring" for record in records)
    assert host.diagnostics.visual_scrolls == []


def test_local_scroll_reaches_native_action_without_loading_qwen(monkeypatch) -> None:
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.diagnostics.input_enabled = True
    host.diagnostics.tree = PUBLIC
    turns = 0

    class Speech:
        def transcribe(self, _audio, _language):
            return "Scroll down"

    def capture(check):
        nonlocal turns
        turns += 1
        if turns == 2:
            preview.stop()
            check()
        return np.ones(1280, dtype=np.float32)

    preview = VoicePreview(host, OverlayBridge(lambda _: None), lambda *_: None, language="en",
                           load=lambda: (Speech(), DeferredSelector(lambda: pytest.fail("model loaded"))),
                           capture=capture, wait=immediate_wait)
    preview.start()
    preview._thread.join(2)

    assert turns == 2
    assert len(host.diagnostics.visual_scrolls) == 1
    assert host.diagnostics.visual_scrolls[0]["delta"] == -120


def test_opted_in_scroll_sends_window_identity_and_one_step(monkeypatch) -> None:
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.diagnostics.input_enabled = True
    host.diagnostics.tree = PUBLIC

    host.actions.scroll_visual(SCREEN, ScrollDecision((500, 400), -120), 7)

    assert host.diagnostics.visual_scrolls == [{
        "target": {"generation": 7, "hwnd": 10, "frame_pid": 13,
                   "root_runtime_id": [42, 10],
                   "window_bounds": {"left": 0, "top": 0, "right": 1000, "bottom": 800},
                   "x": 500, "y": 400}, "delta": -120,
    }]


def test_double_escape_before_wheel_delivery_cancels_without_input(monkeypatch) -> None:
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.diagnostics.input_enabled = True
    host.diagnostics.tree = PUBLIC
    records = []

    def cancel(_seconds, check):
        preview.stop()
        check()

    preview = VoicePreview(host, OverlayBridge(records.append), lambda *_: None,
                           language="es", wait=cancel)

    with pytest.raises(PreviewCancelled):
        show_scroll(preview, SCREEN, ScrollDecision((500, 400), -120), copy("es"), host.watcher)

    assert any(isinstance(record, wire.Overlay) and record.op == "ring" for record in records)
    assert host.diagnostics.visual_scrolls == []


@pytest.mark.parametrize("restriction", ["elevated", "ui_access", "password", "changed", "generation", "distance"])
def test_visual_scroll_refuses_unsafe_or_unarmed_delivery(monkeypatch, restriction: str) -> None:
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.diagnostics.input_enabled = True
    host.diagnostics.tree = PUBLIC
    screen = SCREEN
    generation = 7
    decision = ScrollDecision((500, 400), -120)
    if restriction == "elevated":
        host.diagnostics.restricted = True
    elif restriction == "ui_access":
        host.diagnostics.ui_access = True
    elif restriction == "password":
        screen = project_screen(TREE, GEOMETRY)
    elif restriction == "changed":
        host.diagnostics.tree = replace(PUBLIC, nodes=(replace(PUBLIC.nodes[0], runtime_id=(42, 99)),
                                                       *PUBLIC.nodes[1:]))
    elif restriction == "generation":
        generation = None
    elif restriction == "distance":
        decision = ScrollDecision((500, 400), 240)

    with pytest.raises(PermissionError):
        host.actions.scroll_visual(screen, decision, generation)

    assert host.diagnostics.visual_scrolls == []
