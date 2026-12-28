from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from runtime.host.windows import Bridge, WindowsHost
from runtime.host.windows.diagnostics import WindowsDiagnostics

FOCUS_DELAY_SECONDS = 5
ESCAPE_TIMEOUT_SECONDS = 30
POLL_INTERVAL_SECONDS = 0.05


def check_focus(diagnostics: WindowsDiagnostics) -> None:
    """Read and correlate the real foreground token and UIA identity."""
    print(f"Switch to an ordinary, non-password control within {FOCUS_DELAY_SECONDS} seconds.", flush=True)
    time.sleep(FOCUS_DELAY_SECONDS)
    security = diagnostics.read_security()
    print("Token security:", json.dumps(asdict(security)), flush=True)

    if not security.passes_token_check:
        raise PermissionError("foreground process failed the elevation/integrity check")

    focused = diagnostics.read_focused()
    if focused.target.hwnd != security.hwnd or focused.target.pid != security.target.pid:
        raise OSError("foreground changed between security and UIA reads")

    print("Focused UIA element:", json.dumps(asdict(focused)), flush=True)


def wait_for_escape(diagnostics: WindowsDiagnostics, generation: int, timeout_seconds: float) -> None:
    """Require a physical double Escape from this generation, not just a stopped hook."""
    deadline = time.monotonic() + timeout_seconds

    while time.monotonic() < deadline:
        status = diagnostics.guard_status()
        if status.generation != generation or not status.installed or not status.heartbeat_recent:
            raise OSError("stop observer lost its generation, installation or heartbeat")

        if status.escape_detected:
            print("Double Escape detected:", json.dumps(asdict(status)), flush=True)
            return

        if status.stopped or not status.armed:
            raise OSError("observer stopped without a verified double Escape")

        time.sleep(POLL_INTERVAL_SECONDS)

    raise TimeoutError("no physical double Escape detected before the deadline")


def check_escape(diagnostics: WindowsDiagnostics) -> None:
    """Temporarily install the observer and always release it before returning."""
    if diagnostics.guard_status().generation is not None:
        raise OSError("a stop observer is already installed in this process")

    try:
        generation = diagnostics.start_observer()
        print(f"Press and release Escape twice within 450 ms (you have {ESCAPE_TIMEOUT_SECONDS} seconds).", flush=True)
        wait_for_escape(diagnostics, generation, ESCAPE_TIMEOUT_SECONDS)
    finally:
        diagnostics.stop_observer()

    if diagnostics.guard_status().generation is not None:
        raise OSError("stop observer still has a generation after shutdown")


def run(diagnostics: WindowsDiagnostics) -> int:
    """Check ABI, input refusal, real focus and the physical stop observer."""
    if diagnostics.native_version() != 1:
        raise OSError("DLL missing, failed to load, or unsupported native ABI version")

    if diagnostics.is_input_enabled_in_dll():
        raise PermissionError("build the DLL without the desktop-input feature")

    print("DLL loaded: ABI 1; native desktop input disabled.", flush=True)
    focus_ok = True
    try:
        check_focus(diagnostics)
    except OSError as error:
        print(f"Focus diagnostic refused: {error}", file=sys.stderr, flush=True)
        focus_ok = False

    check_escape(diagnostics)
    print("Observer released. Desktop execution remains disabled.", flush=True)

    return 0 if focus_ok else 1


def main() -> int:
    """Run the explicitly requested manual diagnostic on Windows."""
    parser = argparse.ArgumentParser(description="Read-only Airflow Windows native diagnostic")
    parser.add_argument("--dll", type=Path, help="Path to an explicitly built diagnostic DLL")
    arguments = parser.parse_args()

    if sys.platform != "win32":
        parser.error("this diagnostic requires Windows")

    path = arguments.dll.resolve() if arguments.dll is not None else None
    diagnostics = WindowsHost(Bridge(path)).diagnostics
    try:
        return run(diagnostics)
    except (OSError, KeyboardInterrupt) as error:
        print(f"Native diagnostic failed: {error or type(error).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
