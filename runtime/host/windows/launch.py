from __future__ import annotations

from pathlib import Path
import subprocess
from collections.abc import Callable
from typing import Protocol

from .catalog import ALIASES, AppSpec, fold_name, known_apps, named_in_speech
from .pinned import PinnedWindow
from .window import Win32WindowFinder, WindowRef, system_directories


class Finder(Protocol):
    def locate(self, spec: AppSpec, check: Callable[[], None]) -> WindowRef: ...


class Pin(Protocol):
    def pin_window(self, hwnd: int, frame_pid: int) -> PinnedWindow: ...
    def unpin_window(self) -> None: ...


class Launch(Protocol):
    def __call__(self, executable: Path) -> None: ...


def launch_executable(executable: Path) -> None:
    """Start one installed executable without command parsing or model arguments."""
    subprocess.Popen([str(executable)], shell=False, close_fds=True)


class WindowsApps:
    def __init__(self, pin: Pin, *, installed: dict[str, AppSpec] | None = None,
                 finder: Finder | None = None, launch: Launch = launch_executable) -> None:
        self._pin = pin
        self._installed = installed
        self._finder = finder
        self._launch = launch

    def _catalog(self) -> dict[str, AppSpec]:
        if self._installed is None:
            self._installed = known_apps(*system_directories())
        return self._installed

    def _locator(self) -> Finder:
        if self._finder is None:
            self._finder = Win32WindowFinder()
        return self._finder

    def index(self) -> dict[str, str]:
        """List only the explicitly supported, installed application aliases."""
        installed = self._catalog()
        return {alias: str(installed[key].executable) for alias, key in ALIASES.items()
                if key in installed and installed[key].executable.is_file()}

    def resolve(self, name: str, cutoff: float = 0.72, prefix: bool = True) -> tuple[str, str] | None:
        """Resolve exact known aliases only; fuzzy requests are never executable."""
        path = self.index().get(fold_name(name))
        return (path, "exact") if path is not None else None

    def open(self, name: str, speech: str, check: Callable[[], None] = lambda: None) -> PinnedWindow:
        """Launch a named app and pin its independently verified window."""
        if not named_in_speech(name, speech):
            raise PermissionError("the app name was not spoken explicitly")
        key = ALIASES.get(fold_name(name))
        spec = self._catalog().get(key or "")
        if spec is None or not spec.executable.is_file():
            raise OSError("the named app is not installed in the verified location")
        if spec.executable.resolve(strict=True) != spec.executable:
            raise OSError("the named app resolves outside its verified location")

        check()
        self._launch(spec.executable)
        window = self._locator().locate(spec, check)
        check()
        pinned = self._pin.pin_window(window.hwnd, window.frame_pid)
        try:
            check()
            if (pinned.hwnd, pinned.frame_pid) != (window.hwnd, window.frame_pid):
                raise OSError("the opened window changed during pinning")
        except Exception:
            self._pin.unpin_window()
            raise
        return pinned

    def launch(self, path: str) -> bool:
        """Launch a path only when it resolves to one known installed app."""
        matched = next((key for key, spec in self._catalog().items()
                        if str(spec.executable).casefold() == path.casefold()), None)
        if matched is None:
            return False
        try:
            self.open(next(alias for alias, key in ALIASES.items() if key == matched),
                      next(alias for alias, key in ALIASES.items() if key == matched))
        except OSError:
            return False
        return True

    def is_browser(self, path: str) -> bool:
        """Identify the resolved Edge installation."""
        edge = self._catalog().get("edge")
        return edge is not None and str(edge.executable).casefold() == path.casefold()

    def default_browser(self) -> str | None:
        """Leave system browser ownership unknown without querying its association."""
        return None

    def default_for_path(self, path: str) -> str | None:
        """Refuse opening arbitrary documents by file association."""
        return None
