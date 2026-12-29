from __future__ import annotations

from dataclasses import dataclass

from .schema import MAXIMUM_INT32, MAXIMUM_RUNTIME_ID, MAXIMUM_UINT32, MAXIMUM_UINT64, MINIMUM_INT32, parse_integer, parse_record


@dataclass(frozen=True)
class PinnedWindow:
    hwnd: int
    frame_pid: int
    root_runtime_id: tuple[int, ...]


def parse_pinned(answer: object) -> PinnedWindow:
    """Validate an identity issued by the native MTA worker."""
    record = parse_record(answer, ("hwnd", "frame_pid", "root_runtime_id"))
    identity = record["root_runtime_id"]
    if not isinstance(identity, list) or not 1 <= len(identity) <= MAXIMUM_RUNTIME_ID:
        raise OSError("invalid pinned UI Automation identity")

    return PinnedWindow(
        parse_integer(record["hwnd"], 1, MAXIMUM_UINT64),
        parse_integer(record["frame_pid"], 1, MAXIMUM_UINT32),
        tuple(parse_integer(part, MINIMUM_INT32, MAXIMUM_INT32) for part in identity),
    )
