from __future__ import annotations

from collections.abc import Sequence

from runtime.actions import Action


def select_target(actions: Sequence[Action]) -> int | None:
    """Only a single checked press with optional done is a supported preview."""
    if not actions or len(actions) > 2:
        return None
    if actions[0].line() != f"press #{actions[0].target}" or actions[0].target is None:
        return None
    if len(actions) == 2 and actions[1].line() != "done":
        return None

    return actions[0].target


def select_open(actions: Sequence[Action]) -> str | None:
    """Allow one explicit application opening with an optional terminal done."""
    if not actions or len(actions) > 2 or actions[0].verb != "open_app" or not actions[0].text:
        return None
    if len(actions) == 2 and actions[1].line() != "done":
        return None
    return actions[0].text
