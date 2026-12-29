from __future__ import annotations

from dataclasses import dataclass

from .schema import (
    FocusTarget, INVALID_REPLY, MAXIMUM_INT32, MAXIMUM_UINT64, MINIMUM_INT32,
    parse_integer, parse_record, parse_target,
)


@dataclass(frozen=True)
class Rectangle:
    left: int
    top: int
    right: int
    bottom: int


@dataclass(frozen=True)
class Geometry:
    target: FocusTarget
    monitor: int
    monitor_physical: Rectangle
    virtual_physical: Rectangle
    focus_physical: Rectangle
    scale_percent: int


def parse_rectangle(answer: object) -> Rectangle:
    record = parse_record(answer, ("left", "top", "right", "bottom"))
    left, top, right, bottom = (
        parse_integer(record[key], MINIMUM_INT32, MAXIMUM_INT32)
        for key in ("left", "top", "right", "bottom")
    )
    if left >= right or top >= bottom:
        raise OSError(INVALID_REPLY)

    return Rectangle(left, top, right, bottom)


def _contains(outer: Rectangle, inner: Rectangle) -> bool:
    return (outer.left <= inner.left < inner.right <= outer.right
            and outer.top <= inner.top < inner.bottom <= outer.bottom)


def parse_geometry(answer: object) -> Geometry:
    """Read an explicit monitor-anchored geometry snapshot, not a global DIP guess."""
    record = parse_record(answer, ("target", "monitor", "monitor_physical", "virtual_physical",
                                  "focus_physical", "scale_percent"))
    monitor = parse_rectangle(record["monitor_physical"])
    virtual = parse_rectangle(record["virtual_physical"])
    focus = parse_rectangle(record["focus_physical"])
    if not _contains(virtual, monitor) or not _contains(monitor, focus):
        raise OSError(INVALID_REPLY)

    return Geometry(parse_target(record["target"]), parse_integer(record["monitor"], 1, MAXIMUM_UINT64),
                    monitor, virtual, focus, parse_integer(record["scale_percent"], 100, 500))
