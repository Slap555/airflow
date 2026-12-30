"""Opt-in console diagnostic for the local voice-to-open-app path on Windows."""
from __future__ import annotations

import argparse
import json
import time

from runtime.host.windows.catalog import spoken_open
from runtime.host.windows.host import WindowsHost
from runtime.host.windows.preview import build_models
from runtime.host.windows.preview_audio import record
from runtime.stopflag import StopFlag
from transcription.langid import detect


def report(step: str, **data: object) -> None:
    print(json.dumps({"step": step, **data}, ensure_ascii=False), flush=True)


def diagnose(language: str) -> None:
    host = WindowsHost()
    stop = StopFlag()
    watcher = host.guards.escape_watcher(stop)
    if not watcher.start():
        raise RuntimeError("physical stop observer unavailable")

    def check() -> None:
        if stop.is_set():
            raise InterruptedError("double Escape")

    try:
        speech, selector = build_models()
        report("ready", message="Focus a normal window within three seconds")
        for _ in range(30):
            check()
            time.sleep(0.1)
        screen = host.preview_reader.capture()

        def verify() -> None:
            check()
            host.preview_reader.require_focus(screen.tree.target)

        audio = record(verify)
        verify()
        if not audio.size:
            report("transcription", text="")
            return
        text = speech.transcribe(audio, language)
        verify()
        report("transcription", text=text)
        code = detect(text, ["en", "es"]) if language == "auto" else language
        alias = spoken_open(text, code)
        report("route", detected_language=code, alias=alias)

        resolved = host.apps.resolve(alias) if alias else None
        report("resolve", alias=alias, result=resolved)
        try:
            selector.prime(screen.snapshot)
            raw, _call = selector.decide(code, text, screen.snapshot, [])
            verify()
            report("qwen_diagnostic", raw=raw, production_route="exact" if alias else "model")
        except Exception as error:  # noqa: BLE001  the diagnostic must still test the exact app route
            report("qwen_diagnostic", failure=type(error).__name__)

        if resolved is None:
            return
        try:
            window = host.apps.open(alias, text, check)
            host.preview_reader.adopt(window)
            report("launch", result="pinned", hwnd=window.hwnd, pid=window.frame_pid)
        except (OSError, PermissionError) as error:
            report("launch", result="refused", kind=type(error).__name__, reason=str(error))
    finally:
        host.preview_reader.unpin()
        watcher.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--language", choices=("en", "es", "auto"), default="es")
    args = parser.parse_args()
    try:
        diagnose(args.language)
    except (OSError, PermissionError, ValueError, RuntimeError, InterruptedError) as error:
        report("failure", kind=type(error).__name__, reason=str(error))
        raise SystemExit(2) from None
