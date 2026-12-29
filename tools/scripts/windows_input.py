from __future__ import annotations

import argparse
from collections.abc import Callable
from dataclasses import asdict
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from runtime.host.windows import Bridge, WindowsHost
from runtime.host.windows.diagnostics import WindowsDiagnostics
from runtime.host.windows.schema import ForegroundSecurity, HIGH_INTEGRITY_RID
from runtime.host.windows.testinput import ControlledInput

DELAY = 7
MEDIUM_INTEGRITY_RID = 0x2000
TEST_TEXT = "Airflow P0 keyboard test"


def focus_prompt(instruction: str) -> None:
    print(f"{instruction} (within {DELAY} seconds).", flush=True)
    time.sleep(DELAY)


def require_refusal(call: Callable[[], object], label: str) -> None:
    """Require an exception, not just a false or empty reply."""
    try:
        call()
    except OSError as error:
        print(f"PASS: {label} refused ({error})", flush=True)
        return
    raise OSError(f"FAIL: {label} was accepted")


def verify_elevated_security(security: ForegroundSecurity) -> None:
    """Require positive token evidence of an ordinary caller and elevated foreground target."""
    if security.caller.is_restricted() or not MEDIUM_INTEGRITY_RID <= security.caller.integrity_rid < HIGH_INTEGRITY_RID:
        raise PermissionError("the elevation diagnostic requires a non-elevated medium-integrity caller")
    if security.passes_token_check or not security.target.elevated or security.target.integrity_rid < HIGH_INTEGRITY_RID:
        raise OSError("elevation rejection test is inconclusive: target is not verified elevated and high integrity")


def check_read_refusal(diagnostics: WindowsDiagnostics, mode: str) -> None:
    """Verify the same known security target before and after read-only refusals."""
    security = diagnostics.read_security()
    if security.caller.is_restricted():
        raise PermissionError("the diagnostic must not run elevated")

    if mode == "password" and not security.passes_token_check:
        raise OSError("password rejection test is inconclusive: token check failed")

    if mode == "elevated":
        print("Token security:", json.dumps(asdict(security)), flush=True)
        verify_elevated_security(security)

    require_refusal(diagnostics.read_focused, f"{mode} focus read")
    require_refusal(diagnostics.read_tree, f"{mode} tree read")
    if mode == "elevated":
        require_refusal(diagnostics.read_geometry, "elevated geometry read")

    if diagnostics.read_security() != security:
        raise OSError("foreground changed during rejection test")


def verify_read_refusal(diagnostics: WindowsDiagnostics, mode: str) -> None:
    """Prompt for the manually selected target, then verify read-only refusal."""
    focus_prompt("Focus the dummy password box" if mode == "password" else
                 "Focus an already elevated application; do not elevate this script")
    check_read_refusal(diagnostics, mode)


def read_notepad(diagnostics: WindowsDiagnostics):
    focus_prompt("Focus the blank document area of an ordinary Notepad window")
    focused = diagnostics.read_focused()
    tree = diagnostics.read_tree()
    if tree.target != focused.target:
        raise OSError("focus changed during the tree read")
    print(f"UIA: {len(tree.nodes)} verified nodes; {tree.redacted_subtrees} redacted branches.", flush=True)
    print("Focus:", json.dumps(asdict(focused)), flush=True)
    return focused.target


def run_keyboard(transport: Bridge, diagnostics: WindowsDiagnostics, mode: str) -> None:
    target = read_notepad(diagnostics)
    session = ControlledInput(transport, enable_input=True)
    try:
        session.start(target)
        if mode == "focus-change":
            focus_prompt("Switch to a DIFFERENT ordinary window; do not enter any sensitive data")
            if diagnostics.read_focused().target == target:
                raise OSError("focus-change test is inconclusive: target did not change")
            require_refusal(lambda: session.text(TEST_TEXT), "stale focus keyboard delivery")
            return
        if mode == "escape":
            focus_prompt("While remaining in Notepad press and release Escape twice within 450 ms")
            status = diagnostics.guard_status()
            if not status.escape_detected or not status.stopped or status.armed:
                raise OSError("no verified double Escape")
            require_refusal(lambda: session.text(TEST_TEXT), "keyboard delivery after Escape")
            return
        session.text(TEST_TEXT)
        session.key("end")
        print("PASS: keyboard batches accepted; verify the exact text in Notepad.", flush=True)
        if mode == "mouse":
            geometry = diagnostics.read_geometry()
            rect, monitor, scale = geometry.focus_physical, geometry.monitor_physical, geometry.scale_percent
            x = ((rect.left + rect.right) // 2 - monitor.left) * 100 // scale
            y = ((rect.top + rect.bottom) // 2 - monitor.top) * 100 // scale
            print(f"Monitor scaling {scale}%; test point ({x}, {y}) logical.", flush=True)
            session.mouse(geometry, x, y, "move")
            session.mouse(geometry, x, y, "left_click")
            print("PASS: verified focused-control move and click accepted.", flush=True)
    finally:
        session.stop()
        if diagnostics.guard_status().generation is not None:
            raise OSError("test observer still installed")


def main() -> int:
    """Run a manually supervised, non-elevated test, never the Airflow engine."""
    parser = argparse.ArgumentParser(description="Controlled Windows P0 diagnostics")
    parser.add_argument("--dll", required=True, type=Path)
    parser.add_argument("--enable-input-test", action="store_true")
    parser.add_argument("--mode", choices=("keyboard", "mouse", "focus-change", "escape", "password", "elevated"),
                        default="keyboard")
    arguments = parser.parse_args()
    if sys.platform != "win32":
        parser.error("Windows only")
    if arguments.enable_input_test and arguments.mode in ("password", "elevated"):
        parser.error("sensitive-target refusal tests are read-only")
    bridge = Bridge(arguments.dll.resolve(), enable_test_input=arguments.enable_input_test)
    diagnostics = WindowsHost(bridge).diagnostics
    try:
        if diagnostics.native_version() != 1:
            raise OSError("DLL ABI 1 required")
        print(f"Native input feature: {diagnostics.is_input_enabled_in_dll()}; "
              f"explicit test opt-in: {arguments.enable_input_test}", flush=True)
        if arguments.mode in ("password", "elevated"):
            verify_read_refusal(diagnostics, arguments.mode)
        elif arguments.enable_input_test:
            if not diagnostics.is_input_enabled_in_dll():
                raise PermissionError("rebuild with --features desktop-input in a separate target directory")
            run_keyboard(bridge, diagnostics, arguments.mode)
        else:
            require_refusal(lambda: bridge.call("input.text", {}), "unflagged Python input")
            read_notepad(diagnostics)
            print("PASS: no keyboard input was delivered.", flush=True)
        return 0
    except (OSError, KeyboardInterrupt) as error:
        print(f"Diagnostic failed: {error or type(error).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
