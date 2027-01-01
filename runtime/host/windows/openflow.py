from __future__ import annotations

from dataclasses import dataclass
import time
from typing import TYPE_CHECKING

from .feedback import PreviewFailure, Reason, observe
from .opendiag import write_open_diagnostic
from .preview_conversation import show_answer
from .preview_setup import copy

if TYPE_CHECKING:
    from .preview import VoicePreview

OPEN_SETTLE_SECONDS = 3


@dataclass(frozen=True)
class OpenRequest:
    name: str
    transcript: str
    qwen_raw: str | None


def open_app(preview: VoicePreview, request: OpenRequest) -> None:
    """Pin the launched app only after its accessibility tree settles."""
    if not observe(preview.host.actions.is_enabled):
        show_answer(preview, copy(preview.language)["open_disabled"])
        return

    resolved = preview.host.apps.resolve(request.name)
    outcome = "refused"
    try:
        preview.on_event("state", {"value": "thinking"})
        preview._note(copy(preview.language)["opening"], OPEN_SETTLE_SECONDS + 1)
        window = observe(lambda: preview.host.apps.open(request.name, request.transcript, preview._check))
        deadline = time.monotonic() + OPEN_SETTLE_SECONDS
        while True:
            preview._check()
            try:
                observe(lambda: preview.host.preview_reader.adopt(window))
                observe(preview.host.preview_reader.capture)
                outcome = "pinned"
                break
            except PreviewFailure as error:
                if error.reason not in (Reason.FOCUS_CHANGED, Reason.UIA_FAILED):
                    raise
                if time.monotonic() >= deadline:
                    preview.host.preview_reader.abandon()
                    preview._report(error.reason)
                    outcome = f"unverified:{error.reason.value}"
                    break
                preview.wait(0.1, preview._check)
    except PreviewFailure as error:
        outcome = f"refused:{error.reason.value}"
        raise
    finally:
        write_open_diagnostic(request.transcript, request.qwen_raw, resolved, outcome)
