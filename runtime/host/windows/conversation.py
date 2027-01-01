from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from enum import StrEnum
import re

import httpx

from runtime import cloud, lang

from . import tars

MAX_ANSWER = 180


class Intent(StrEnum):
    ACTION = "action"
    SCREEN = "screen"
    QUESTION = "question"
    UNDECIDED = "undecided"


def _has_phrase(words: str, phrases: list[str]) -> bool:
    return any(f" {lang.fold(phrase)} " in words for phrase in phrases)


def classify(text: str, wording: dict) -> Intent:
    """Route explicit questions before consulting the action-only selector."""
    words = " " + " ".join(re.findall(r"\w+", lang.fold(text))) + " "
    intent = wording["intent"]
    if (_has_phrase(words, intent["polite_actions"] + intent["mixed_actions"])
            or any(words.lstrip().startswith(lang.fold(phrase) + " ") for phrase in intent["actions"])):
        return Intent.ACTION
    if _has_phrase(words, intent["clock"]) or _has_phrase(words, intent["greetings"]):
        return Intent.QUESTION
    if "?" in text or _has_phrase(words, intent["questions"]):
        return Intent.SCREEN if _has_phrase(words, intent["screen"]) else Intent.QUESTION
    return Intent.UNDECIDED


def local_answer(text: str, wording: dict) -> str | None:
    """Answer simple greetings and local time without sending an utterance to a provider."""
    words = " " + " ".join(re.findall(r"\w+", lang.fold(text))) + " "
    intent = wording["intent"]
    if _has_phrase(words, intent["clock"]):
        return wording["clock_answer"].format(time=datetime.now().astimezone().strftime("%H:%M"))
    if _has_phrase(words, intent["greetings"]):
        return wording["greeting_answer"]
    return None


def answer_general(text: str, code: str, wording: dict, check: Callable[[], None]) -> str:
    """Ask only a consented conversation provider; never execute its action lines."""
    check()
    if (answer := local_answer(text, wording)) is not None:
        return answer
    if not cloud.allowed():
        return wording["unavailable_answer"]
    if tars.enabled():
        try:
            answer = tars.answer_text(text, check)
            check()
            if answer:
                return answer[:MAX_ANSWER]
        except (httpx.HTTPError, KeyError, OSError, ValueError, PermissionError):
            pass
    try:
        brain = cloud.planner()
        actions = list(brain.plan(code, text, None, []))
        check()
        answers = [action.text for action in actions if action.verb == "answer" and action.text]
        if len(answers) == 1:
            return answers[0][:MAX_ANSWER]
    except (OSError, ValueError, RuntimeError):
        pass
    check()
    return wording["unavailable_answer"]
