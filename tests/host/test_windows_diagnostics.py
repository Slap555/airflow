from __future__ import annotations


import pytest

from runtime.host.windows.host import WindowsHost
from runtime.host.windows.schema import parse_focused, parse_guard, parse_security
from tools.scripts.windows_native import check_escape, wait_for_escape


class DiagnosticTransport:
    def __init__(self, answers: dict[str, object]) -> None:
        self.answers = answers
        self.calls: list[str] = []

    def call(self, operation: str, payload: dict[str, object]) -> object:
        assert payload == {}
        self.calls.append(operation)
        answer = self.answers[operation]
        if isinstance(answer, OSError):
            raise answer

        return answer


def focused_record() -> dict[str, object]:
    return {
        "target": {"hwnd": 12, "focus_hwnd": 13, "pid": 14, "runtime_id": [42, -7]},
        "control_type": 50004,
    }


def security_record() -> dict[str, object]:
    return {
        "hwnd": 12,
        "caller": {"pid": 15, "elevated": False, "ui_access": False, "integrity_rid": 0x2000},
        "target": {"pid": 14, "elevated": False, "ui_access": False, "integrity_rid": 0x2000},
        "passes_token_check": True,
    }


def guard_record(**fields: object) -> dict[str, object]:
    return {
        "generation": 1, "installed": True, "heartbeat_recent": True,
        "stopped": False, "escape_detected": False, "armed": True, **fields,
    }


def test_diagnostics_are_explicit_and_do_not_enable_any_engine_capability() -> None:
    transport = DiagnosticTransport({
        "screen.focused": focused_record(), "security.foreground": security_record(), "guard.status": guard_record(),
    })
    candidate = WindowsHost(transport)
    assert transport.calls == []

    assert candidate.diagnostics.read_focused().target.runtime_id == (42, -7)
    assert candidate.diagnostics.read_security().target.integrity_rid == 0x2000
    assert candidate.diagnostics.guard_status().armed

    for capability in ("input", "screen", "apps", "browser", "pixels", "clipboard"):
        with pytest.raises(PermissionError):
            getattr(candidate, capability)
    assert candidate.guards.secure_input_active()
    assert all(grant is None for grant in candidate.permissions.status().values())
    assert transport.calls == ["screen.focused", "security.foreground", "guard.status"]


@pytest.mark.parametrize("field, invalid", [
    ("pid", True), ("hwnd", 0), ("focus_hwnd", -1),
    ("runtime_id", []), ("runtime_id", [True]), ("runtime_id", [1 << 31]), ("runtime_id", [1] * 65),
])
def test_focused_identity_rejects_malformed_native_replies(field: str, invalid: object) -> None:
    record = focused_record()
    record["target"][field] = invalid

    with pytest.raises(OSError, match="invalid native diagnostic reply"):
        parse_focused(record)


def test_focus_metadata_refuses_unexpected_content() -> None:
    record = focused_record()
    record["name"] = "not part of the minimal diagnostic"

    with pytest.raises(OSError):
        parse_focused(record)


def test_elevated_target_is_reported_without_authorizing_access() -> None:
    record = security_record()
    record["target"]["elevated"] = True
    record["passes_token_check"] = False

    status = parse_security(record)

    assert status.target.elevated
    assert not status.passes_token_check


@pytest.mark.parametrize("fields", [
    {"elevated": True}, {"ui_access": True}, {"integrity_rid": 0x3000}, {"integrity_rid": 0x2100},
])
def test_security_refuses_a_safe_verdict_that_disagrees_with_token_metadata(fields: dict[str, object]) -> None:
    record = security_record()
    record["target"].update(fields)

    with pytest.raises(OSError):
        parse_security(record)


def test_unverified_native_security_does_not_become_a_permission() -> None:
    candidate = WindowsHost(DiagnosticTransport({"security.foreground": OSError("native refusal")}))

    with pytest.raises(OSError):
        candidate.diagnostics.read_security()

    assert candidate.guards.secure_input_active()


@pytest.mark.parametrize("fields", [
    {"generation": True}, {"generation": None}, {"stopped": True}, {"installed": False},
    {"escape_detected": True}, {"heartbeat_recent": False}, {"armed": 1},
])
def test_guard_status_rejects_inconsistent_or_invalid_replies(fields: dict[str, object]) -> None:
    with pytest.raises(OSError):
        parse_guard(guard_record(**fields))


def test_observer_requires_explicit_start_and_disabled_native_input() -> None:
    transport = DiagnosticTransport({"system.input_enabled": False, "guard.start": 7, "guard.stop": True})
    diagnostics = WindowsHost(transport).diagnostics

    assert diagnostics.start_observer() == 7
    diagnostics.stop_observer()

    assert transport.calls == ["system.input_enabled", "guard.start", "guard.stop"]


@pytest.mark.parametrize("flag", [True, "false", None, OSError("missing operation")])
def test_observer_never_starts_if_native_input_is_enabled_or_unknown(flag: object) -> None:
    transport = DiagnosticTransport({"system.input_enabled": flag})

    with pytest.raises(OSError):
        WindowsHost(transport).diagnostics.start_observer()

    assert transport.calls == ["system.input_enabled"]


def test_manual_observer_accepts_only_a_verified_double_escape() -> None:
    transport = DiagnosticTransport({
        "guard.status": guard_record(stopped=True, escape_detected=True, armed=False),
    })

    wait_for_escape(WindowsHost(transport).diagnostics, 1, 1)


@pytest.mark.parametrize("status", [
    guard_record(stopped=True, armed=False),
    guard_record(generation=2, stopped=True, escape_detected=True, armed=False),
    guard_record(stopped=True, escape_detected=True, heartbeat_recent=False, armed=False),
])
def test_stop_without_a_matching_healthy_escape_event_is_not_success(status: dict[str, object]) -> None:
    diagnostics = WindowsHost(DiagnosticTransport({"guard.status": status})).diagnostics

    with pytest.raises(OSError):
        wait_for_escape(diagnostics, 1, 1)


def test_manual_observer_cleans_up_even_when_native_start_fails() -> None:
    transport = DiagnosticTransport({
        "guard.status": guard_record(generation=None, installed=False, heartbeat_recent=False, stopped=True, armed=False),
        "system.input_enabled": False, "guard.start": OSError("hook unavailable"), "guard.stop": True,
    })

    with pytest.raises(OSError, match="hook unavailable"):
        check_escape(WindowsHost(transport).diagnostics)

    assert transport.calls == ["guard.status", "system.input_enabled", "guard.start", "guard.stop"]
