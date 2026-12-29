from __future__ import annotations

import argparse
from collections.abc import Callable
import json
from pathlib import Path
import sys
import time
from typing import TypeVar

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from runtime.host.windows import Bridge, WindowsHost
from runtime.host.windows.preview import build_models
from runtime.host.windows.preview_screen import project_screen
from runtime.stopflag import StopFlag

Result = TypeVar("Result")


def step(name: str, action: Callable[[], Result]) -> Result:
    print(json.dumps({"step": name, "phase": "start"}), flush=True)
    result = action()
    print(json.dumps({"step": name, "phase": "done"}), flush=True)
    return result


def reproduce(dll: Path, count: int, load_models: bool, use_hook: bool, geometry_first: bool) -> None:
    host = WindowsHost(Bridge(dll))
    if host.native_version() != 1 or host.diagnostics.is_input_enabled_in_dll():
        raise OSError("an ABI 1 read-only DLL is required")

    stop = StopFlag()
    watcher = host.guards.escape_watcher(stop) if use_hook else None
    try:
        if watcher is not None and not watcher.start():
            raise OSError("Escape observer unavailable")

        loaded_models = step("models", build_models) if load_models else None

        print(json.dumps({"step": "focus_delay", "seconds": 3}), flush=True)
        time.sleep(3)
        for index in range(count):
            if stop.is_set():
                raise OSError("Escape observer stopped")

            print(json.dumps({"iteration": index + 1}), flush=True)
            if geometry_first:
                geometry = step("geometry", host.diagnostics.read_geometry)
                tree = step("tree", host.diagnostics.read_tree)
            else:
                tree = step("tree", host.diagnostics.read_tree)
                geometry = step("geometry", host.diagnostics.read_geometry)
            step("focused", lambda: host.preview_reader.require_focus(tree.target))
            screen = step("project", lambda: project_screen(tree, geometry))
            step("require_focus", lambda: host.preview_reader.require_focus(screen.tree.target))
    finally:
        if watcher is not None:
            watcher.stop()
        print(json.dumps({"step": "observer_released"}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Content-free voice preview UIA crash reproducer")
    parser.add_argument("--dll", type=Path, required=True)
    parser.add_argument("--count", type=int, default=3)
    parser.add_argument("--skip-models", action="store_true")
    parser.add_argument("--skip-hook", action="store_true")
    parser.add_argument("--geometry-first", action="store_true")
    arguments = parser.parse_args()
    if sys.platform != "win32" or not 1 <= arguments.count <= 20:
        parser.error("requires Windows and 1 to 20 iterations")

    try:
        reproduce(arguments.dll.resolve(strict=True), arguments.count, not arguments.skip_models,
                  not arguments.skip_hook, arguments.geometry_first)
    except Exception as error:
        print(json.dumps({"step": "error", "type": type(error).__name__}), flush=True)
        raise SystemExit(2) from None
