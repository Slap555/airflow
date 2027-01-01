from __future__ import annotations

import numpy as np

from runtime import wire
from runtime.host.windows.preview import VoicePreview
from runtime.overlaybridge import OverlayBridge
from tests.support.windows_preview import Host, Selector, Speech, immediate_wait


def test_typed_question_then_action_keeps_one_guard_and_one_session(monkeypatch) -> None:
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.diagnostics.input_enabled = True
    records = []
    events = []
    turns = 0

    def capture(check):
        nonlocal turns
        turns += 1
        if turns == 1:
            assert preview.submit_text("¿Cómo estás?", "es")
        elif turns == 2:
            assert preview.submit_text("Pulsa el botón siete", "es")
        else:
            preview.stop()
        check()
        return np.ones(1280, dtype=np.float32)

    preview = VoicePreview(host, OverlayBridge(records.append), lambda kind, data: events.append((kind, data)),
                           language="es", load=lambda: (Speech(), Selector(host)), capture=capture,
                           wait=immediate_wait, respond=lambda *_: "Estoy bien.")
    preview.start()
    preview._thread.join(2)

    assert turns == 3
    assert host.watcher.starts == 1
    assert len(host.diagnostics.clicks) == 1
    assert host.diagnostics.invocations == []
    assert any(isinstance(record, wire.Overlay) and record.text == "Estoy bien." for record in records)
    assert any(isinstance(record, wire.Overlay) and record.op == "ring" for record in records)
    assert [data["value"] for kind, data in events if kind == "state"].count("listening") == 3
    assert not any(kind == "error" for kind, _ in events)
