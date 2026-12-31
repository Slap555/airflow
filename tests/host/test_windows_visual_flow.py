from __future__ import annotations

from dataclasses import replace

import numpy as np

from runtime.actions import Action
from runtime.host.windows.preview import VoicePreview
from runtime.host.windows.preview_screen import project_screen
from runtime.overlaybridge import OverlayBridge
from tests.support.windows_preview import GEOMETRY, TARGET, TREE, Host, Selector, Speech, immediate_wait


def test_screen_without_named_controls_remains_available_for_visual_routing() -> None:
    tree = replace(TREE, nodes=TREE.nodes[:2])

    screen = project_screen(tree, GEOMETRY)

    assert screen.snapshot.elements == []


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


