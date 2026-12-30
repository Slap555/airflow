from __future__ import annotations

import json

MAX_TRANSCRIPT_CHARS = 4096


class Turn:
    def __init__(self) -> None:
        self._segments: list[str] = []
        self._finished = False

    def accept(self, message: str) -> bool:
        """Accumulate finalized segments until Deepgram confirms the utterance."""
        reply = json.loads(message)
        if not isinstance(reply, dict):
            raise ValueError("invalid speech event")
        if reply.get("type") == "UtteranceEnd":
            self._finished = bool(self._segments)
            return self._finished
        if reply.get("type") != "Results":
            return False

        transcript = reply["channel"]["alternatives"][0]["transcript"]
        if not isinstance(transcript, str):
            raise ValueError("invalid speech event")
        if reply.get("is_final") and transcript.strip():
            self._segments.append(transcript.strip())
        if len(" ".join(self._segments)) > MAX_TRANSCRIPT_CHARS:
            raise ValueError("speech turn too long")

        self._finished = reply.get("speech_final") is True and bool(self._segments)
        return self._finished

    @property
    def text(self) -> str:
        """Return only confirmed final text."""
        return " ".join(self._segments) if self._finished else ""
