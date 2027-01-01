from __future__ import annotations

from .feedback import Reason

MAX_CONSECUTIVE_FAILURES = 3
TECHNICAL = frozenset({Reason.TRANSCRIPTION, Reason.SELECTOR, Reason.UIA_FAILED})
EXPECTED = frozenset({Reason.NO_SPEECH, Reason.NO_TARGET, Reason.FOCUS_CHANGED, Reason.UIA_REJECTED})


class FailureStreak:
    def __init__(self) -> None:
        self._failures = 0

    def reset(self) -> None:
        """Forget earlier failures after a turn that worked."""
        self._failures = 0

    def can_retry(self, reason: Reason) -> bool:
        """Keep listening after an expected refusal or a still isolated technical failure."""
        if reason in EXPECTED:
            return True
        if reason not in TECHNICAL:
            return False

        self._failures += 1

        return self._failures < MAX_CONSECUTIVE_FAILURES
