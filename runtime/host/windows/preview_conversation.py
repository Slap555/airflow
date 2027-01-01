from __future__ import annotations

from typing import TYPE_CHECKING

import httpx

from . import tars
from .conversation import Intent, classify
from .feedback import PreviewFailure, observe

if TYPE_CHECKING:
    from .preview import VoicePreview

ANSWER_SECONDS = 8
INTERNAL_MARKERS = ("refused:", "traceback", "nativecallerror", "windows_preview_", "0xc0000005")


def visible_answer(answer: str, fallback: str) -> str:
    """Keep internal diagnostics out of the floating user response."""
    if not answer.strip() or any(marker in answer.casefold() for marker in INTERNAL_MARKERS):
        return fallback
    return answer[:180].replace("\r", " ").replace("\n", " ")


def show_answer(preview: VoicePreview, answer: str) -> None:
    """Leave a short answer visible while the next turn begins listening."""
    from .preview_setup import copy
    answer = visible_answer(answer, copy(preview.language)["unavailable_answer"])
    with preview._lock:
        preview._check()
        preview.overlay.clear()
        preview.overlay.note(answer, ms=ANSWER_SECONDS * 1000)
        preview._answer_visible = True


def respond_to_question(preview: VoicePreview, text: str, code: str, wording: dict) -> bool:
    """Answer ordinary speech or a consented visual question without desktop input."""
    intent = classify(text, wording)
    if intent not in (Intent.QUESTION, Intent.SCREEN):
        return False
    preview._note(wording["thinking_answer"], ANSWER_SECONDS)
    if intent == Intent.QUESTION:
        answer = preview.respond(text, code, wording, preview._check)
        preview._check()
        show_answer(preview, answer)
        return True
    if not tars.enabled():
        show_answer(preview, wording["unavailable_screen"])
        return True
    try:
        screen = observe(preview.host.preview_reader.capture)
        visual = preview.ask_visual(screen, preview.host.preview_reader, text, preview._check, question=True)
    except (PreviewFailure, httpx.HTTPError, OSError, ValueError):
        visual = None
    preview._check()
    show_answer(preview, visual.text if isinstance(visual, tars.VisualAnswer) else wording["unavailable_screen"])
    return True
