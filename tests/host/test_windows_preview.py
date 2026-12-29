from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from runtime import wire
from runtime.actions import Action
from runtime.host.windows.geometry import Geometry, Rectangle
from runtime.host.windows.actions import WindowsActions
from runtime.host.windows.preview import VoicePreview, select_target
from runtime.host.windows.preview_audio import MAX_CHUNKS, collect, normalize_chunk
from runtime.host.windows.preview_screen import PreviewReader, project_screen
from runtime.host.windows.schema import FocusTarget, FocusedElement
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


class Diagnostics:
    def __init__(self) -> None:
        self.tree = TREE
        self.geometry = GEOMETRY
        self.focus = TARGET
        self.refuse = False
        self.input_enabled = False
        self.clicks: list[dict[str, object]] = []

    def is_input_enabled_in_dll(self) -> bool:
        return self.input_enabled

    def click_target(self, payload: dict[str, object]) -> None:
        self.clicks.append(payload)

    def read_tree(self) -> ForegroundTree:
        if self.refuse:
            raise OSError("native refusal")
        return self.tree

    def read_geometry(self) -> Geometry:
        return self.geometry

    def read_focused(self) -> FocusedElement:
        if self.refuse:
            raise OSError("native refusal")
        return FocusedElement(self.focus, 50004)


def test_snapshot_keeps_only_verified_named_visible_controls_and_scales_once() -> None:
    screen = project_screen(TREE, GEOMETRY)

    assert screen.snapshot.window == ""
    assert len(screen.snapshot.elements) == 1
    element = screen.snapshot.get(3)
    assert (element.label, element.role, element.kind) == ("Save", "AXButton", "button")
    assert element.frame == [320.0, 400.0, 160.0, 40.0]
    assert element.handle is None


@pytest.mark.parametrize("scale", [100, 125, 150])
def test_reader_rechecks_exact_identity_and_geometry(scale: int) -> None:
    diagnostics = Diagnostics()
    diagnostics.geometry = replace(GEOMETRY, scale_percent=scale)
    reader = PreviewReader(diagnostics)
    screen = reader.capture()
    frame = reader.confirm(screen, 3)
    assert np.allclose(np.array(frame) * scale / 100, [400, 500, 200, 50])
    diagnostics.tree = replace(TREE, nodes=(*TREE.nodes[:2], replace(TREE.nodes[2], name="Changed"), *TREE.nodes[3:]))
    with pytest.raises(PermissionError, match="target changed"):
        reader.confirm(screen, 3)


def test_preview_rejects_mixed_monitors_refusals_and_changed_focus() -> None:
    diagnostics = Diagnostics()
    reader = PreviewReader(diagnostics)
    diagnostics.geometry = replace(GEOMETRY, virtual_physical=Rectangle(-1920, 0, 1920, 1080))
    with pytest.raises(PermissionError, match="one display"):
        reader.capture()
    diagnostics.geometry = GEOMETRY
    diagnostics.focus = replace(TARGET, hwnd=99)
    with pytest.raises(PermissionError, match="foreground changed"):
        reader.capture()
    diagnostics.refuse = True
    with pytest.raises(OSError, match="native refusal"):
        reader.capture()


@pytest.mark.parametrize("actions", [[], [Action("wait")], [Action("type", target=3, text="secret")],
    [Action("press", target=3), Action("press", target=4)], [Action("key", text="enter")]])
def test_preview_only_marks_a_single_checked_press(actions: list[Action]) -> None:
    assert select_target(actions) is None


@pytest.mark.parametrize("rate", [16000, 44100, 48000])
def test_native_rate_conversion(rate: int) -> None:
    native = np.full(round(rate * 0.08), 0.25, dtype=np.float32)
    normalized = normalize_chunk(native, rate)
    assert normalized.shape == (1280,)
    assert normalized.dtype == np.float32
    assert np.allclose(normalized, 0.25)


def test_capture_is_bounded_and_silence_is_not_transcribed() -> None:
    checks = []
    chunks = [np.full(1280, 0.03, dtype=np.float32)] * (MAX_CHUNKS + 5)
    assert collect(chunks, lambda: checks.append(True)).size == MAX_CHUNKS * 1280
    assert len(checks) > 1
    assert collect([np.zeros(1280, dtype=np.float32)] * MAX_CHUNKS, lambda: None).size == 0


class Watcher:
    def __init__(self, can_start: bool) -> None:
        self.can_start = can_start
        self.stopped = False
        self.escape_detected = False
        self.is_healthy = can_start
        self.generation = 7 if can_start else None

    def start(self) -> bool:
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
    preview = VoicePreview(host, OverlayBridge(records.append), lambda kind, data: events.append((kind, data)),
                           language="en", load=lambda: (Speech(), selector),
                           capture=lambda check: audio, wait=immediate_wait)
    preview.start()
    preview._thread.join(2)
    assert not preview._thread.is_alive()
    assert host.watcher.stopped
    return records, events


def test_voice_to_selector_to_wire_overlay_never_executes_or_leaks_transcript() -> None:
    host = Host()
    selector = Selector(host)
    records, events = run_preview(host, selector, np.ones(1280, dtype=np.float32))
    rings = [record for record in records if isinstance(record, wire.Overlay) and record.op == "ring"]
    assert len(rings) == 1
    assert rings[0].frame == (320.0, 400.0, 160.0, 40.0)
    assert selector.requests == [("en", "Press Save", "Save")]
    assert ("transcript", {"text": "•••", "lang": "en"}) in events
    assert "Press Save" not in str(records + events)
    assert "private window title" not in str(records + events)
    assert events[-1] == ("state", {"value": "idle", "failed": False})
    assert host.diagnostics.clicks == []


def test_opted_in_voice_rechecks_button_after_showing_overlay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.diagnostics.input_enabled = True
    records, _ = run_preview(host, Selector(host), np.ones(1280, dtype=np.float32))

    assert any(isinstance(record, wire.Overlay) and record.op == "ring" for record in records)
    assert host.diagnostics.clicks == [{
        "generation": 7,
        "focus": {"hwnd": 10, "focus_hwnd": 12, "pid": 13, "runtime_id": [42, 12]},
        "runtime_id": [42, 15],
        "bounds_physical": {"left": 400, "top": 500, "right": 600, "bottom": 550},
    }]


def test_opted_in_voice_keeps_preview_when_dll_has_no_input(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()

    run_preview(host, Selector(host), np.ones(1280, dtype=np.float32))

    assert host.diagnostics.clicks == []


def test_escape_after_overlay_refuses_click(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.diagnostics.input_enabled = True
    records: list[object] = []
    preview = VoicePreview(host, OverlayBridge(records.append), lambda *_: None,
                           language="en", load=lambda: (Speech(), Selector(host)),
                           capture=lambda check: np.ones(1280, dtype=np.float32),
                           wait=lambda seconds, check: preview.stop() if seconds < 1 else check())

    preview.start()
    preview._thread.join(2)

    assert any(isinstance(record, wire.Overlay) and record.op == "ring" for record in records)
    assert host.diagnostics.clicks == []


def test_changed_button_before_native_delivery_refuses_click(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.diagnostics.input_enabled = True
    screen = host.preview_reader.capture()
    host.diagnostics.tree = replace(TREE, nodes=(*TREE.nodes[:2], replace(TREE.nodes[2], name="Moved"),
                                                 *TREE.nodes[3:]))

    with pytest.raises(PermissionError, match="target changed"):
        host.actions.click(screen, 3, 7)

    assert host.diagnostics.clicks == []


@pytest.mark.parametrize("case", ["changed", "no_speech", "guard"])
def test_voice_preview_refuses_stale_target_silence_or_unavailable_hook(case: str) -> None:
    host = Host(case != "guard")
    selector = Selector(host, should_move=case == "changed")
    audio = np.zeros(0, dtype=np.float32) if case == "no_speech" else np.ones(1280, dtype=np.float32)
    records, events = run_preview(host, selector, audio)
    assert not any(isinstance(record, wire.Overlay) and record.op == "ring" for record in records)
    assert events[-1][0] == "state"
    reason = {"changed": "focus_changed", "no_speech": "no_speech", "guard": "stop_guard"}[case]
    assert any(kind == "error" and data["reason"] == "windows_preview_" + reason for kind, data in events)
    if case != "changed":
        assert not selector.requests


def test_cancel_during_cpu_decode_discards_the_result() -> None:
    host = Host()
    selector = Selector(host)
    records = []
    events = []

    class CancelledSpeech:
        def transcribe(self, audio: np.ndarray, language: str) -> str:
            preview.stop()
            return "Press Save"

    preview = VoicePreview(host, OverlayBridge(records.append), lambda kind, data: events.append((kind, data)),
                           language="en", load=lambda: (CancelledSpeech(), selector),
                           capture=lambda check: np.ones(1280, dtype=np.float32), wait=immediate_wait)
    preview.start()
    preview._thread.join(2)
    assert not preview._thread.is_alive()
    assert not selector.requests
    assert not any(isinstance(record, wire.Overlay) and record.op == "ring" for record in records)
    assert host.watcher.stopped


def test_server_start_sends_preview_over_the_existing_wire() -> None:
    import io
    import json

    from runtime.server import Server

    host = Host()
    selector = Selector(host)
    records = io.StringIO()
    services = []

    class Settings:
        def read(self):
            return wire.Settings(language="en")

    def factory(**kwargs):
        preview = VoicePreview(host, kwargs["overlay"], kwargs["on_event"],
                               language=kwargs["lang"], load=lambda: (Speech(), selector),
                               capture=lambda check: np.ones(1280, dtype=np.float32), wait=immediate_wait)
        services.append(preview)
        return preview

    server = Server(factory, [], records, settings=Settings(), presence=lambda: None)
    server._handle('{"v":1,"type":"start"}')
    assert len(services) == 1
    services[0]._thread.join(2)
    assert not services[0]._thread.is_alive()
    events = [json.loads(line) for line in records.getvalue().splitlines()]
    assert any(event["type"] == "state" and event["value"] == "listening" for event in events)
    assert any(event["type"] == "overlay" and event["op"] == "ring" for event in events)
    assert not any(event["type"] == "action" for event in events)
    assert all("Press Save" not in str(event) for event in events)
    server._handle('{"v":1,"type":"stop"}')
    assert services[0].stop_flag.is_set()


def test_verified_escape_reports_stopped_and_never_shows_a_result() -> None:
    host = Host()
    selector = Selector(host)
    records, events = [], []

    def capture(check):
        host.watcher.escape_detected = True
        preview.stop()
        check()

    preview = VoicePreview(host, OverlayBridge(records.append), lambda kind, data: events.append((kind, data)),
                           language="en", load=lambda: (Speech(), selector),
                           capture=capture, wait=immediate_wait)
    preview.start()
    preview._thread.join(2)
    assert not preview._thread.is_alive()
    assert events[-1] == ("state", {"value": "stopped", "failed": False})
    assert not selector.requests
    assert not any(isinstance(record, wire.Overlay) and record.op == "ring" for record in records)
