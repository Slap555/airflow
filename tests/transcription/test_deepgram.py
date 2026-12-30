from __future__ import annotations

from io import BytesIO
import json
import wave

import httpx
import numpy as np
import pytest

from transcription.portable.deepgram import DeepgramSpeech, encode_audio, transcript_from


def test_cloud_transcription_sends_only_bounded_audio_with_opt_out() -> None:
    calls = []

    def post(url: str, **options: object) -> httpx.Response:
        calls.append((url, options))

        return httpx.Response(200, request=httpx.Request("POST", url), json={
            "results": {"channels": [{"alternatives": [{"transcript": " Calculadora "}]}]},
        })

    speech = DeepgramSpeech("test-credential", post=post)

    assert speech.transcribe(np.full(1280, .2, dtype=np.float32), "es") == "Calculadora"
    url, options = calls[0]
    assert url == "https://api.deepgram.com/v1/listen"
    assert options["params"] == {"model": "nova-3", "language": "es", "mip_opt_out": "true"}
    assert options["headers"]["Authorization"] == "Token test-credential"
    with wave.open(BytesIO(options["content"]), "rb") as recording:
        assert (recording.getnchannels(), recording.getframerate(), recording.getnframes()) == (1, 16000, 1280)


def test_automatic_language_uses_multilingual_recognition() -> None:
    calls = []

    def post(url: str, **options: object) -> httpx.Response:
        calls.append(options)

        return httpx.Response(200, request=httpx.Request("POST", url), json={
            "results": {"channels": [{"alternatives": [{"transcript": "Open calculator"}]}]},
        })

    assert DeepgramSpeech("test-credential", post=post).transcribe(np.ones(1280, dtype=np.float32), "auto")
    assert calls[0]["params"]["language"] == "multi"


@pytest.mark.parametrize("reply", [None, {}, {"results": {"channels": []}},
                                   {"results": {"channels": [{"alternatives": [{"transcript": 12}]}]}}])
def test_malformed_cloud_response_never_becomes_a_command(reply: object) -> None:
    with pytest.raises(ValueError, match="invalid speech response"):
        transcript_from(reply)


def test_invalid_audio_or_language_is_refused_before_network() -> None:
    calls = []
    speech = DeepgramSpeech("test-credential", post=lambda *args, **kwargs: calls.append(True))

    with pytest.raises(ValueError, match="unsupported language"):
        speech.transcribe(np.ones(1280, dtype=np.float32), "other")
    with pytest.raises(ValueError, match="invalid voice recording"):
        speech.transcribe(np.full(1280, np.nan, dtype=np.float32), "es")
    assert calls == []
    assert encode_audio(np.ones(1280, dtype=np.float32)).startswith(b"RIFF")


def test_offline_switch_refuses_the_next_turn_before_sending_audio() -> None:
    calls = []
    enabled = [True]

    def post(url: str, **options: object) -> httpx.Response:
        calls.append(url)

        return httpx.Response(200, request=httpx.Request("POST", url), json={
            "results": {"channels": [{"alternatives": [{"transcript": "ready"}]}]},
        })

    speech = DeepgramSpeech("test-credential", post=post, allowed=lambda: enabled[0])
    assert speech.transcribe(np.ones(1280, dtype=np.float32), "en") == "ready"
    enabled[0] = False

    with pytest.raises(PermissionError, match="disabled"):
        speech.transcribe(np.ones(1280, dtype=np.float32), "en")

    assert calls == ["https://api.deepgram.com/v1/listen"]


def test_live_audio_ends_only_after_provider_confirms_the_turn() -> None:
    connections = []

    class Socket:
        def __init__(self) -> None:
            self.sent = []
            self.events = [
                {"type": "Results", "is_final": False, "speech_final": False,
                 "channel": {"alternatives": [{"transcript": "interim"}]}},
                {"type": "Results", "is_final": True, "speech_final": True,
                 "channel": {"alternatives": [{"transcript": "siete"}]}},
            ]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def send(self, audio):
            self.sent.append(audio)

        def recv(self, *, timeout):
            if not self.events:
                raise TimeoutError()
            return json.dumps(self.events.pop(0))

    def connect(url, **kwargs):
        connections.append((url, kwargs))
        return Socket()

    speech = DeepgramSpeech("test-credential")
    assert speech.stream([np.ones(1280, dtype=np.float32)], "es", lambda: None, connect) == "siete"
    url, options = connections[0]
    assert "endpointing=500" in url and "utterance_end_ms=1000" in url
    assert options["additional_headers"] == {"Authorization": "Token test-credential"}


def test_live_audio_refuses_offline_before_opening_socket() -> None:
    speech = DeepgramSpeech("test-credential", allowed=lambda: False)

    with pytest.raises(PermissionError, match="disabled"):
        speech.stream([], "es", lambda: None, lambda *args, **kwargs: None)
