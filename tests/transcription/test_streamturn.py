from __future__ import annotations

import json

from transcription.portable.streamturn import Turn


def result(text: str, *, final: bool, speech_final: bool) -> str:
    return json.dumps({"type": "Results", "channel": {"alternatives": [{"transcript": text}]},
                       "is_final": final, "speech_final": speech_final})


def test_turn_waits_for_speech_final_and_ignores_interim_text() -> None:
    turn = Turn()

    assert not turn.accept(result("interim", final=False, speech_final=False))
    assert not turn.accept(result("pulsa el", final=True, speech_final=False))
    assert turn.accept(result("siete", final=True, speech_final=True))
    assert turn.text == "pulsa el siete"


def test_utterance_end_finishes_last_final_segment_without_replaying_interim() -> None:
    turn = Turn()

    assert not turn.accept(result("Calculadora", final=True, speech_final=False))
    assert turn.accept('{"type":"UtteranceEnd"}')
    assert turn.text == "Calculadora"
