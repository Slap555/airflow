from __future__ import annotations

from collections.abc import Callable
from io import BytesIO
import wave

import httpx
import numpy as np

from runtime.audio import SR

MAX_SECONDS = 30
ENDPOINT = "https://api.deepgram.com/v1/listen"


def encode_audio(audio: np.ndarray) -> bytes:
    """Encode bounded mono samples in memory as 16-bit PCM WAV."""
    if audio.ndim != 1 or not 0 < audio.size <= SR * MAX_SECONDS or not np.isfinite(audio).all():
        raise ValueError("invalid voice recording")

    samples = (np.clip(audio, -1, 1) * 32767).astype("<i2")
    output = BytesIO()
    with wave.open(output, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(SR)
        writer.writeframes(samples.tobytes())

    return output.getvalue()


def transcript_from(reply: object) -> str:
    """Read only the first transcript from a valid Deepgram response."""
    if not isinstance(reply, dict):
        raise ValueError("invalid speech response")

    try:
        alternatives = reply["results"]["channels"][0]["alternatives"]
        transcript = alternatives[0]["transcript"]
    except (KeyError, IndexError, TypeError) as error:
        raise ValueError("invalid speech response") from error

    if not isinstance(transcript, str):
        raise ValueError("invalid speech response")

    return transcript.strip()


class DeepgramSpeech:
    def __init__(self, key: str, post: Callable[..., httpx.Response] = httpx.post,
                 allowed: Callable[[], bool] = lambda: True) -> None:
        if not key or "\n" in key or "\r" in key:
            raise ValueError("missing speech provider credential")

        self._key = key
        self._post = post
        self._allowed = allowed

    def transcribe(self, audio: np.ndarray, language: str) -> str:
        """Send one consented utterance to Deepgram without saving it."""
        if language not in ("en", "es", "auto"):
            raise ValueError("unsupported language")
        if not self._allowed():
            raise PermissionError("cloud voice was disabled")

        recording = encode_audio(audio)
        response = self._post(
            ENDPOINT,
            params={"model": "nova-3", "language": "multi" if language == "auto" else language,
                    "mip_opt_out": "true"},
            headers={"Authorization": f"Token {self._key}", "Content-Type": "audio/wav"},
            content=recording,
            timeout=35,
        )
        response.raise_for_status()

        return transcript_from(response.json())
