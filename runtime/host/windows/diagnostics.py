from __future__ import annotations

from .bridge import Transport
from .pinned import PinnedWindow, parse_pinned
from .geometry import Geometry, parse_geometry
from .tree import ForegroundTree, parse_tree
from .schema import (
    MAXIMUM_UINT64, FocusedElement, ForegroundSecurity, GuardStatus,
    parse_boolean, parse_focused, parse_guard, parse_integer, parse_security,
)


class WindowsDiagnostics:
    def __init__(self, transport: Transport) -> None:
        self._transport = transport

    def native_version(self) -> int | None:
        """Return the supported ABI version, or None if unavailable."""
        try:
            answer = self._transport.call("system.version", {})
        except OSError:
            return None

        return answer if type(answer) is int and answer == 1 else None

    def is_input_enabled_in_dll(self) -> bool:
        """Read the compile-time input flag, not an engine permission."""
        return parse_boolean(self._transport.call("system.input_enabled", {}))

    def read_focused(self) -> FocusedElement:
        """Read verified focus metadata only, raising OSError on refusal."""
        return parse_focused(self._transport.call("screen.focused", {}))

    def read_geometry(self) -> Geometry:
        """Read a verified Per-Monitor V2 geometry snapshot of the focused control."""
        return parse_geometry(self._transport.call("screen.geometry", {}))

    def read_tree(self) -> ForegroundTree:
        """Read the bounded, redacted foreground accessibility tree."""
        return parse_tree(self._transport.call("screen.tree", {}))

    def pin_window(self, hwnd: int, frame_pid: int) -> PinnedWindow:
        """Fix a verified native window identity in the persistent MTA worker."""
        return parse_pinned(self._transport.call("screen.pin", {"hwnd": hwnd, "frame_pid": frame_pid}))

    def unpin_window(self) -> None:
        """Release the worker's pinned window."""
        if not parse_boolean(self._transport.call("screen.unpin", {})):
            raise OSError("native pinned window was not released")

    def read_pinned_tree(self) -> ForegroundTree:
        """Read the verified window even when another application has focus."""
        return parse_tree(self._transport.call("screen.pinned_tree", {}))

    def read_pinned_geometry(self) -> Geometry:
        """Read the current DPI geometry of the pinned window."""
        return parse_geometry(self._transport.call("screen.pinned_geometry", {}))

    def read_security(self) -> ForegroundSecurity:
        """Read the foreground and caller token metadata without accessing UIA."""
        return parse_security(self._transport.call("security.foreground", {}))

    def guard_status(self) -> GuardStatus:
        """Read stop-observer status, not an engine guard readiness verdict."""
        return parse_guard(self._transport.call("guard.status", {}))

    def start_observer(self) -> int:
        """Start the generation-owned Escape observer for either DLL build."""
        return parse_integer(self._transport.call("guard.start", {}), 1, MAXIMUM_UINT64)

    def click_target(self, payload: dict[str, object]) -> None:
        """Ask the native MTA worker to revalidate and click one verified button."""
        if not parse_boolean(self._transport.call("input.target_click", payload)):
            raise OSError("the native click was not confirmed")

    def click_visual(self, payload: dict[str, object]) -> None:
        """Ask native code to verify a window and point immediately before a visual click."""
        if not parse_boolean(self._transport.call("input.visual_click", payload)):
            raise OSError("the native visual click was not confirmed")

    def scroll_visual(self, payload: dict[str, object]) -> None:
        """Ask native code to verify a window and point before one wheel step."""
        if not parse_boolean(self._transport.call("input.visual_scroll", payload)):
            raise OSError("the native visual scroll was not confirmed")

    def type_target(self, payload: dict[str, object]) -> None:
        """Ask the MTA worker to revalidate focus before Unicode delivery."""
        if not parse_boolean(self._transport.call("input.target_text", payload)):
            raise OSError("native dictation was not confirmed")

    def invoke_target(self, payload: dict[str, object]) -> None:
        """Request one freshly verified background InvokePattern delivery."""
        if not parse_boolean(self._transport.call("input.target_invoke", payload)):
            raise OSError("the native invocation was not confirmed")

    def stop_observer(self, generation: int | None = None) -> None:
        """Release the observer and join its thread before unloading the DLL."""
        operation = "guard.stop" if generation is None else "guard.stop_owned"
        payload = {} if generation is None else {"generation": generation}
        if not parse_boolean(self._transport.call(operation, payload)):
            raise OSError("native stop observer did not confirm shutdown")
