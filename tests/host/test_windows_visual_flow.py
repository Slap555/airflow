from __future__ import annotations

from dataclasses import replace

import numpy as np

from runtime.actions import Action
from runtime.host.windows.preview import VoicePreview
from runtime.host.windows.preview_screen import project_screen
from runtime.overlaybridge import OverlayBridge
from tests.support.windows_preview import GEOMETRY, PINNED, PINNED_TREE, TARGET, TREE, Host, Selector, Speech, immediate_wait


def test_screen_without_named_controls_remains_available_for_visual_routing() -> None:
    tree = replace(TREE, nodes=TREE.nodes[:2])

    screen = project_screen(tree, GEOMETRY)

    assert screen.snapshot.elements == []


def test_verified_foreground_button_uses_existing_pinned_invoke_contract(monkeypatch) -> None:
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.diagnostics.input_enabled = True
    host.diagnostics.pin_window = lambda hwnd, pid: PINNED
    screen = host.preview_reader.capture()

    pinned = host.preview_reader.pin_button(screen, 3)

    assert pinned is not None
    host.actions.invoke(*pinned, generation=7)
    assert host.diagnostics.invocations[0]["runtime_id"] == list(TREE.nodes[2].runtime_id)
    assert host.diagnostics.clicks == []


def test_voice_action_prefers_invoke_and_keeps_listening(monkeypatch) -> None:
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.diagnostics.input_enabled = True
    host.diagnostics.pin_window = lambda hwnd, pid: PINNED
    captures = 0

    def capture(check):
        nonlocal captures
        captures += 1
        if captures == 2:
            preview.stop()
            check()
        return np.ones(1280, dtype=np.float32)

    preview = VoicePreview(host, OverlayBridge(lambda *_: None), lambda *_: None, language="en",
                           load=lambda: (Speech(), Selector(host)), capture=capture, wait=immediate_wait)
    preview.start()
    preview._thread.join(2)

    assert captures == 2
    assert len(host.diagnostics.invocations) == 1
    assert host.diagnostics.clicks == []


def test_foreground_pin_refuses_restricted_window_and_falls_back_only_to_guarded_click(monkeypatch) -> None:
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.diagnostics.input_enabled = True
    host.diagnostics.restricted = True
    host.diagnostics.pin_window = lambda *_: (_ for _ in ()).throw(AssertionError("unsafe pin"))

    assert host.preview_reader.pin_button(host.preview_reader.capture(), 3) is None
    assert host.diagnostics.invocations == host.diagnostics.clicks == []


def test_foreground_pin_rejects_changed_button_geometry_and_releases_identity() -> None:
    host = Host()
    host.diagnostics.pin_window = lambda hwnd, pid: PINNED
    host.diagnostics.read_pinned_tree = lambda: replace(
        PINNED_TREE, nodes=(*TREE.nodes[:2], replace(TREE.nodes[2], bounds_physical=(1, 2, 3, 4)),
                            *TREE.nodes[3:]))

    assert host.preview_reader.pin_button(host.preview_reader.capture(), 3) is None
    assert host.preview_reader.pinned is None
    assert host.diagnostics.unpinned


def test_voice_action_reads_the_new_foreground_after_speaking() -> None:
    host = Host()
    selector = Selector(host)
    events = []
    captures = 0
    new_target = replace(TARGET, hwnd=99)

    def capture(check):
        nonlocal captures
        captures += 1
        if captures == 1:
            host.diagnostics.tree = replace(TREE, target=new_target)
            host.diagnostics.geometry = replace(GEOMETRY, target=new_target)
            host.diagnostics.focus = new_target
        else:
            preview.stop()
            check()
        return np.ones(1280, dtype=np.float32)

    preview = VoicePreview(host, OverlayBridge(lambda *_: None), lambda kind, data: events.append((kind, data)),
                           language="en", load=lambda: (Speech(), selector), capture=capture, wait=immediate_wait)
    preview.start()
    preview._thread.join(2)

    assert len(selector.requests) == 1
    assert not any(kind == "error" for kind, _ in events)


def test_voice_replans_on_current_window_if_focus_changes_during_selection() -> None:
    host = Host()
    new_target = replace(TARGET, hwnd=99)
    events = []
    captures = 0

    class ChangingSelector(Selector):
        def plan(self, language, transcript, snapshot, history):
            self.requests.append((language, transcript, snapshot.get(3).label))
            if len(self.requests) == 1:
                host.diagnostics.tree = replace(TREE, target=new_target)
                host.diagnostics.geometry = replace(GEOMETRY, target=new_target)
                host.diagnostics.focus = new_target
            yield Action("press", target=3)

    selector = ChangingSelector(host)

    def capture(check):
        nonlocal captures
        captures += 1
        if captures == 2:
            preview.stop()
            check()
        return np.ones(1280, dtype=np.float32)

    preview = VoicePreview(host, OverlayBridge(lambda *_: None), lambda kind, data: events.append((kind, data)),
                           language="en", load=lambda: (Speech(), selector), capture=capture, wait=immediate_wait)
    preview.start()
    preview._thread.join(2)

    assert len(selector.requests) == 2
    assert not any(kind == "error" for kind, _ in events)
