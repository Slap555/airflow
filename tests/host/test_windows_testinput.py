from __future__ import annotations

import pytest

from runtime.host.windows.bridge import Bridge
from runtime.host.windows.geometry import parse_geometry
from runtime.host.windows.host import WindowsHost
from runtime.host.windows.schema import FocusTarget
from runtime.host.windows.testinput import ControlledInput

TARGET = FocusTarget(1, 2, 3, (4,))
IDLE = {"generation": None, "installed": False, "heartbeat_recent": False,
        "stopped": True, "escape_detected": False, "armed": False}


class Transport:
    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled
        self.generation: int | None = None
        self.operations: list[str] = []
        self.fail_delivery = False

    def call(self, operation: str, payload: dict) -> object:
        self.operations.append(operation)
        if operation == "system.input_enabled":
            return self.enabled
        if operation == "guard.status":
            return IDLE if self.generation is None else {
                **IDLE, "generation": self.generation, "installed": True,
                "heartbeat_recent": True, "armed": True, "stopped": False}
        if operation == "guard.start_test":
            assert payload["enable_input"] is True
            assert payload["target"]["runtime_id"] == [4]
            self.generation = 7
            return 7
        if operation in ("guard.stop", "guard.stop_owned"):
            self.generation = None
            return True
        assert operation in ("input.text", "input.key", "input.mouse")
        assert payload["generation"] == 7
        if self.fail_delivery:
            raise OSError("native target changed")
        return True


def test_opt_in_is_explicit_and_default_bridge_never_delivers() -> None:
    transport = Transport()
    with pytest.raises(PermissionError):
        ControlledInput(transport).start(TARGET)
    assert transport.operations == []
    for operation in ("guard.start_test", "input.key", "input.text", "input.mouse"):
        with pytest.raises(PermissionError):
            Bridge().call(operation, {})


def test_opt_in_does_not_override_default_dll_or_host_gate() -> None:
    transport = Transport(False)
    with pytest.raises(PermissionError):
        ControlledInput(transport, enable_input=True).start(TARGET)
    assert transport.operations == ["system.input_enabled"]
    with pytest.raises(PermissionError):
        WindowsHost(Bridge(enable_test_input=True)).input


def test_refused_delivery_releases_generation_and_cannot_restart_implicitly() -> None:
    transport = Transport()
    session = ControlledInput(transport, enable_input=True)
    session.start(TARGET)
    session.text("hello")
    transport.fail_delivery = True
    with pytest.raises(OSError, match="target changed"):
        session.key("enter")
    assert transport.generation is None
    with pytest.raises(PermissionError):
        session.text("hello")


def geometry() -> dict:
    return {
        "target": {"hwnd": 1, "focus_hwnd": 2, "pid": 3, "runtime_id": [4]},
        "monitor": 5, "scale_percent": 150,
        "monitor_physical": {"left": -1920, "top": 0, "right": 0, "bottom": 1080},
        "virtual_physical": {"left": -1920, "top": 0, "right": 1920, "bottom": 1080},
        "focus_physical": {"left": -1000, "top": 20, "right": -500, "bottom": 1000},
    }


def test_geometry_preserves_explicit_monitor_and_negative_origin() -> None:
    decoded = parse_geometry(geometry())
    assert decoded.monitor_physical.left == -1920
    assert decoded.scale_percent == 150
    transport = Transport()
    session = ControlledInput(transport, enable_input=True)
    session.start(TARGET)
    session.mouse(decoded, 700, 100, "move")
    session.stop()
    assert "input.mouse" in transport.operations


@pytest.mark.parametrize("change", [
    {"scale_percent": 0}, {"monitor": False},
    {"focus_physical": {"left": -1, "top": 0, "right": 10, "bottom": 10}},
])
def test_geometry_refuses_unknown_scaling_or_cross_monitor_bounds(change: dict) -> None:
    with pytest.raises(OSError):
        parse_geometry({**geometry(), **change})
