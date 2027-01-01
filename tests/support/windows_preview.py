from __future__ import annotations

from dataclasses import replace

import numpy as np

from runtime.actions import Action
from runtime.host.windows.actions import WindowsActions
from runtime.host.windows.geometry import Geometry, Rectangle
from runtime.host.windows.pinned import PinnedWindow
from runtime.host.windows.preview import VoicePreview
from runtime.host.windows.preview_screen import PreviewReader
from runtime.host.windows.schema import FocusTarget, FocusedElement, ForegroundSecurity, ProcessSecurity
from runtime.host.windows.tree import ForegroundTree, TreeNode
from runtime.overlaybridge import OverlayBridge
from runtime.snapshot import Snapshot
from runtime.stopflag import StopFlag

TARGET = FocusTarget(10, 12, 13, (42, 12))
MONITOR = Rectangle(0, 0, 1920, 1080)
GEOMETRY = Geometry(TARGET, 1, MONITOR, MONITOR, Rectangle(100, 100, 200, 140), 125)
TREE = ForegroundTree(TARGET, (
    TreeNode(None, (42, 10), 50032, "private window title", (0, 0, 1000, 800), True, False, False),
    TreeNode(0, TARGET.runtime_id, 50004, None, (100, 100, 200, 140), True, True, False),
    TreeNode(0, (42, 15), 50000, "Save", (400, 500, 600, 550), True, True, False),
    TreeNode(0, (42, 16), 50000, "Disabled", (400, 600, 600, 650), False, True, False),
    TreeNode(0, (42, 17), 50000, "Offscreen", (400, 700, 600, 750), True, True, True),
), 1)
PINNED = PinnedWindow(10, 13, (42, 10))
PINNED_TARGET = FocusTarget(10, 10, 13, (42, 10))
PINNED_TREE = replace(TREE, target=PINNED_TARGET)
PINNED_GEOMETRY = replace(GEOMETRY, target=PINNED_TARGET,
                          focus_physical=Rectangle(0, 0, 1000, 800))


class Diagnostics:
    def __init__(self) -> None:
        self.tree = TREE
        self.geometry = GEOMETRY
        self.focus = TARGET
        self.focus_control_type = 50004
        self.refuse = False
        self.input_enabled = False
        self.restricted = False
        self.ui_access = False
        self.clicks: list[dict[str, object]] = []
        self.visual_clicks: list[dict[str, object]] = []
        self.visual_scrolls: list[dict[str, object]] = []
        self.typed: list[dict[str, object]] = []
        self.refuse_text = False
        self.invocations: list[dict[str, object]] = []
        self.unpinned = False

    def is_input_enabled_in_dll(self) -> bool:
        return self.input_enabled

    def click_target(self, payload: dict[str, object]) -> None:
        self.clicks.append(payload)

    def click_visual(self, payload: dict[str, object]) -> None:
        self.visual_clicks.append(payload)

    def scroll_visual(self, payload: dict[str, object]) -> None:
        self.visual_scrolls.append(payload)

    def read_security(self) -> ForegroundSecurity:
        caller = ProcessSecurity(42, False, False, 0x2000)
        target = ProcessSecurity(13, self.restricted, self.ui_access, 0x3000 if self.restricted else 0x2000)
        return ForegroundSecurity(self.tree.target.hwnd, caller, target, not self.restricted and not self.ui_access)

    def type_target(self, payload: dict[str, object]) -> None:
        if self.refuse_text:
            raise OSError("native dictation refused")
        self.typed.append(payload)

    def invoke_target(self, payload: dict[str, object]) -> None:
        self.invocations.append(payload)

    def pin_window(self, hwnd: int, frame_pid: int) -> PinnedWindow:
        raise OSError("foreground pin unavailable in fake")

    def read_pinned_tree(self) -> ForegroundTree:
        if self.refuse:
            raise OSError("native refusal")
        return PINNED_TREE

    def read_pinned_geometry(self) -> Geometry:
        if self.refuse:
            raise OSError("native refusal")
        return PINNED_GEOMETRY

    def unpin_window(self) -> None:
        self.unpinned = True

    def read_tree(self) -> ForegroundTree:
        if self.refuse:
            raise OSError("native refusal")
        return self.tree

    def read_geometry(self) -> Geometry:
        return self.geometry

    def read_focused(self) -> FocusedElement:
        if self.refuse:
            raise OSError("native refusal")
        return FocusedElement(self.focus, self.focus_control_type)


class Watcher:
    def __init__(self, can_start: bool) -> None:
        self.can_start = can_start
        self.stopped = False
        self.escape_detected = False
        self.is_healthy = can_start
        self.generation = 7 if can_start else None
        self.starts = 0

    def start(self) -> bool:
        self.starts += 1
        return self.can_start

    def stop(self) -> None:
        self.stopped = True


class Guards:
    def __init__(self, watcher: Watcher) -> None:
        self.watcher = watcher

    def escape_watcher(self, stop: StopFlag, on_stop=None) -> Watcher:
        return self.watcher


class Host:
    def __init__(self, can_start: bool = True) -> None:
        self.diagnostics = Diagnostics()
        self.preview_reader = PreviewReader(self.diagnostics)
        self.actions = WindowsActions(self.diagnostics, self.preview_reader)
        self.watcher = Watcher(can_start)
        self.guards = Guards(self.watcher)


class Speech:
    def transcribe(self, audio: np.ndarray, language: str) -> str:
        assert audio.size > 0
        return "Press Save"


class Selector:
    def __init__(self, host: Host, should_move: bool = False) -> None:
        self.host = host
        self.should_move = should_move
        self.requests = []

    def prime(self, snapshot: Snapshot) -> float:
        return 0.0

    def plan(self, language: str, transcript: str, snapshot: Snapshot, history: list[str]):
        self.requests.append((language, transcript, snapshot.get(3).label))
        if self.should_move:
            self.host.diagnostics.focus = replace(TARGET, hwnd=99)
        yield Action("press", target=3)


def immediate_wait(seconds: float, check) -> None:
    check()


def run_preview(host: Host, selector: Selector, audio: np.ndarray):
    records: list[object] = []
    events = []
    captures = 0

    def capture(check):
        nonlocal captures
        if captures:
            preview.stop()
            check()
        captures += 1
        return audio

    def wait(seconds, check):
        if seconds == 1 and host.diagnostics.focus != TARGET:
            preview.stop()
        check()

    preview = VoicePreview(host, OverlayBridge(records.append), lambda kind, data: events.append((kind, data)),
                           language="en", load=lambda: (Speech(), selector),
                           capture=capture, wait=wait)
    preview.start()
    preview._thread.join(2)
    assert not preview._thread.is_alive()
    assert host.watcher.stopped
    assert host.watcher.starts == 1
    return records, events


