from __future__ import annotations

from dataclasses import dataclass

from .schema import (
    INVALID_REPLY, MAXIMUM_INT32, MAXIMUM_UINT32, MAXIMUM_UINT64, MINIMUM_INT32,
    parse_integer, parse_record,
)


@dataclass(frozen=True)
class ReadFailure:
    stage: str
    reason: str
    hwnd: int | None
    pid: int | None
    depth: int | None
    node: int | None
    child_index: int | None
    hresult: int | None
    control_type: int | None = None
    variant_type: int | None = None


@dataclass(frozen=True)
class ReadReport:
    result: object
    failure: ReadFailure | None
    warnings: tuple[ReadFailure, ...]


def _optional(value: object, minimum: int, maximum: int) -> int | None:
    return None if value is None else parse_integer(value, minimum, maximum)


def _message(value: object) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= 160 or not all(
        character.isascii() and (character.isalnum() or character in " _-,.") for character in value
    ):
        raise OSError(INVALID_REPLY)
    return value


def parse_failure(answer: object) -> ReadFailure:
    """Read static guard/provider diagnostics, never arbitrary UIA exception text."""
    fields = ("stage", "reason", "hwnd", "pid", "depth", "node", "child_index", "hresult")
    optional = ("control_type", "variant_type")
    if not isinstance(answer, dict):
        raise OSError(INVALID_REPLY)
    record = parse_record(answer, fields + tuple(field for field in optional if field in answer))
    return ReadFailure(
        stage=_message(record["stage"]), reason=_message(record["reason"]),
        hwnd=_optional(record["hwnd"], 0, MAXIMUM_UINT64),
        pid=_optional(record["pid"], 1, MAXIMUM_UINT32),
        depth=_optional(record["depth"], 0, 32),
        node=_optional(record["node"], 0, 2048),
        child_index=_optional(record["child_index"], 0, MAXIMUM_INT32),
        hresult=_optional(record["hresult"], MINIMUM_INT32, MAXIMUM_INT32),
        control_type=_optional(record.get("control_type"), MINIMUM_INT32, MAXIMUM_INT32),
        variant_type=_optional(record.get("variant_type"), 0, (1 << 16) - 1),
    )


def parse_report(answer: object) -> ReadReport:
    """Decode the atomic inspection envelope, refusing mixed success and failure."""
    record = parse_record(answer, ("result", "failure", "warnings"))
    result, failure, warnings = record["result"], record["failure"], record["warnings"]
    if (result is None) == (failure is None) or not isinstance(warnings, list) or len(warnings) > 32:
        raise OSError(INVALID_REPLY)
    return ReadReport(result, None if failure is None else parse_failure(failure),
                      tuple(parse_failure(warning) for warning in warnings))
