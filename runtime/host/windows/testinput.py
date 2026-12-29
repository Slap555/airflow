from __future__ import annotations

from dataclasses import asdict

from .bridge import Transport
from .diagnostics import WindowsDiagnostics
from .geometry import Geometry
from .schema import MAXIMUM_UINT64, FocusTarget, parse_boolean, parse_integer


class ControlledInput:
    def __init__(self, transport: Transport, *, enable_input: bool = False) -> None:
        self._transport = transport
        self._diagnostics = WindowsDiagnostics(transport)
        self._enabled = enable_input is True
        self._generation: int | None = None
        self._target: FocusTarget | None = None

    def start(self, target: FocusTarget) -> int:
        """Arm a fresh Notepad-only generation, with an explicit test flag and native opt-in."""
        if not self._enabled or not self._diagnostics.is_input_enabled_in_dll():
            raise PermissionError("controlled input requires explicit opt-in and a desktop-input DLL")
        if self._generation is not None or self._diagnostics.guard_status().generation is not None:
            raise PermissionError("an observer is already installed")

        try:
            generation = parse_integer(self._transport.call("guard.start_test", {
                "enable_input": True, "target": _serialize(target),
            }), 1, MAXIMUM_UINT64)
        except OSError:
            # The native start may have retained a failed worker that needs joining.
            self._diagnostics.stop_observer()
            raise

        self._generation = generation
        self._target = target
        return generation

    def _deliver(self, operation: str, payload: dict[str, object]) -> None:
        if not self._enabled or self._generation is None or self._target is None:
            raise PermissionError("no controlled input generation")
        try:
            accepted = self._transport.call(operation, {"generation": self._generation, **payload})
            if not parse_boolean(accepted):
                raise OSError("controlled input was refused")
        except OSError:
            self.stop()
            raise

    def key(self, key: str) -> None:
        """Deliver one allowlisted native key pair."""
        if self._target is None:
            raise PermissionError("no controlled input target")
        self._deliver("input.key", {"target": _serialize(self._target), "key": key})

    def text(self, text: str) -> None:
        """Send bounded Unicode text without modifier shortcuts."""
        if self._target is None:
            raise PermissionError("no controlled input target")
        self._deliver("input.text", {"target": _serialize(self._target), "text": text})

    def mouse(self, geometry: Geometry, x: int, y: int, action: str) -> None:
        """Move or left-click on the exact focused control in monitor-local logical points."""
        if self._target != geometry.target:
            self.stop()
            raise PermissionError("pointer target changed")
        value = asdict(geometry)
        value["target"] = _serialize(geometry.target)
        self._deliver("input.mouse", {"geometry": value, "x": x, "y": y, "action": action})

    def stop(self) -> None:
        """Release the owned test observer; no implicit restart or retry."""
        generation = self._generation
        self._generation = None
        self._target = None
        if generation is not None:
            self._diagnostics.stop_observer(generation)


def _serialize(target: FocusTarget) -> dict:
    return {**asdict(target), "runtime_id": list(target.runtime_id)}
