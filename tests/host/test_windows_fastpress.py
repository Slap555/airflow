from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from runtime import wire
from runtime.actions import Action
from runtime.host.windows.fastpress import quick_target
from runtime.host.windows.preview import VoicePreview
from runtime.host.windows.preview_screen import project_screen
from runtime.host.windows.preview_setup import DeferredSelector, copy
from runtime.overlaybridge import OverlayBridge
from tests.support.windows_preview import GEOMETRY, TREE, Host, immediate_wait


@pytest.mark.parametrize(("language", "utterance", "label"), [
    ("es", "Pulsa el botón siete", "7"),
    ("es", "Por favor presiona el siete", "Siete"),
    ("es", "Pulsa el botón más", "+"),
    ("en", "Please press seven", "Seven"),
    ("en", "Click on the button plus", "Plus"),
])
def test_known_button_is_found_without_inference(language: str, utterance: str, label: str) -> None:
    tree = replace(TREE, nodes=(*TREE.nodes[:2], replace(TREE.nodes[2], name=label), *TREE.nodes[3:]))
    screen = project_screen(tree, GEOMETRY)

    assert quick_target(utterance, screen.snapshot, copy(language)) == 3


def test_ambiguous_disabled_or_multi_command_button_uses_the_selector() -> None:
    tree = replace(TREE, nodes=(*TREE.nodes[:2], replace(TREE.nodes[2], name="7"), *TREE.nodes[3:]))
    screen = project_screen(tree, GEOMETRY)
    duplicated = replace(tree, nodes=(*tree.nodes, replace(tree.nodes[2], runtime_id=(42, 99))))

    assert quick_target("Pulsa el siete", project_screen(duplicated, GEOMETRY).snapshot, copy("es")) is None
    assert quick_target("Pulsa el siete y abre Edge", screen.snapshot, copy("es")) is None
    assert quick_target("¿Qué ves en el botón siete?", screen.snapshot, copy("es")) is None
    assert quick_target("Pulsa el siete", project_screen(replace(
        tree, nodes=(*tree.nodes[:2], replace(tree.nodes[2], enabled=False), *tree.nodes[3:])),
        GEOMETRY).snapshot, copy("es")) is None


def test_fast_route_preserves_overlay_and_native_input_opt_in() -> None:
    host = Host()
    host.diagnostics.tree = replace(TREE, nodes=(*TREE.nodes[:2], replace(TREE.nodes[2], name="7"), *TREE.nodes[3:]))
    records = []
    captures = 0

    class Speech:
        def transcribe(self, audio, language):
            return "Pulsa el botón siete"

    def load_selector():
        raise AssertionError("fast route must not load the selector")

    def capture(check):
        nonlocal captures
        captures += 1
        if captures == 2:
            preview.stop()
            check()
        return np.ones(1280, dtype=np.float32)

    preview = VoicePreview(host, OverlayBridge(records.append), lambda *_: None, language="es",
                           load=lambda: (Speech(), DeferredSelector(load_selector)),
                           capture=capture, wait=immediate_wait)
    preview.start()
    preview._thread.join(2)

    assert any(isinstance(record, wire.Overlay) and record.op == "ring" for record in records)
    assert host.diagnostics.clicks == host.diagnostics.visual_clicks == []


def test_deferred_selector_loads_once_only_after_a_model_route() -> None:
    calls = []

    class Selector:
        last = "checked"

        def prime(self, snapshot):
            return 1.0

        def plan(self, language, transcript, snapshot, history):
            yield Action("press", target=3)

    def load_selector():
        calls.append("load")
        return Selector()

    selector = DeferredSelector(load_selector)
    snapshot = project_screen(TREE, GEOMETRY).snapshot
    assert selector.last is None
    assert calls == []

    assert selector.prime(snapshot) == 1.0
    assert list(selector.plan("en", "Press Save", snapshot, [])) == [Action("press", target=3)]
    assert selector.prime(snapshot) == 1.0
    assert selector.last == "checked"
    assert calls == ["load"]
