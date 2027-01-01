from __future__ import annotations

import sys

from . import wire
from .transcriptmask import HIDDEN_TEXT


def route(server, record: wire.Say, detector) -> None:
    """Deliver typed requests through the active session's appropriate command path."""
    if HIDDEN_TEXT in record.text:
        return
    language = record.lang or detector(record.text)
    if sys.platform == "win32" and (submit := getattr(server._service, "submit_text", None)):
        if not submit(record.text, language):
            server._send(wire.Error("windows_typed_turn_unavailable", False))
        return
    server._say_jobs.put(record.text, language)
