from __future__ import annotations

from collections.abc import Callable
import threading

from runtime.safety import StopFlag
from .diagnostics import WindowsDiagnostics

POLL_INTERVAL = 0.05
ESCAPE_WINDOW = 0.45


class NativeEscapeWatcher:
    def __init__(self, diagnostics: WindowsDiagnostics, stop: StopFlag,
                 window_s: float, on_stop: Callable[[], None] | None) -> None:
        self._diagnostics = diagnostics
        self._stop = stop
        self._window = window_s
        self._on_stop = on_stop
        self._generation: int | None = None
        self._healthy = False
        self._exit = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def is_healthy(self) -> bool:
        return self._healthy and not self._exit.is_set()

    def _lose(self) -> None:
        self._healthy = False
        getattr(self._stop, "lose_guard", self._stop.set)()
        self._exit.set()

    def start(self) -> bool:
        """Start one listen-only observer and refuse unsupported timing or ownership."""
        if self._window != ESCAPE_WINDOW or self._exit.is_set() or self._generation is not None:
            self._lose()
            return False

        try:
            if self._diagnostics.guard_status().generation is not None:
                self._lose()
                return False
            self._generation = self._diagnostics.start_observer()
            self._healthy = True
            self.poll()
        except OSError:
            self._lose()

        if not self.is_healthy:
            self.stop()
            return False

        self._thread = threading.Thread(target=self._run, name="airflow-native-escape", daemon=True)
        self._thread.start()
        return True

    def poll(self) -> None:
        """Latch a stop on Escape, stale heartbeat, changed generation or malformed reply."""
        try:
            status = self._diagnostics.guard_status()
        except OSError:
            self._lose()
            return

        if status.generation != self._generation or not status.installed or not status.heartbeat_recent:
            self._lose()
            return

        if status.escape_detected and not self._exit.is_set():
            self._lose()
            if self._on_stop is not None:
                self._on_stop()
        elif not status.armed:
            self._lose()

    def _run(self) -> None:
        while not self._exit.wait(POLL_INTERVAL):
            self.poll()

    def stop(self) -> None:
        """Stop polling and release only the observer owned by this watcher."""
        self._lose()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join()
        if self._generation is not None:
            try:
                if self._diagnostics.guard_status().generation == self._generation:
                    self._diagnostics.stop_observer()
            except OSError:
                self._lose()
            finally:
                self._generation = None
