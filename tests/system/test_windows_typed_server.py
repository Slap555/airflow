from __future__ import annotations

import io

from runtime import server as server_module, wire


def test_windows_say_uses_live_preview_instead_of_desktop_command_runner(monkeypatch):
    class Preview:
        def __init__(self):
            self.turns = []

        def submit_text(self, text, language):
            self.turns.append((text, language))
            return True

    preview = Preview()
    service = server_module.Server(lambda **_: preview, [], io.StringIO(),
                                   detect_language=lambda _: "es")
    monkeypatch.setattr(server_module.sys, "platform", "win32")
    service._service = preview
    service._say(wire.Say("¿Cómo estás?", None))
    assert preview.turns == [("¿Cómo estás?", "es")]
    assert not service._say_jobs.is_busy()
