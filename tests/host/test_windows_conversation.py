from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from runtime import wire
from runtime.host.windows.conversation import Intent, classify, local_answer
from runtime.host.windows.preview import VoicePreview
from runtime.host.windows.preview_conversation import visible_answer
from runtime.host.windows.preview_setup import copy
from runtime.host.windows.tars import VisualDecision, answer_text
from runtime.overlaybridge import OverlayBridge
from tests.support.windows_preview import Host, TREE, immediate_wait


def test_questions_route_before_actions_without_confusing_a_polite_command() -> None:
    spanish = copy("es")

    assert classify("¿Cómo estás?", spanish) == Intent.QUESTION
    assert classify("¿Qué ves aquí?", spanish) == Intent.SCREEN
    assert classify("¿Puedes pulsar siete?", spanish) == Intent.ACTION
    assert classify("¿Qué ves aquí y pulsa el botón azul?", spanish) == Intent.ACTION
    assert classify("¿Cuál botón es azul?", spanish) == Intent.SCREEN
    assert classify("What do you see here and press the blue button?", copy("en")) == Intent.ACTION
    assert local_answer("¿Qué hora es?", spanish).startswith("Son las ")


def test_conversation_answer_stays_on_overlay_while_the_next_turn_listens() -> None:
    host = Host()
    host.diagnostics.refuse = True
    records = []
    events = []
    captures = 0

    class Speech:
        def transcribe(self, audio, language):
            return "¿Cómo estás?"

    def capture(check):
        nonlocal captures
        captures += 1
        if captures == 2:
            assert any(isinstance(record, wire.Overlay) and record.op == "note" and
                       record.text == "Estoy bien. ¿En qué te ayudo?" for record in records)
            preview.stop()
            check()
        return np.ones(1280, dtype=np.float32)

    preview = VoicePreview(host, OverlayBridge(records.append), lambda kind, data: events.append((kind, data)),
                           language="es", load=lambda: (Speech(), None), capture=capture, wait=immediate_wait,
                           respond=lambda *_: "Estoy bien. ¿En qué te ayudo?")
    preview.start()
    preview._thread.join(2)

    assert captures == 2
    assert [value["value"] for kind, value in events if kind == "state"].count("listening") == 2
    assert not any(kind == "error" for kind, _ in events)
    assert host.diagnostics.clicks == host.diagnostics.visual_clicks == []


def test_typed_question_interrupts_local_capture_and_keeps_session_alive() -> None:
    host = Host()
    host.diagnostics.refuse = True
    records = []
    events = []
    captures = 0

    def capture(check):
        nonlocal captures
        captures += 1
        if captures == 1:
            assert preview.submit_text("¿Cómo estás?", "es")
            check()
        assert any(isinstance(record, wire.Overlay) and record.text == "Estoy bien."
                   for record in records)
        preview.stop()
        check()

    preview = VoicePreview(host, OverlayBridge(records.append), lambda kind, data: events.append((kind, data)),
                           language="es", load=lambda: (object(), None), capture=capture,
                           wait=immediate_wait, respond=lambda *_: "Estoy bien.")
    preview.start()
    preview._thread.join(2)

    assert captures == 2
    assert not any(kind == "error" for kind, _ in events)
    assert host.diagnostics.clicks == host.diagnostics.visual_clicks == []


def test_typed_turn_refuses_dictation_and_clears_on_stop() -> None:
    preview = VoicePreview(Host(), OverlayBridge(lambda *_: None), lambda *_: None)
    assert not preview.submit_text("hello", "en")
    preview._dictation = True
    assert not preview.submit_text("hello", "en")
    preview._typed_turn = ("private", "en")
    preview.stop()
    assert preview._typed_turn is None


@pytest.mark.parametrize("raw", ["refused:windows_preview_focus_changed", "Traceback: secret path",
                                     "NativeCallError: private node", "0xC0000005"])
def test_technical_reply_is_replaced_before_overlay_display(raw: str) -> None:
    assert visible_answer(raw, "Intenta de nuevo.") == "Intenta de nuevo."


def test_double_escape_while_answer_is_thinking_prevents_late_overlay_text() -> None:
    host = Host()
    records = []
    events = []

    def capture(check):
        assert preview.submit_text("¿Cómo estás?", "es")
        check()

    def respond(_text, _code, _wording, _check):
        host.watcher.escape_detected = True
        preview.stop()
        return "private answer"

    preview = VoicePreview(host, OverlayBridge(records.append), lambda kind, data: events.append((kind, data)),
                           language="es", load=lambda: (object(), None), capture=capture,
                           wait=immediate_wait, respond=respond)
    preview.start()
    preview._thread.join(2)

    assert not any(isinstance(record, wire.Overlay) and record.op == "note" and
                   record.text == "private answer" for record in records)
    assert host.diagnostics.clicks == host.diagnostics.visual_clicks == []
    assert events[-1] == ("state", {"value": "stopped", "failed": False})


def test_visual_question_never_executes_a_model_suggested_click(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIRFLOW_CLOUD", "on")
    monkeypatch.setenv("AIRFLOW_UI_TARS_ENABLED", "1")
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.diagnostics.input_enabled = True
    records = []
    captures = 0

    class Speech:
        def transcribe(self, audio, language):
            return "¿Qué ves aquí?"

    def capture(check):
        nonlocal captures
        captures += 1
        if captures == 2:
            preview.stop()
            check()
        return np.ones(1280, dtype=np.float32)

    preview = VoicePreview(host, OverlayBridge(records.append), lambda *_: None, language="es",
                           load=lambda: (Speech(), None), capture=capture, wait=immediate_wait,
                           ask_visual=lambda *args, **kwargs: VisualDecision((100, 96), None))
    preview.start()
    preview._thread.join(2)

    assert any(isinstance(record, wire.Overlay) and record.text == copy("es")["unavailable_screen"]
               for record in records)
    assert host.diagnostics.visual_clicks == []


def test_non_action_with_no_uia_match_responds_instead_of_reporting_no_target() -> None:
    host = Host()
    records = []
    events = []
    captures = 0

    class Speech:
        def transcribe(self, audio, language):
            return "Tell me something interesting"

    class Selector:
        def prime(self, snapshot):
            return 0.0

        def plan(self, language, transcript, snapshot, history):
            return iter(())

    def capture(check):
        nonlocal captures
        captures += 1
        if captures == 2:
            preview.stop()
            check()
        return np.ones(1280, dtype=np.float32)

    preview = VoicePreview(host, OverlayBridge(records.append), lambda kind, data: events.append((kind, data)),
                           language="en", load=lambda: (Speech(), Selector()), capture=capture, wait=immediate_wait,
                           respond=lambda *_: "The sky looks blue because shorter wavelengths scatter more.")
    preview.start()
    preview._thread.join(2)

    assert any(isinstance(record, wire.Overlay) and record.text.startswith("The sky looks blue")
               for record in records)
    assert [value["value"] for kind, value in events if kind == "state"].count("listening") == 2
    assert not any(kind == "error" for kind, _ in events)


def test_action_without_uia_button_uses_opted_in_visual_coordinate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIRFLOW_CLOUD", "on")
    monkeypatch.setenv("AIRFLOW_UI_TARS_ENABLED", "1")
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.diagnostics.input_enabled = True
    host.diagnostics.tree = replace(TREE, redacted_subtrees=0)
    records = []
    captures = 0

    class Speech:
        def transcribe(self, audio, language):
            return "Press the canvas control"

    class Selector:
        def prime(self, snapshot):
            return 0.0

        def plan(self, language, transcript, snapshot, history):
            return iter(())

    def capture(check):
        nonlocal captures
        captures += 1
        if captures == 2:
            preview.stop()
            check()
        return np.ones(1280, dtype=np.float32)

    preview = VoicePreview(host, OverlayBridge(records.append), lambda *_: None, language="en",
                           load=lambda: (Speech(), Selector()), capture=capture, wait=immediate_wait,
                           ask_visual=lambda *args, **kwargs: VisualDecision((100, 96), None))
    preview.start()
    preview._thread.join(2)

    assert host.diagnostics.visual_clicks[0]["x"] == 100
    assert not host.diagnostics.clicks
    assert any(isinstance(record, wire.Overlay) and record.op == "ring" for record in records)


def test_text_only_visual_provider_never_accepts_action_syntax(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIRFLOW_CLOUD", "on")
    monkeypatch.setenv("AIRFLOW_UI_TARS_ENABLED", "1")
    monkeypatch.setenv("MODAL_KEY", "test-key")
    monkeypatch.setenv("MODAL_SECRET", "test-secret")
    sent = []

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": "Action: click(start_box='(500,500)')"}}]}

    def post(url, **kwargs):
        sent.append(kwargs)
        return Response()

    assert answer_text("How are you?", lambda: None, post=post) is None
    assert sent[0]["headers"] == {"Modal-Key": "test-key", "Modal-Secret": "test-secret"}
    assert all("image_url" not in str(message) for message in sent[0]["json"]["messages"])


def test_visual_provider_returns_a_short_text_only_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIRFLOW_CLOUD", "on")
    monkeypatch.setenv("AIRFLOW_UI_TARS_ENABLED", "1")
    monkeypatch.setenv("MODAL_KEY", "test-key")
    monkeypatch.setenv("MODAL_SECRET", "test-secret")

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": "Estoy aquí para ayudarte."}}]}

    assert answer_text("¿Cómo estás?", lambda: None, post=lambda *args, **kwargs: Response()) == (
        "Estoy aquí para ayudarte."
    )
