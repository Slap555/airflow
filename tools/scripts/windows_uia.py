from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from runtime.host.windows import Bridge, WindowsHost


def run(bridge: Bridge, delay: int) -> int:
    """Read the foreground without printing UIA labels or installing a hook."""
    diagnostics = WindowsHost(bridge).diagnostics
    if diagnostics.native_version() != 1 or diagnostics.is_input_enabled_in_dll():
        raise OSError("a default ABI 1 diagnostic DLL is required")

    print(f"Focus an ordinary Calculator control within {delay} seconds.", flush=True)
    time.sleep(delay)
    security = diagnostics.read_security()
    print(f"Frame PID: {security.target.pid}; token check: {security.passes_token_check}", flush=True)
    if not security.passes_token_check:
        return 1
    expected = None
    for operation, read in (("focused", diagnostics.read_focused), ("tree", diagnostics.read_tree),
                            ("geometry", diagnostics.read_geometry)):
        try:
            result = read()
        except OSError:
            reason = bridge.call("screen.probe", {"operation": operation})
            print(f"FAIL screen.{operation}: {reason or 'foreground changed between attempts'}", flush=True)
            return 1

        target = result.target
        if target.hwnd != security.hwnd or (expected is not None and target != expected):
            print("FAIL: foreground changed between reads", flush=True)
            return 1
        expected = target
        print(f"PASS screen.{operation}: content PID={target.pid}; frame HWND={target.hwnd}; "
              f"focus scope HWND={target.focus_hwnd}", flush=True)
        if operation == "tree":
            print(f"Verified nodes: {len(result.nodes)}; redacted branches: {result.redacted_subtrees}", flush=True)

    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Read-only Windows UIA probe")
    parser.add_argument("--dll", type=Path, required=True)
    parser.add_argument("--delay", type=int, default=7)
    arguments = parser.parse_args()
    if sys.platform != "win32" or not 1 <= arguments.delay <= 30:
        parser.error("requires Windows and a delay between 1 and 30 seconds")
    try:
        sys.exit(run(Bridge(arguments.dll.resolve()), arguments.delay))
    except OSError as error:
        print(f"Diagnostic refused: {type(error).__name__}", file=sys.stderr)
        sys.exit(1)
