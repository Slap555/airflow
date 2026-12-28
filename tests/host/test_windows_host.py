from __future__ import annotations

import sys

import pytest

from runtime import host
from runtime.guards import install, require_healthy
from runtime.host.windows.host import WindowsHost


class RecordingTransport:
    def __init__(self, result: object = 1) -> None:
        self.result = result
        self.calls: list[tuple[str, dict]] = []

    def call(self, operation: str, payload: dict) -> object:
        self.calls.append((operation, payload))
        if isinstance(self.result, OSError):
            raise self.result
        return self.result


def test_windows_host_selected_without_loading_the_native_library() -> None:
    candidate = host._make("win32")
    assert isinstance(candidate, WindowsHost)
    assert candidate.transport._native is None


def test_native_version_does_not_enable_input() -> None:
    transport = RecordingTransport()
    candidate = WindowsHost(transport=transport)
    assert candidate.native_version() == 1
    with pytest.raises(PermissionError, match="desktop execution is disabled"):
        candidate.input
    with pytest.raises(PermissionError, match="desktop execution is disabled"):
        candidate.screen
    assert transport.calls == [("system.version", {})]


@pytest.mark.parametrize("result", [True, 2, "1", None, OSError("missing DLL")])
def test_unavailable_or_invalid_native_version_is_not_ready(result: object) -> None:
    candidate = WindowsHost(transport=RecordingTransport(result))
    assert candidate.native_version() is None
    assert candidate.guards.secure_input_active()


def test_missing_guards_refuse_execution_and_keep_stop_set() -> None:
    candidate = WindowsHost(transport=RecordingTransport())
    guards = install(candidate.guards)
    assert not guards.is_healthy
    assert guards.stop.is_set()
    guards.stop.clear()
    assert guards.stop.is_set()
    with pytest.raises(PermissionError, match="cannot act without its guards"):
        require_healthy(guards)


def test_windows_permissions_do_not_claim_grants() -> None:
    candidate = WindowsHost()
    assert all(value is None for value in candidate.permissions.status().values())
    assert candidate.permissions.settings_url("microphone") == "ms-settings:privacy-microphone"


def test_mac_reader_is_inaccessible_on_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    from runtime.axtree import make_reader
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(PermissionError, match="Windows desktop execution is disabled"):
        make_reader()


def test_windows_server_permission_event_and_unknown_secure_input_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    import io
    import json

    from runtime.server import Server

    monkeypatch.setattr(sys, "platform", "win32")
    host.set_host(None)
    records = io.StringIO()
    try:
        server = Server(lambda **_: None, [], records)
        server._permissions_check()
        event = json.loads(records.getvalue())
        assert event["type"] == "permissions"
        assert all(event[key] == "unknown" for key in
                   ("accessibility", "microphone", "screen_recording", "automation"))
        assert server._is_secure_input_active()
    finally:
        host.set_host(None)
