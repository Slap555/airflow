from __future__ import annotations

from typing import TYPE_CHECKING

from runtime.hush import is_stop_phrase
from runtime.transcriptmask import HIDDEN_TEXT
from transcription.langid import detect
from transcription.portable.deepgram import DeepgramSpeech

from .catalog import spoken_open
from .feedback import PreviewFailure, Reason, TypedTurnReady, model_step
from .openflow import OpenRequest, open_app
from .preview_setup import LANGUAGES

if TYPE_CHECKING:
    from .escape import NativeEscapeWatcher
    from .preview import VoicePreview


def _capture(preview: VoicePreview, speech: object, language: str) -> str:
    if isinstance(speech, DeepgramSpeech):
        from .preview_audio import record_stream
        return model_step(lambda: record_stream(
            preview._capture_check,
            lambda chunks: speech.stream(chunks, language, preview._capture_check)), Reason.TRANSCRIPTION)
    audio = preview.capture(preview._capture_check)
    preview._capture_check()
    if audio.size == 0:
        raise PreviewFailure(Reason.NO_SPEECH)
    return model_step(lambda: speech.transcribe(audio, language), Reason.TRANSCRIPTION)


def listen(preview: VoicePreview, language: str, wording: dict[str, str], watcher: NativeEscapeWatcher) -> None:
    """One spoken or typed turn, returning to the same listening session."""
    speech, selector = preview._models
    typed = preview._next_typed()
    if typed is None:
        from .preview_audio import MAX_CAPTURE_SECONDS
        preview.on_event("state", {"value": "listening"})
        if preview._answer_visible:
            preview._answer_visible = False
        else:
            preview._note(wording["listening"], MAX_CAPTURE_SECONDS + 1)
        try:
            text = _capture(preview, speech, language)
        except TypedTurnReady:
            typed = preview._next_typed()
            if typed is None:
                preview._check()
                return
    if typed is not None:
        text, language = typed

    preview._check()
    if not text.strip():
        raise PreviewFailure(Reason.NO_SPEECH)
    preview.on_event("state", {"value": "thinking"})
    preview._note(wording["thinking_answer"], 120)
    preview._check()
    if is_stop_phrase(text):
        preview.stop_flag.set()
        return

    code = detect(text, list(LANGUAGES)) if language == "auto" else language
    preview.on_event("transcript", {"text": HIDDEN_TEXT, "lang": code})
    from .preview_conversation import respond_to_question
    if respond_to_question(preview, text, code, wording):
        return
    if (opening := spoken_open(text, code)) is not None:
        open_app(preview, OpenRequest(opening, text, None))
        return
    from .preview_visual import select_and_show
    select_and_show(preview, text, code, selector, wording, watcher)
