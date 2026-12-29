from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from runtime.host.windows import Bridge, WindowsHost
from runtime.host.windows.geometry import parse_geometry
from runtime.host.windows.read_report import parse_report
from runtime.host.windows.schema import parse_focused
from runtime.host.windows.tree import parse_tree

APPS = ("Notepad", "Calculator", "Browser (ordinary blank page)", "File Explorer")
OPERATIONS = ("focused", "tree", "geometry")
WATCHDOG_SECONDS = 25


def inspect(dll: Path, operation: str) -> int:
    """Read one operation and emit only counts, identities and static diagnostics."""
    bridge = Bridge(dll)
    diagnostics = WindowsHost(bridge).diagnostics
    if diagnostics.native_version() != 1 or diagnostics.is_input_enabled_in_dll():
        raise OSError("default ABI 1 DLL required")

    started = time.monotonic()
    report = parse_report(bridge.call("screen.inspect", {"operation": operation}))
    summary = {"operation": operation, "elapsed_ms": round((time.monotonic() - started) * 1000),
               "failure": asdict(report.failure) if report.failure else None,
               "warnings": [asdict(warning) for warning in report.warnings]}
    if report.failure is not None:
        print(json.dumps(summary), flush=True)
        return 1

    if operation == "focused":
        read = parse_focused(report.result)
    elif operation == "geometry":
        read = parse_geometry(report.result)
    else:
        read = parse_tree(report.result)
        summary["nodes"] = len(read.nodes)
        summary["redacted_subtrees"] = read.redacted_subtrees

    summary["target"] = asdict(read.target)
    print(json.dumps(summary), flush=True)
    return 0


def run_matrix(dll: Path, delay: int) -> int:
    """Guide manual app switches; bound each separate diagnostic process."""
    failures = 0
    for app in APPS:
        input(f"\nOpen {app}. Press Enter here, then focus an ordinary non-password control: ")
        print(f"Switch to {app} within {delay} seconds; keep it focused until all three reads finish.", flush=True)
        time.sleep(delay)
        expected = None
        passed = True
        for operation in OPERATIONS:
            command = [sys.executable, str(Path(__file__).resolve()), "--dll", str(dll), "--operation", operation]
            try:
                completed = subprocess.run(command, capture_output=True, text=True, timeout=WATCHDOG_SECONDS, check=False)
            except subprocess.TimeoutExpired:
                print(json.dumps({"operation": operation, "failure": {"stage": "watchdog", "reason": "worker_timeout"}}))
                passed = False
                continue

            if not completed.stdout:
                print(json.dumps({"operation": operation, "failure": {"stage": "diagnostic", "reason": "worker_failed"}}))
                passed = False
                continue
            report = json.loads(completed.stdout)
            print(json.dumps(report), flush=True)
            if completed.returncode != 0:
                passed = False
                continue
            target = report["target"]
            if expected is not None and target != expected:
                passed = False
                print("FAIL: focus identity changed between operations", flush=True)
            expected = target
        print(f"{app}: {'PASS' if passed else 'FAIL'}", flush=True)
        failures += not passed
    print(f"\n{len(APPS) - failures}/{len(APPS)} manually selected apps passed.", flush=True)
    return int(failures != 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Read-only, content-free UIA matrix")
    parser.add_argument("--dll", type=Path, required=True)
    parser.add_argument("--delay", type=int, default=7)
    parser.add_argument("--operation", choices=OPERATIONS)
    arguments = parser.parse_args()
    if sys.platform != "win32" or not 1 <= arguments.delay <= 30:
        parser.error("requires Windows and a delay between 1 and 30 seconds")
    try:
        dll = arguments.dll.resolve(strict=True)
        sys.exit(inspect(dll, arguments.operation) if arguments.operation else run_matrix(dll, arguments.delay))
    except (OSError, ValueError, EOFError) as error:
        print(json.dumps({"failure": {"stage": "diagnostic", "reason": type(error).__name__}}), flush=True)
        sys.exit(1)
