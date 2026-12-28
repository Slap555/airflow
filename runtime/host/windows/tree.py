from __future__ import annotations

from dataclasses import dataclass

from .schema import (
    FocusTarget, INVALID_REPLY, MAXIMUM_INT32, MAXIMUM_RUNTIME_ID, MINIMUM_INT32,
    parse_target, parse_record, parse_boolean, parse_integer,
)

MAX_NODES = 2048
MAX_DEPTH = 32
MAX_NAME = 512
PRIVATE_CONTROL_TYPES = frozenset({50004, 50020, 50030})


@dataclass(frozen=True)
class TreeNode:
    parent: int | None
    runtime_id: tuple[int, ...]
    control_type: int
    name: str | None
    bounds_physical: tuple[int, int, int, int] | None
    enabled: bool
    focusable: bool
    offscreen: bool


@dataclass(frozen=True)
class ForegroundTree:
    target: FocusTarget
    nodes: tuple[TreeNode, ...]
    redacted_subtrees: int


def _bounds(value: object) -> tuple[int, int, int, int] | None:
    if value is None:
        return None

    if not isinstance(value, list) or len(value) != 4:
        raise OSError(INVALID_REPLY)

    left, top, right, bottom = (parse_integer(part, MINIMUM_INT32, MAXIMUM_INT32) for part in value)
    if left >= right or top >= bottom:
        raise OSError(INVALID_REPLY)

    return left, top, right, bottom


def _node(value: object, index: int) -> TreeNode:
    node = parse_record(value, ("parent", "runtime_id", "control_type", "name", "bounds_physical",
                           "enabled", "focusable", "offscreen"))
    parent = node["parent"]
    if (parent is None) != (index == 0):
        raise OSError(INVALID_REPLY)

    identity = node["runtime_id"]
    name = node["name"]
    control_type = parse_integer(node["control_type"], 1, MAXIMUM_INT32)
    if not isinstance(identity, list) or not 1 <= len(identity) <= MAXIMUM_RUNTIME_ID:
        raise OSError(INVALID_REPLY)

    if name is not None and (not isinstance(name, str) or len(name) > MAX_NAME
                             or control_type in PRIVATE_CONTROL_TYPES):
        raise OSError(INVALID_REPLY)

    return TreeNode(
        parent=None if parent is None else parse_integer(parent, 0, index - 1),
        runtime_id=tuple(parse_integer(part, MINIMUM_INT32, MAXIMUM_INT32) for part in identity),
        control_type=control_type, name=name, bounds_physical=_bounds(node["bounds_physical"]),
        enabled=parse_boolean(node["enabled"]), focusable=parse_boolean(node["focusable"]),
        offscreen=parse_boolean(node["offscreen"]),
    )


def parse_tree(answer: object) -> ForegroundTree:
    """Reject malformed trees, duplicate identities, unbounded depth and missing focus."""
    record = parse_record(answer, ("target", "nodes", "redacted_subtrees"))
    target = parse_target(record["target"])
    values = record["nodes"]
    if not isinstance(values, list) or not 1 <= len(values) <= MAX_NODES:
        raise OSError(INVALID_REPLY)

    redacted = parse_integer(record["redacted_subtrees"], 0, MAX_NODES - len(values))
    nodes = tuple(_node(value, index) for index, value in enumerate(values))
    identities = {node.runtime_id for node in nodes}
    if len(identities) != len(nodes) or target.runtime_id not in identities:
        raise OSError(INVALID_REPLY)

    depths: list[int] = []
    for node in nodes:
        depth = 0 if node.parent is None else depths[node.parent] + 1
        if depth > MAX_DEPTH:
            raise OSError(INVALID_REPLY)
        depths.append(depth)

    return ForegroundTree(target, nodes, redacted)
