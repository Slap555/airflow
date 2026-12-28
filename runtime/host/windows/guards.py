from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from .diagnostics import WindowsDiagnostics
from .escape import NativeEscapeWatcher

if TYPE_CHECKING:
    from runtime.safety import StopFlag


class UnavailableWatcher:
    is_healthy = False

    def __init__(self, stop: StopFlag | None = None) -> None:
        self._stop = stop

    def start(self) -> bool:
        """Permanently stop acting when no verified native watcher exists."""
        if self._stop is not None:
            lose_guard = getattr(self._stop, "lose_guard", self._stop.set)
            lose_guard()
        return False

    def stop(self) -> None:
        """There is no native watcher to release."""


class WindowsGuards:
    def __init__(self, diagnostics: WindowsDiagnostics) -> None:
        self._diagnostics = diagnostics

    def escape_watcher(self, stop: StopFlag, window_s: float = 0.45,
                       on_stop: Callable[[], None] | None = None) -> NativeEscapeWatcher:
        return NativeEscapeWatcher(self._diagnostics, stop, window_s, on_stop)

    def takeover_watcher(self, stop: StopFlag,
                         on_takeover: Callable[[str], None] | None = None) -> UnavailableWatcher:
        return UnavailableWatcher(stop)

    def hold_key(self, name: str, on_down: Callable[[], None] | None = None,
                 on_up: Callable[[], None] | None = None) -> UnavailableWatcher:
        return UnavailableWatcher()

    def secure_input_active(self) -> bool:
        """Diagnostic observations never grant the engine secure-input permission."""
        return True
