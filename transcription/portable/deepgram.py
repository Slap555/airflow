from __future__ import annotations

from collections.abc import Callable
from io import BytesIO
import wave

import httpx
import numpy as np

from runtime.audio import SR
from transcription.portable.streamturn import Turn

MAX_SECONDS = 30
ENDPOINT = "https://api.deepgram.com/v1/listen"
LIVE_ENDPOINT = "wss://api.deepgram.com/v1/listen"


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

    def stream(self, chunks, language: str, check: Callable[[], None], connect=None) -> str:
        """Send live mono PCM until the provider confirms a spoken turn."""
        if language not in ("en", "es", "auto") or not self._allowed():
            raise PermissionError("cloud voice was disabled")
        if connect is None:
            from websockets.sync.client import connect as websocket_connect
            connect = websocket_connect

        from urllib.parse import urlencode
        options = {"model": "nova-3", "language": "multi" if language == "auto" else language,
                   "encoding": "linear16", "sample_rate": SR, "channels": 1,
                   "interim_results": "true", "endpointing": 500, "utterance_end_ms": 1000,
                   "mip_opt_out": "true"}
        turn = Turn()
        with connect(f"{LIVE_ENDPOINT}?{urlencode(options)}",
                     additional_headers={"Authorization": f"Token {self._key}"}, open_timeout=10) as socket:
            for index, chunk in enumerate(chunks):
                check()
                if not self._allowed():
                    raise PermissionError("cloud voice was disabled")
                samples = np.asarray(chunk, dtype=np.float32)
                if samples.shape != (1280,) or not np.isfinite(samples).all():
                    raise ValueError("invalid microphone chunk")
                socket.send((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
                try:
                    while True:
                        if turn.accept(socket.recv(timeout=0.01)):
                            check()
                            return turn.text
                except TimeoutError:
                    pass
                if index + 1 >= MAX_SECONDS * SR // 1280:
                    break
            check()
            return ""
