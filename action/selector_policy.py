from __future__ import annotations

from typing import Iterator, Protocol

from runtime import routing
from runtime.actions import VERBS, Action, LineStream
from runtime.lang import fold
from runtime.measurement import Measurement
from runtime.measurement.local import selector
from runtime.planner import Call
from runtime.playback import TOKEN
from runtime.snapshot import Snapshot

from . import naming
from .prefilter import selector_identity


class LocalDecision(Protocol):
    measurement: Measurement | None
    min_confidence: float
    has_planner: bool
    last: Call

    def decide(self, lang: str, transcript: str, snap: Snapshot | None, history: list[str]) -> tuple[str, Call]: ...

MAX_ACTIONS = 3             # more lines than this is not an answer to the command we were given


_TARGET_VERBS = frozenset({"press", "type", "paste", "copy", "scroll", "focus", "drag", "draw"})
_NEEDS_TARGET = frozenset({"press", "focus", "drag"})


def validate(actions: list[Action], shortlist_ids: list[int], allowed_verbs: list[str] | tuple[str, ...],
             screen_ids: set[int] | None = None) -> list[Action]:
    """Keep only what the model was shown; anything else turns the whole reply into one `wait`.

    The model reads a shortlist of element ids and, on a web page, untrusted page text in the
    same prompt. A reply that names an id outside that shortlist (or outside the current
    screen), a verb that is not ours or does not belong to the action's shape, or a wait mixed
    with effects may be the page talking rather than the command; so the whole reply becomes a
    single `wait` (do nothing). Valid replies are capped at MAX_ACTIONS lines.
    """
    allowed, shown = set(allowed_verbs), set(shortlist_ids)
    if screen_ids is not None:
        shown &= set(screen_ids)
    for a in actions:
        if a.verb not in allowed:
            return [Action("wait")]
        if a.verb in _NEEDS_TARGET and a.target is None:
            return [Action("wait")]
        if a.target is not None and (a.verb not in _TARGET_VERBS or a.target not in shown):
            return [Action("wait")]
        if a.verb == "drag" and (a.target2 is None and (a.dx is None or a.dy is None)):
            return [Action("wait")]
        if a.verb == "drag" and a.target2 is not None and a.target2 not in shown:
            return [Action("wait")]
    if any(a.verb == "wait" for a in actions) and any(a.verb != "wait" for a in actions):
        return [Action("wait")]
    return actions[:MAX_ACTIONS]


def _unexpected_open(language: str, command: str, actions: list[Action]) -> bool:
    if not any(action.verb in {"open_app", "open_url", "open_path"} for action in actions):
        return False

    words = tuple(TOKEN.findall(fold(command)))
    return routing.phrases(language).request(words) is not None


def _missing_match(snapshot: Snapshot, candidates: list[int], actions: list[Action]) -> bool:
    shown = set(candidates)
    targets = {target for action in actions for target in (action.target, action.target2) if target is not None}
    descriptions = {selector_identity(element) for target in targets if (element := snapshot.get(target)) is not None}
    if not descriptions:
        return False

    return any(element.id not in shown and element.enabled and not element.offscreen
               and selector_identity(element) in descriptions for element in snapshot.elements)


def checked_plan(self: LocalDecision, lang: str, transcript: str, snap: Snapshot | None,
                 history: list[str]) -> Iterator[Action]:
    """Measure every decision, including drafts and abstentions."""
    call = None
    try:
        text, call = self.decide(lang, transcript, snap, history)
    finally:
        if self.measurement is not None:
            self.measurement.model(selector(call))

    self.last = call
    if call.confidence < self.min_confidence:
        call.skipped = True                    # not sure enough for what was asked: do nothing
        return
    lines = LineStream()
    acts = lines.feed(text + "\n")
    call.errors = lines.errors
    if call.errors:
        yield Action("wait")
        return

    screen_ids = {e.id for e in snap.elements} if snap is not None else None
    checked = validate(acts, call.candidates, VERBS, screen_ids=screen_ids)
    if _unexpected_open(lang, transcript, checked) or (
        snap is not None and _missing_match(snap, call.candidates, checked)
    ) or self.has_planner and naming.leaves_out_words(naming.Command(transcript, lang), snap, checked):
        yield Action("wait")
        return

    yield from checked
