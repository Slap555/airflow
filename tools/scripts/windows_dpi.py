from __future__ import annotations

import argparse
from collections.abc import Callable
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import sys
import time
from typing import Literal, Protocol

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from runtime.host.windows import Bridge, WindowsHost
from runtime.host.windows.diagnostics import WindowsDiagnostics
from runtime.host.windows.geometry import Geometry
from runtime.host.windows.testinput import ControlledInput
from tools.scripts.windows_input import focus_prompt

Point = tuple[int, int]
Monitor = Literal["any", "primary", "secondary", "negative-origin"]
CURSOR_TOLERANCE_PIXELS = 1
CURSOR_TIMEOUT_SECONDS = 0.5
CURSOR_POLL_SECONDS = 0.02
MINIMUM_PROBE_DISTANCE_PIXELS = 16
MINIMUM_EDGE_DISTANCE_PIXELS = 4


@dataclass(frozen=True)
class DisplayExpectation:
    scale_percent: int
    monitor: Monitor


@dataclass(frozen=True)
class CursorProbe:
    geometry: Geometry
    logical: Point
    physical: Point
    action: str


class PointerDelivery(Protocol):
    def mouse(self, geometry: Geometry, x: int, y: int, action: str) -> None: ...


def read_physical_cursor() -> Point:
    """Read actual screen pixels independently of the Airflow native DLL."""
    import ctypes
    from ctypes.wintypes import BOOL, POINT

    system32_only = 0x00000800  # LOAD_LIBRARY_SEARCH_SYSTEM32
    user32 = ctypes.WinDLL("user32.dll", use_last_error=True, winmode=system32_only)
    set_context = user32.SetThreadDpiAwarenessContext
    set_context.argtypes = [ctypes.c_void_p]
    set_context.restype = ctypes.c_void_p
    get_context = user32.GetThreadDpiAwarenessContext
    get_context.argtypes = []
    get_context.restype = ctypes.c_void_p
    equal_context = user32.AreDpiAwarenessContextsEqual
    equal_context.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    equal_context.restype = BOOL
    read = user32.GetPhysicalCursorPos
    read.argtypes = [ctypes.POINTER(POINT)]
    read.restype = BOOL

    per_monitor_v2 = ctypes.c_void_p(-4)  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
    previous = set_context(per_monitor_v2)
    if not previous:
        raise ctypes.WinError(ctypes.get_last_error())

    try:
        if not equal_context(get_context(), per_monitor_v2):
            raise OSError("cursor measurement requires Per-Monitor V2 awareness")

        point = POINT()
        if not read(ctypes.byref(point)):
            raise ctypes.WinError(ctypes.get_last_error())

        return point.x, point.y

    finally:
        if not set_context(previous):
            raise ctypes.WinError(ctypes.get_last_error())


def verify_display(geometry: Geometry, expected: DisplayExpectation) -> None:
    """Refuse a live test if the expected scale or monitor is not observed."""
    if geometry.scale_percent != expected.scale_percent:
        raise OSError(f"expected {expected.scale_percent}% scaling, got {geometry.scale_percent}%")

    monitor = geometry.monitor_physical
    primary = (monitor.left, monitor.top) == (0, 0)
    if expected.monitor == "primary" and not primary:
        raise OSError("expected the primary monitor")

    secondary = not primary and geometry.virtual_physical != monitor
    if expected.monitor in ("secondary", "negative-origin") and not secondary:
        raise OSError("expected a secondary monitor in a multi-monitor desktop")

    if expected.monitor == "negative-origin" and min(monitor.left, monitor.top) >= 0:
        raise OSError("expected a secondary monitor left of or above the primary monitor")


def _probe(geometry: Geometry, fraction: int, action: str) -> CursorProbe:
    bounds = geometry.focus_physical
    monitor = geometry.monitor_physical
    scale = geometry.scale_percent
    desired_x = bounds.left + (bounds.right - bounds.left) * fraction // 3
    desired_y = (bounds.top + bounds.bottom) // 2
    x = (desired_x - monitor.left) * 100 // scale
    y = (desired_y - monitor.top) * 100 // scale
    physical = monitor.left + (x * scale + 50) // 100, monitor.top + (y * scale + 50) // 100

    margin = MINIMUM_EDGE_DISTANCE_PIXELS
    if not (bounds.left + margin <= physical[0] < bounds.right - margin
            and bounds.top + margin <= physical[1] < bounds.bottom - margin):
        raise OSError("focused control is too small for a safe pointer test")

    return CursorProbe(geometry, (x, y), physical, action)


def plan_probes(geometry: Geometry) -> tuple[CursorProbe, CursorProbe]:
    """Choose two well-separated points fully inside the verified focused control."""
    first = _probe(geometry, 1, "move")
    second = _probe(geometry, 2, "left_click")
    if second.physical[0] - first.physical[0] < MINIMUM_PROBE_DISTANCE_PIXELS:
        raise OSError("focused control is too narrow to verify actual movement")

    return first, second


def wait_for_cursor(expected: Point, read_cursor: Callable[[], Point],
                    timeout_seconds: float = CURSOR_TIMEOUT_SECONDS) -> Point:
    """Measure the reached physical position, allowing at most one pixel of rounding."""
    deadline = time.monotonic() + timeout_seconds
    while True:
        actual = read_cursor()
        error_pixels = max(abs(actual[0] - expected[0]), abs(actual[1] - expected[1]))
        if error_pixels <= CURSOR_TOLERANCE_PIXELS:
            return actual

        if time.monotonic() >= deadline:
            raise OSError(f"physical cursor mismatch: expected {expected}, measured {actual}")

        time.sleep(CURSOR_POLL_SECONDS)


def verify_probe(session: PointerDelivery, probe: CursorProbe, read_cursor: Callable[[], Point]) -> None:
    """Deliver exactly one guarded action and independently verify its cursor position."""
    session.mouse(probe.geometry, *probe.logical, probe.action)
    actual = wait_for_cursor(probe.physical, read_cursor)
    print(json.dumps({
        "action": probe.action, "logical": probe.logical, "expected_physical": probe.physical,
        "measured_physical": actual,
        "maximum_error_pixels": max(abs(actual[0] - probe.physical[0]), abs(actual[1] - probe.physical[1])),
    }), flush=True)


def run(diagnostics: WindowsDiagnostics, session: ControlledInput, expected: DisplayExpectation) -> None:
    """Verify a live, explicitly opted-in Notepad pointer session without typing text."""
    focused = diagnostics.read_focused()
    geometry = diagnostics.read_geometry()
    if geometry.target != focused.target:
        raise OSError("focus changed between UIA and geometry reads")

    verify_display(geometry, expected)
    probes = plan_probes(geometry)
    print(json.dumps({
        "expected_scale_percent": expected.scale_percent, "scale_percent": geometry.scale_percent,
        "monitor": geometry.monitor, "monitor_physical": asdict(geometry.monitor_physical),
        "virtual_physical": asdict(geometry.virtual_physical),
        "focus_physical": asdict(geometry.focus_physical),
    }), flush=True)

    try:
        session.start(focused.target)
        for probe in probes:
            verify_probe(session, probe, read_physical_cursor)

    finally:
        session.stop()
        if diagnostics.guard_status().generation is not None:
            raise OSError("pointer test observer still installed")

    print("PASS: both physical cursor positions match; guarded move and left click accepted.", flush=True)


def main() -> int:
    """Run the manual DPI test only with an explicit input flag."""
    parser = argparse.ArgumentParser(description="Controlled Windows physical DPI validation")
    parser.add_argument("--dll", required=True, type=Path)
    parser.add_argument("--enable-input-test", action="store_true", required=True)
    parser.add_argument("--expect-scale", required=True, type=int, choices=(100, 125, 150))
    parser.add_argument("--monitor", choices=("any", "primary", "secondary", "negative-origin"), default="any")
    arguments = parser.parse_args()
    if sys.platform != "win32":
        parser.error("Windows only")

    bridge = Bridge(arguments.dll.resolve(), enable_test_input=True)
    diagnostics = WindowsHost(bridge).diagnostics
    try:
        if diagnostics.native_version() != 1 or not diagnostics.is_input_enabled_in_dll():
            raise PermissionError("an ABI 1 desktop-input DLL is required")

        focus_prompt("Focus the blank Notepad document fully inside the expected monitor; then leave the mouse alone")
        session = ControlledInput(bridge, enable_input=True)
        run(diagnostics, session, DisplayExpectation(arguments.expect_scale, arguments.monitor))

    except (OSError, KeyboardInterrupt) as error:
        print(f"DPI validation failed: {error or type(error).__name__}", file=sys.stderr, flush=True)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
