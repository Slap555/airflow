from __future__ import annotations

import pytest

from runtime.host.windows.diagnostics import WindowsDiagnostics
from runtime.host.windows.escape import NativeEscapeWatcher
from runtime.stop import GuardStop


class Observer:
    def __init__(self) -> None:
        self.generation: int | None = None
        self.state: dict = {}
        self.released = False

    def call(self, operation: str, payload: dict) -> object:
        if operation == "system.input_enabled":
            return False
        if operation == "guard.start":
            self.generation = 7
            return 7
        if operation == "guard.stop_owned":
            if payload["generation"] != self.state.get("generation", self.generation):
                raise OSError("generation changed")
            self.released = True
            self.generation = None
            return True
        assert operation == "guard.status"
        active = self.generation is not None
        return {"generation": self.generation, "installed": active, "heartbeat_recent": active,
                "stopped": not active, "escape_detected": False, "armed": active, **self.state}


def test_escape_watcher_latches_physical_stop_and_releases_owned_generation() -> None:
    observer = Observer()
    stop = GuardStop()
    events = []
    watcher = NativeEscapeWatcher(WindowsDiagnostics(observer), stop, 0.45, lambda: events.append("stop"))
    assert watcher.start()
    try:
        assert watcher.is_healthy
        observer.state = {"stopped": True, "escape_detected": True, "armed": False}
        watcher.poll()
        watcher.poll()
        assert stop.is_set()
        stop.clear()
        assert stop.is_set()
        assert not watcher.is_healthy
        assert events == ["stop"]
    finally:
        watcher.stop()
    assert observer.released


@pytest.mark.parametrize("state", [
    {"installed": False, "stopped": True, "armed": False},
    {"heartbeat_recent": False, "stopped": True, "armed": False},
    {"armed": 1},
    {"generation": 8},
])
def test_guard_loses_on_unknown_or_unhealthy_observer(state: dict) -> None:
    observer = Observer()
    stop = GuardStop()
    watcher = NativeEscapeWatcher(WindowsDiagnostics(observer), stop, 0.45, None)
    assert watcher.start()
    try:
        observer.state = state
        watcher.poll()
        assert not watcher.is_healthy
        stop.clear()
        assert stop.is_set()
    finally:
        watcher.stop()
    if state.get("generation") == 8:
        assert not observer.released


def test_existing_observer_is_not_stolen() -> None:
    observer = Observer()
    observer.generation = 3
    watcher = NativeEscapeWatcher(WindowsDiagnostics(observer), GuardStop(), 0.45, None)
    assert not watcher.start()
    watcher.stop()
    assert not observer.released
