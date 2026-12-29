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
from runtime.host.windows.escapemetrics import EscapeDiagnostic

TIMEOUT_SECONDS = 30
POLL_INTERVAL_SECONDS = 0.05


def print_snapshot(label: str, snapshot: EscapeDiagnostic) -> None:
    """Print the aggregate counters and observer state, never raw key events."""
    print(f"{label}: {json.dumps(asdict(snapshot), separators=(',', ':'))}", flush=True)


def wait_for_escape(diagnostics: WindowsDiagnostics, generation: int, timeout_seconds: float) -> None:
    """Report changed counters and the final state without altering stop policy."""
    deadline = time.monotonic() + timeout_seconds
    previous = None

    while True:
        snapshot = diagnostics.read_escape_diagnostic(generation)
        status = snapshot.status
        signature = (status, snapshot.hook_thread_running, snapshot.counts)
        if signature != previous:
            print_snapshot("Escape snapshot", snapshot)
            previous = signature

        if not snapshot.hook_thread_running or not status.installed or not status.heartbeat_recent:
            raise OSError("hook thread, registration or heartbeat is no longer verified")

        if status.escape_detected:
            print("PASS: verified double Escape", flush=True)
            return

        if status.stopped or not status.armed:
            raise OSError("observer stopped without verified double Escape")

        if time.monotonic() >= deadline:
            print_snapshot("Final timeout snapshot", snapshot)
            raise TimeoutError("no verified double Escape before the deadline")

        time.sleep(POLL_INTERVAL_SECONDS)


def run(diagnostics: WindowsDiagnostics) -> None:
    """Run the isolated read-only diagnostic and release its observer."""
    if diagnostics.native_version() != 1:
        raise OSError("DLL ABI 1 required")

    if diagnostics.guard_status().generation is not None:
        raise OSError("an observer is already installed in this process")

    generation = None
    try:
        generation = diagnostics.start_escape_diagnostic()
        print("READY: input disabled; switch to blank Notepad. Press and release Escape twice "
              f"within 450 ms. Repeat the pair if needed (you have {TIMEOUT_SECONDS} seconds).", flush=True)
        wait_for_escape(diagnostics, generation, TIMEOUT_SECONDS)
    finally:
        diagnostics.stop_observer(generation)
        if diagnostics.guard_status().generation is not None:
            raise OSError("observer still installed after cleanup")
        print("Observer released.", flush=True)


def main() -> int:
    """Run the manual Escape-only test on a non-elevated Windows desktop."""
    parser = argparse.ArgumentParser(description="Read-only Windows Escape hook diagnostics")
    parser.add_argument("--dll", required=True, type=Path)
    arguments = parser.parse_args()
    if sys.platform != "win32":
        parser.error("Windows only")

    diagnostics = WindowsHost(Bridge(arguments.dll.resolve())).diagnostics
    try:
        run(diagnostics)

    except (OSError, KeyboardInterrupt) as error:
        print(f"Escape diagnostic failed: {error or type(error).__name__}", file=sys.stderr, flush=True)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
