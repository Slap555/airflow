from __future__ import annotations

from dataclasses import dataclass

from runtime import lang

from .preview_screen import PreviewScreen

WHEEL_STEP = 120


@dataclass(frozen=True)
class ScrollDecision:
    point: tuple[int, int]
    delta: int


def quick_scroll(text: str, screen: PreviewScreen, wording: dict) -> ScrollDecision | None:
    """Route one exact spoken scroll locally within the observed window."""
    spoken = " ".join(lang.fold(text).split())
    phrases = wording["quick_scroll"]
    direction = next((delta for name, delta in (("up", WHEEL_STEP), ("down", -WHEEL_STEP))
                      if spoken in {" ".join(lang.fold(phrase).split()) for phrase in phrases[name]}), None)
    if direction is None or screen.tree.redacted_subtrees:
        return None

    bounds = screen.tree.nodes[0].bounds_physical
    if bounds is None:
        return None

    left, top, right, bottom = bounds
    if left >= right or top >= bottom:
        return None

    return ScrollDecision((left + (right - left) // 2, top + (bottom - top) // 2), direction)
