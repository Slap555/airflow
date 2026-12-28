from __future__ import annotations

import pytest

from runtime.host.windows.tree import parse_tree


def tree() -> dict:
    root = {
        "parent": None, "runtime_id": [1], "control_type": 50032,
        "name": "Window", "bounds_physical": [-100, 0, 100, 100],
        "enabled": True, "focusable": False, "offscreen": False,
    }
    return {
        "target": {"hwnd": 12, "focus_hwnd": 13, "pid": 14, "runtime_id": [2]},
        "nodes": [root, {**root, "parent": 0, "runtime_id": [2],
                         "control_type": 50004, "name": None, "focusable": True}],
        "redacted_subtrees": 1,
    }


def test_tree_is_local_and_redacted() -> None:
    result = parse_tree(tree())
    assert result.nodes[0].bounds_physical == (-100, 0, 100, 100)
    assert result.nodes[1].name is None
    assert result.nodes[1].parent == 0
    assert result.redacted_subtrees == 1


@pytest.mark.parametrize("change", [
    {"parent": 1}, {"parent": None}, {"runtime_id": [1]}, {"runtime_id": [3]},
    {"name": "private text"}, {"enabled": 1}, {"bounds_physical": [0, 0, 0, 10]},
    {"value": "password"},
])
def test_unverified_tree_is_rejected(change: dict) -> None:
    value = tree()
    value["nodes"][1].update(change)
    with pytest.raises(OSError):
        parse_tree(value)


def test_unsafe_or_excessive_tree_never_becomes_partial_success() -> None:
    value = tree()
    value["redacted_subtrees"] = 2048
    with pytest.raises(OSError):
        parse_tree(value)
