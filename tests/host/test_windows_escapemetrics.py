from __future__ import annotations

import pytest

from runtime.host.windows.diagnostics import WindowsDiagnostics
from runtime.host.windows.escapemetrics import parse_escape_diagnostic
from tools.scripts.windows_escape import run, wait_for_escape


def stream(**fields: object) -> dict[str, object]:
    return {"down": 0, "up": 0, "distinct_down": 0, "repeat_down": 0,
            "last_interval_ms": None, "minimum_interval_ms": None, **fields}


def record(*, stopped: bool = False, detected: bool = False) -> dict[str, object]:
    physical = stream(down=2, up=1, distinct_down=2, last_interval_ms=400, minimum_interval_ms=400)
    return {
        "status": {"generation": 7, "installed": True, "heartbeat_recent": True,
                   "stopped": stopped, "escape_detected": detected, "armed": not stopped},
        "hook_thread_running": True,
        "heartbeat_age_ms": 10,
        "counts": {"events_total": 3, "physical": physical, "injected": stream()},
    }


class Observer:
    def __init__(self, snapshot: dict[str, object], *, enabled: bool = False) -> None:
        self.snapshot = snapshot
        self.enabled = enabled
        self.generation: int | None = None
        self.operations: list[tuple[str, dict[str, object]]] = []

    def call(self, operation: str, payload: dict[str, object]) -> object:
        self.operations.append((operation, payload))
        if operation == "system.version":
            return 1
        if operation == "system.input_enabled":
            return self.enabled
        if operation == "guard.status":
            return {"generation": self.generation, "installed": False, "heartbeat_recent": False,
                    "stopped": True, "escape_detected": False, "armed": False}
        if operation == "guard.start_diagnostic":
            self.generation = 7
            return 7
        if operation == "guard.escape_diagnostics":
            assert payload == {"generation": 7}
            return self.snapshot
        if operation == "guard.stop_owned":
            assert payload == {"generation": 7}
            self.generation = None
            return True
        raise AssertionError(operation)


def test_escape_snapshot_reports_only_aggregate_counters() -> None:
    diagnostic = parse_escape_diagnostic(record(), 7)
    assert diagnostic.counts.events_total == 3
    assert diagnostic.counts.physical.last_interval_ms == 400
    assert diagnostic.counts.injected.down == 0
    assert diagnostic.hook_thread_running


@pytest.mark.parametrize("changes", [
    {"repeat_down": 1},
    {"last_interval_ms": True},
    {"last_interval_ms": None},
    {"minimum_interval_ms": 401},
    {"key": "A"},
    {"text": "unexpected content"},
    {"timestamp": 1234},
])
def test_escape_stream_refuses_inconsistent_or_unexpected_fields(changes: dict[str, object]) -> None:
    snapshot = record()
    snapshot["counts"]["physical"].update(changes)
    with pytest.raises(OSError):
        parse_escape_diagnostic(snapshot, 7)


def test_escape_snapshot_requires_the_exact_generation_and_total() -> None:
    with pytest.raises(OSError):
        parse_escape_diagnostic(record(), 8)

    snapshot = record()
    snapshot["counts"]["events_total"] = 4
    with pytest.raises(OSError):
        parse_escape_diagnostic(snapshot, 7)


def test_diagnostic_is_not_enabled_in_an_input_enabled_dll() -> None:
    transport = Observer(record(), enabled=True)
    with pytest.raises(PermissionError):
        WindowsDiagnostics(transport).start_escape_diagnostic()
    assert transport.operations == [("system.input_enabled", {})]


def test_manual_diagnostic_reports_verified_escape_and_releases_observer(capsys: pytest.CaptureFixture[str]) -> None:
    transport = Observer(record(stopped=True, detected=True))
    run(WindowsDiagnostics(transport))

    assert transport.generation is None
    assert ("guard.stop_owned", {"generation": 7}) in transport.operations
    output = capsys.readouterr().out
    assert '"events_total":3' in output
    assert "PASS: verified double Escape" in output
    assert "Observer released." in output


def test_timeout_prints_final_counters_without_claiming_success(capsys: pytest.CaptureFixture[str]) -> None:
    transport = Observer(record())
    with pytest.raises(TimeoutError):
        wait_for_escape(WindowsDiagnostics(transport), 7, 0)

    output = capsys.readouterr().out
    assert "Final timeout snapshot" in output
    assert '"last_interval_ms":400' in output
    assert "PASS:" not in output


def test_hook_loss_is_a_failure_even_when_escape_is_latched(capsys: pytest.CaptureFixture[str]) -> None:
    snapshot = record(stopped=True, detected=True)
    snapshot["hook_thread_running"] = False
    transport = Observer(snapshot)
    with pytest.raises(OSError, match="hook thread"):
        run(WindowsDiagnostics(transport))

    assert transport.generation is None
    output = capsys.readouterr().out
    assert '"hook_thread_running":false' in output
    assert "PASS:" not in output
