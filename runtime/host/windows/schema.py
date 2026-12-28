from __future__ import annotations

from dataclasses import dataclass

MAXIMUM_UINT32 = (1 << 32) - 1
MAXIMUM_UINT64 = (1 << 64) - 1
MINIMUM_INT32 = -(1 << 31)
MAXIMUM_INT32 = (1 << 31) - 1
MAXIMUM_RUNTIME_ID = 64
HIGH_INTEGRITY_RID = 0x3000
INVALID_REPLY = "invalid native diagnostic reply"


@dataclass(frozen=True)
class FocusTarget:
    hwnd: int
    focus_hwnd: int
    pid: int
    runtime_id: tuple[int, ...]


@dataclass(frozen=True)
class FocusedElement:
    target: FocusTarget
    control_type: int


@dataclass(frozen=True)
class ProcessSecurity:
    pid: int
    elevated: bool
    ui_access: bool
    integrity_rid: int

    def is_restricted(self) -> bool:
        """Whether the token fails the local elevation and integrity policy."""
        return self.elevated or self.ui_access or self.integrity_rid >= HIGH_INTEGRITY_RID


@dataclass(frozen=True)
class ForegroundSecurity:
    hwnd: int
    caller: ProcessSecurity
    target: ProcessSecurity
    passes_token_check: bool


@dataclass(frozen=True)
class GuardStatus:
    generation: int | None
    installed: bool
    heartbeat_recent: bool
    stopped: bool
    escape_detected: bool
    armed: bool


def parse_boolean(answer: object) -> bool:
    """Require a JSON Boolean rather than a numeric or textual substitute."""
    if not isinstance(answer, bool):
        raise OSError(INVALID_REPLY)

    return answer


def parse_integer(answer: object, minimum: int, maximum: int) -> int:
    """Require a bounded JSON integer, excluding Boolean values."""
    if type(answer) is not int or not minimum <= answer <= maximum:
        raise OSError(INVALID_REPLY)

    return answer


def parse_record(answer: object, fields: tuple[str, ...]) -> dict[str, object]:
    if not isinstance(answer, dict) or set(answer) != set(fields):
        raise OSError(INVALID_REPLY)

    return answer


def parse_target(answer: object) -> FocusTarget:
    record = parse_record(answer, ("hwnd", "focus_hwnd", "pid", "runtime_id"))
    runtime_id = record["runtime_id"]

    if not isinstance(runtime_id, list) or not 1 <= len(runtime_id) <= MAXIMUM_RUNTIME_ID:
        raise OSError(INVALID_REPLY)

    return FocusTarget(
        hwnd=parse_integer(record["hwnd"], 1, MAXIMUM_UINT64),
        focus_hwnd=parse_integer(record["focus_hwnd"], 1, MAXIMUM_UINT64),
        pid=parse_integer(record["pid"], 1, MAXIMUM_UINT32),
        runtime_id=tuple(parse_integer(part, MINIMUM_INT32, MAXIMUM_INT32) for part in runtime_id),
    )


def parse_focused(answer: object) -> FocusedElement:
    """Decode metadata for the verified focused UIA element."""
    record = parse_record(answer, ("target", "control_type"))

    return FocusedElement(
        target=parse_target(record["target"]),
        control_type=parse_integer(record["control_type"], 1, MAXIMUM_INT32),
    )


def _parse_process(answer: object) -> ProcessSecurity:
    record = parse_record(answer, ("pid", "elevated", "ui_access", "integrity_rid"))

    return ProcessSecurity(
        pid=parse_integer(record["pid"], 1, MAXIMUM_UINT32),
        elevated=parse_boolean(record["elevated"]),
        ui_access=parse_boolean(record["ui_access"]),
        integrity_rid=parse_integer(record["integrity_rid"], 0, MAXIMUM_UINT32),
    )


def parse_security(answer: object) -> ForegroundSecurity:
    """Decode token metadata and refuse inconsistent policy reports."""
    record = parse_record(answer, ("hwnd", "caller", "target", "passes_token_check"))
    caller = _parse_process(record["caller"])
    target = _parse_process(record["target"])
    passes_token_check = parse_boolean(record["passes_token_check"])
    expected = not (caller.is_restricted() or target.is_restricted() or target.integrity_rid > caller.integrity_rid)

    if passes_token_check != expected:
        raise OSError(INVALID_REPLY)

    return ForegroundSecurity(
        hwnd=parse_integer(record["hwnd"], 1, MAXIMUM_UINT64),
        caller=caller, target=target, passes_token_check=passes_token_check,
    )


def parse_guard(answer: object) -> GuardStatus:
    """Decode a consistent, generation-specific stop observer snapshot."""
    record = parse_record(answer, ("generation", "installed", "heartbeat_recent", "stopped", "escape_detected", "armed"))
    generation = record["generation"]
    status = GuardStatus(
        generation=None if generation is None else parse_integer(generation, 1, MAXIMUM_UINT64),
        installed=parse_boolean(record["installed"]),
        heartbeat_recent=parse_boolean(record["heartbeat_recent"]),
        stopped=parse_boolean(record["stopped"]),
        escape_detected=parse_boolean(record["escape_detected"]),
        armed=parse_boolean(record["armed"]),
    )

    if not _is_consistent_guard(status):
        raise OSError(INVALID_REPLY)

    return status


def _is_consistent_guard(status: GuardStatus) -> bool:
    if status.generation is None:
        return status.stopped and not (
            status.installed or status.heartbeat_recent or status.escape_detected or status.armed
        )

    if status.escape_detected and not status.stopped:
        return False

    return status.armed == (status.installed and status.heartbeat_recent and not status.stopped) and (
        status.armed or status.stopped
    )
