from __future__ import annotations

from dataclasses import dataclass

from .schema import (
    GuardStatus, INVALID_REPLY, MAXIMUM_UINT32, MAXIMUM_UINT64,
    parse_boolean, parse_guard, parse_integer, parse_record,
)


@dataclass(frozen=True)
class EscapeStream:
    down: int
    up: int
    distinct_down: int
    repeat_down: int
    last_interval_ms: int | None
    minimum_interval_ms: int | None


@dataclass(frozen=True)
class EscapeCounts:
    events_total: int
    physical: EscapeStream
    injected: EscapeStream


@dataclass(frozen=True)
class EscapeDiagnostic:
    status: GuardStatus
    hook_thread_running: bool
    heartbeat_age_ms: int | None
    counts: EscapeCounts


def _optional_integer(answer: object, maximum: int) -> int | None:
    return None if answer is None else parse_integer(answer, 0, maximum)


def _parse_stream(answer: object) -> EscapeStream:
    record = parse_record(answer, ("down", "up", "distinct_down", "repeat_down",
                                   "last_interval_ms", "minimum_interval_ms"))
    stream = EscapeStream(
        down=parse_integer(record["down"], 0, MAXIMUM_UINT64),
        up=parse_integer(record["up"], 0, MAXIMUM_UINT64),
        distinct_down=parse_integer(record["distinct_down"], 0, MAXIMUM_UINT64),
        repeat_down=parse_integer(record["repeat_down"], 0, MAXIMUM_UINT64),
        last_interval_ms=_optional_integer(record["last_interval_ms"], MAXIMUM_UINT32),
        minimum_interval_ms=_optional_integer(record["minimum_interval_ms"], MAXIMUM_UINT32),
    )
    if stream.distinct_down + stream.repeat_down != stream.down:
        raise OSError(INVALID_REPLY)

    intervals_present = stream.last_interval_ms is not None and stream.minimum_interval_ms is not None
    if stream.distinct_down < 2:
        if stream.last_interval_ms is not None or stream.minimum_interval_ms is not None:
            raise OSError(INVALID_REPLY)
    elif not intervals_present or stream.minimum_interval_ms > stream.last_interval_ms:
        raise OSError(INVALID_REPLY)

    return stream


def _parse_counts(answer: object) -> EscapeCounts:
    record = parse_record(answer, ("events_total", "physical", "injected"))
    physical = _parse_stream(record["physical"])
    injected = _parse_stream(record["injected"])
    total = parse_integer(record["events_total"], 0, MAXIMUM_UINT64)
    if total != physical.down + physical.up + injected.down + injected.up:
        raise OSError(INVALID_REPLY)

    return EscapeCounts(total, physical, injected)


def parse_escape_diagnostic(answer: object, generation: int) -> EscapeDiagnostic:
    """Reject malformed counters, other generations and any unexpected data."""
    record = parse_record(answer, ("status", "hook_thread_running", "heartbeat_age_ms", "counts"))
    status = parse_guard(record["status"])
    if status.generation != generation or status.generation is None:
        raise OSError(INVALID_REPLY)

    return EscapeDiagnostic(
        status=status,
        hook_thread_running=parse_boolean(record["hook_thread_running"]),
        heartbeat_age_ms=_optional_integer(record["heartbeat_age_ms"], MAXIMUM_UINT64),
        counts=_parse_counts(record["counts"]),
    )
