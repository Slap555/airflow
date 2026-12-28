from __future__ import annotations

import gc
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING

from runtime import environment, models
from runtime.actions import Action
from runtime.planner import BrainError, Call
from runtime.snapshot import Snapshot

from . import prompt, reference
from .prefilter import Prefilter
from .selector_policy import checked_plan
from .torch_decode import TorchDecoder, decode

if TYPE_CHECKING:
    from runtime.measurement import Measurement


class TorchSelector:
    cloud = False
    primes_in_background = True
    provider = "torch"
    measurement: Measurement | None = None
    has_planner = False

    def __init__(self, model: str | None = None, max_tokens: int = 48, prefilter: Prefilter | None = None,
                 loader: Callable[[Path], TorchDecoder] = TorchDecoder) -> None:
        folder = model or environment.variable("SELECTOR_MODEL") or models.path("selector")
        if not folder or not Path(folder).is_dir():
            raise BrainError("the local Qwen selector is missing (models/selector)")
        if environment.variable("SELECTOR_ADAPTER"):
            raise BrainError("the torch selector requires the merged local Qwen pack, not a separate adapter")
        if max_tokens < 1:
            raise ValueError("the selector needs at least one output token")

        self.model_id = Path(folder)
        self.model = "models/selector"
        self.max_tokens = max_tokens
        self._loader = loader
        self._lock = threading.RLock()
        self.net: TorchDecoder | None = None
        self.min_confidence = 0.0
        self.last = Call(provider=self.provider, model=self.model)
        self.pre = prefilter if prefilter is not None else Prefilter(local_only=True)
        self.ensure()

    def ensure(self) -> TorchDecoder:
        """Load the local network under the same lifecycle lock as decoding."""
        with self._lock:
            if self.net is None:
                self.net = self._loader(self.model_id)
            return self.net

    def clear_history(self) -> None:
        with self._lock:
            self.last = Call(provider=self.provider, model=self.model)
            self.pre.cache.clear()

    def release(self) -> bool:
        with self._lock:
            self.clear_history()
            if self.net is None:
                return False
            self.net = None
            gc.collect()
            return True

    def similarities(self, command: str, labels: list[str]) -> list[float]:
        with self._lock:
            return self.pre.similarities(command, labels)

    def prime(self, snap: Snapshot | None) -> float:
        with self._lock:
            self.ensure()
            if snap is None:
                return 0.0
            started = time.perf_counter()
            self.pre.labels([f"{element.kind} {element.label}" for element in snap.elements if element.label])
            return round((time.perf_counter() - started) * 1000, 1)

    def decide(self, lang: str, transcript: str, snap: Snapshot | None, history: list[str]) -> tuple[str, Call]:
        with self._lock:
            decoder = self.ensure()
            call = Call(provider=self.provider, model=self.model)
            started = time.perf_counter()
            call.candidates = self.pre.top(snap, transcript, prompt.K) if snap is not None else []
            call.ms_prefilter = round((time.perf_counter() - started) * 1000, 1)
            text = prompt.render(decoder.tokenizer, snap, call.candidates, lang, transcript, history)
            tokens = decoder.tokenizer.encode(text, add_special_tokens=False)

            def first_token() -> None:
                call.ms_first_token = round((time.perf_counter() - started) * 1000, 1)

            reply = decode(decoder.step, tokens, decoder.eos, self.max_tokens, first_token)
            call.text = decoder.tokenizer.decode(reply.tokens).strip() if reply.complete else "wait"
            call.confidence = round(min(reply.probabilities), 3) if reply.probabilities and reply.complete else 0.0
            call.prompt_tokens = call.tokens_without_cache = len(tokens)
            call.completion_tokens = len(reply.tokens)
            call.ms_total = call.ms_first_line = round((time.perf_counter() - started) * 1000, 1)
            call.cost_usd = 0.0
            return call.text, call

    def plan(self, lang: str, transcript: str, snap: Snapshot | None, history: list[str]) -> Iterator[Action]:
        yield from checked_plan(self, lang, transcript, snap, history)

    def _subject(self, text: str, introduction: bool) -> str:
        with self._lock:
            decoder = self.ensure()
            rendered = reference.render(decoder.tokenizer, text, introduction)
            tokens = decoder.tokenizer.encode(rendered, add_special_tokens=False)
            reply = decode(decoder.step, tokens, decoder.eos, reference.MAX_SUBJECT_TOKENS, lambda: None)
            return decoder.tokenizer.decode(reply.tokens).strip() if reply.complete else ""

    def resolve_reference(self, text: str) -> str:
        return self._subject(text, False)

    def introduce_topic(self, text: str) -> str:
        return self._subject(text, True)
