from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from action.selector_policy import _missing_match, _unexpected_open, validate
from runtime.actions import VERBS, LineStream
from runtime.host.windows import Bridge, WindowsHost
from runtime.host.windows.preview import build_models, select_target
from runtime.host.windows.preview_audio import record
from runtime.lang import fold
from runtime.planner import Call
from runtime.snapshot import Snapshot
from runtime.stopflag import StopFlag


def reason(raw: str, call: Call, snapshot: Snapshot, transcript: str) -> str:
    if call.confidence < 0.0:
        return "confidence_below_threshold"

    lines = LineStream()
    actions = lines.feed(raw + "\n")
    if lines.errors:
        return "action_parse_failed"

    screen_ids = {item.id for item in snapshot.elements}
    targets = {target for action in actions for target in (action.target, action.target2)
               if target is not None}
    if targets - screen_ids:
        return "target_not_on_screen"
    if targets - set(call.candidates):
        return "target_not_in_prefilter_shortlist"

    checked = validate(actions, call.candidates, VERBS, screen_ids)
    if checked != actions:
        return "action_not_in_shortlist_or_not_allowed"
    if _unexpected_open("es", transcript, checked):
        return "unexpected_open"
    if _missing_match(snapshot, call.candidates, checked):
        return "duplicate_target_missing_from_shortlist"
    if select_target(checked) is None:
        return "not_one_verified_press_with_optional_done"
    return "verified_target"


def probe(dll: Path) -> dict[str, object]:
    host = WindowsHost(Bridge(dll))
    if host.native_version() != 1 or host.diagnostics.is_input_enabled_in_dll():
        raise OSError("an ABI 1 read-only DLL is required")

    stop = StopFlag()
    watcher = host.guards.escape_watcher(stop)
    if not watcher.start():
        raise OSError("Escape observer unavailable")

    try:
        speech, selector = build_models()
        print("Focus Calculator within 3 seconds; then say the visible button during 6 seconds.", flush=True)
        time.sleep(3)
        screen = host.preview_reader.capture()

        def check() -> None:
            if stop.is_set():
                raise OSError("preview stopped")
            host.preview_reader.require_focus(screen.tree.target)

        audio = record(check)
        check()
        transcript = speech.transcribe(audio, "es") if audio.size else ""
        if not transcript.strip():
            return {"transcription": transcript, "uia_nodes": len(screen.tree.nodes),
                    "prefilter_button": [], "qwen_raw": None, "validation": "no_speech"}

        selector.prime(screen.snapshot)
        raw, call = selector.decide("es", transcript, screen.snapshot, [])
        check()
        projected_ids = {item.id for item in screen.snapshot.elements}
        buttons = [{"uia_name": node.name, "id": index + 1,
                    "in_snapshot": index + 1 in projected_ids,
                    "in_prefilter": index + 1 in call.candidates}
                   for index, node in enumerate(screen.tree.nodes)
                   if node.control_type == 50000 and node.name and fold(node.name) in {"siete", "7"}]
        return {"transcription": transcript, "uia_nodes": len(screen.tree.nodes),
                "prefilter_button": buttons, "qwen_raw": raw,
                "validation": reason(raw, call, screen.snapshot, transcript)}
    finally:
        watcher.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Opt-in, console-only local voice selector diagnostic")
    parser.add_argument("--dll", type=Path, required=True)
    arguments = parser.parse_args()
    if sys.platform != "win32":
        parser.error("requires Windows")

    try:
        print(json.dumps(probe(arguments.dll.resolve(strict=True)), ensure_ascii=False), flush=True)
    except Exception as error:
        print(json.dumps({"error_type": type(error).__name__}), flush=True)
        raise SystemExit(2) from None
