from __future__ import annotations

import json
from pathlib import Path

from runtime import models

MAX_TERMS = 40
MAX_TERM_LENGTH = 48
MAX_PROMPT_LENGTH = 512


def vocabulary_path() -> Path:
    """Locate the editable Windows vocabulary outside the model packs."""
    return Path(models.home()).parent / "vocabulary.json"


def read_vocabulary(path: Path) -> tuple[str, ...]:
    """Load bounded personal terms without accepting instructions as a prompt."""
    if not path.exists():
        return ()

    terms = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(terms, list) or len(terms) > MAX_TERMS:
        raise ValueError("invalid personal vocabulary")
    if any(not isinstance(term, str) or not term.strip() or len(term) > MAX_TERM_LENGTH
           or any(character in term for character in "\r\n.,:;!?<>[]{}") for term in terms):
        raise ValueError("invalid personal vocabulary")

    return tuple(dict.fromkeys(term.strip() for term in terms))


def prompt_for(terms: tuple[str, ...]) -> str:
    """Bound the Whisper initial text to short names and words."""
    prompt = ", ".join(terms)
    if len(prompt) > MAX_PROMPT_LENGTH:
        raise ValueError("personal vocabulary is too long")

    return prompt
