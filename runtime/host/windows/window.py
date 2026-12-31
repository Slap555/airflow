from __future__ import annotations

import ctypes
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
import time

from .catalog import AppSpec

WINDOW_WAIT_SECONDS = 6.0
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


@dataclass(frozen=True)
class WindowRef:
    hwnd: int
    frame_pid: int


def foreground_window() -> int:
    """Read the current top-level foreground HWND without changing focus."""
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.GetForegroundWindow.restype = ctypes.c_void_p
    return user.GetForegroundWindow() or 0


def foreground_match(windows: list[WindowRef], hwnd: int) -> WindowRef | None:
    """Choose only a verified app window currently owned by the foreground."""
    matches = [window for window in windows if window.hwnd == hwnd]
    return matches[0] if len(matches) == 1 else None


class Win32WindowFinder:
    def __init__(self) -> None:
        self.user = ctypes.WinDLL("user32", use_last_error=True)
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.callback = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_ssize_t)
        self.user.EnumWindows.restype = ctypes.c_bool
        self.user.EnumWindows.argtypes = [self.callback, ctypes.c_ssize_t]
        self.user.GetForegroundWindow.restype = ctypes.c_void_p
        self.user.GetForegroundWindow.argtypes = []
        self.user.IsWindowVisible.restype = ctypes.c_bool
        self.user.IsWindowVisible.argtypes = [ctypes.c_void_p]
        self.user.GetAncestor.restype = ctypes.c_void_p
        self.user.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        self.user.GetWindowThreadProcessId.restype = ctypes.c_uint
        self.user.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint)]
        self.user.GetClassNameW.restype = ctypes.c_int
        self.user.GetClassNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
        self.user.FindWindowExW.restype = ctypes.c_void_p
        self.user.FindWindowExW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p]
        self.kernel.OpenProcess.restype = ctypes.c_void_p
        self.kernel.OpenProcess.argtypes = [ctypes.c_uint, ctypes.c_bool, ctypes.c_uint]
        self.kernel.QueryFullProcessImageNameW.restype = ctypes.c_bool
        self.kernel.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_wchar_p,
                                                           ctypes.POINTER(ctypes.c_uint)]
        self.kernel.CloseHandle.argtypes = [ctypes.c_void_p]

    def locate(self, spec: AppSpec, check: Callable[[], None]) -> WindowRef:
        """Return one unambiguous visible window of the installed application."""
        deadline = time.monotonic() + WINDOW_WAIT_SECONDS
        while time.monotonic() < deadline:
            check()
            windows = self._matching(spec)
            if (foreground := foreground_match(windows, self.user.GetForegroundWindow())) is not None:
                return foreground
            time.sleep(0.1)

        check()
        raise OSError("the application did not focus a verified window")

    def _matching(self, spec: AppSpec) -> list[WindowRef]:
        windows: list[WindowRef] = []

        def inspect(hwnd: int, _unused: int) -> bool:
            if not self.user.IsWindowVisible(hwnd) or self.user.GetAncestor(hwnd, 2) != hwnd:
                return True
            pid = ctypes.c_uint()
            if not self.user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)) or not pid.value:
                return True
            image = self._image(pid.value)
            if image is None:
                return True
            window_class = self._class(hwnd)
            hosted = self._hosted(hwnd) if spec.hosted_package else None
            if spec.accepts(image, window_class, hosted):
                windows.append(WindowRef(hwnd, pid.value))
            return True

        callback = self.callback(inspect)
        if not self.user.EnumWindows(callback, 0):
            raise OSError("installed application windows cannot be enumerated")
        return windows

    def _hosted(self, frame: int) -> Path | None:
        child = self.user.FindWindowExW(frame, None, "Windows.UI.Core.CoreWindow", None)
        if not child or self.user.FindWindowExW(frame, child, "Windows.UI.Core.CoreWindow", None):
            return None
        pid = ctypes.c_uint()
        if not self.user.GetWindowThreadProcessId(child, ctypes.byref(pid)):
            return None
        return self._image(pid.value)

    def _class(self, hwnd: int) -> str:
        buffer = ctypes.create_unicode_buffer(256)
        if not self.user.GetClassNameW(hwnd, buffer, len(buffer)):
            return ""
        return buffer.value

    def _image(self, pid: int) -> Path | None:
        handle = self.kernel.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return None
        try:
            buffer = ctypes.create_unicode_buffer(32768)
            length = ctypes.c_uint(len(buffer))
            if not self.kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(length)):
                return None
            return Path(buffer.value)
        finally:
            self.kernel.CloseHandle(handle)


def system_directories() -> tuple[Path, Path, Path, Path]:
    """Get fixed system and Program Files locations without consulting the working directory."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    buffer = ctypes.create_unicode_buffer(32768)
    size = kernel.GetSystemDirectoryW(buffer, len(buffer))
    if not 0 < size < len(buffer):
        raise OSError("Windows system directory unavailable")
    system = Path(buffer.value)
    size = kernel.GetWindowsDirectoryW(buffer, len(buffer))
    if not 0 < size < len(buffer):
        raise OSError("Windows directory unavailable")
    windows = Path(buffer.value)
    root = Path(windows.anchor)
    return system, windows, root / "Program Files", root / "Program Files (x86)"
