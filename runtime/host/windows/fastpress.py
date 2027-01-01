from __future__ import annotations

import re

from runtime import lang
from runtime.snapshot import Snapshot


def _words(text: str) -> str:
    return " ".join(re.findall(r"\w+|[+=-]", lang.fold(text)))


def _remove_prefix(text: str, phrases: list[str]) -> str | None:
    for phrase in sorted(phrases, key=len, reverse=True):
        prefix = _words(phrase) + " "
        if text.startswith(prefix):
            return text[len(prefix):]
    return None


def quick_target(text: str, snapshot: Snapshot, wording: dict) -> int | None:
    """Resolve one unambiguous spoken button name without running a model."""
    choices = wording["quick_press"]
    spoken = _words(text)
    polite = _words(choices["polite"])
    if spoken.startswith(polite + " "):
        spoken = spoken[len(polite) + 1:]
    if spoken.endswith(" " + polite):
        spoken = spoken[:-(len(polite) + 1)]

    subject = _remove_prefix(spoken, choices["verbs"])
    if subject is None:
        return None
    subject = _remove_prefix(subject, choices["articles"]) or subject
    if not subject:
        return None

    names = next((names for alias, names in choices["aliases"].items()
                  if subject in {_words(alias), *(_words(name) for name in names)}), None)
    if names is None:
        return None

    accepted = {_words(name) for name in names}
    matches = [element.id for element in snapshot.elements
               if element.kind == "button" and element.enabled and not element.secure and
               not element.offscreen and element.frame and _words(element.label) in accepted]
    return matches[0] if len(matches) == 1 else None
