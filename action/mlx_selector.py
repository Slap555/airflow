from __future__ import annotations

import gc
import math
import os
import threading
import time
from typing import TYPE_CHECKING, Callable, Iterator

from runtime import environment
from runtime.actions import Action
from runtime.axtree import ROOT, Snapshot
from runtime.measurement import Measurement
from runtime.planner import Call

from . import prompt as P
from .prefilter import Prefilter
from .selector_policy import MAX_ACTIONS as MAX_ACTIONS, validate as validate, checked_plan

if TYPE_CHECKING:
    import mlx.core as mx
    import mlx.nn as nn

DEFAULT_MODEL = "mlx-community/Qwen3-1.7B-4bit"


class MLXSelector:
    cloud = False
    primes_in_background = True
    provider = "mlx"
    measurement: Measurement | None = None
    has_planner = False         # whether a planner that sees the window takes what is left undone

    def __init__(self, model: str | None = None, adapter: str | None = None, max_tokens: int = 48,
                 prefilter: Prefilter | None = None):
        from runtime import mem
        mem.tune_mlx()
        import mlx.core as mx
        from mlx_lm import load
        from mlx_lm.models.cache import make_prompt_cache
        self.mx = mx
        self._load_network = load
        self._make_cache = make_prompt_cache
        from runtime import models
        trained = models.path("selector")          # training/remote/to_mlx.py writes it; a light build fetched it
        self.model_id = model or environment.variable("SELECTOR_MODEL") or trained or DEFAULT_MODEL
        adapter = adapter or environment.variable("SELECTOR_ADAPTER")
        if adapter and not os.path.isabs(adapter):
            adapter = os.path.join(ROOT, adapter)
        self.adapter = adapter if adapter and os.path.isdir(adapter) else None
        name = os.path.relpath(self.model_id, ROOT) if os.path.isabs(self.model_id) else self.model_id
        self.model = name + (" + " + os.path.basename(self.adapter) if self.adapter else "")
        self.max_tokens = max_tokens
        self._lock = threading.RLock()
        self.net = None
        self._static_state = None
        self.ensure()
        self.pre = prefilter or Prefilter()
        self.last = Call(provider=self.provider, model=self.model)
        self.min_confidence = 0.0          # a caller may raise it for requests it trusts less

    def _build(self) -> nn.Module:
        """Load the network and the state derived from it (the static prompt cache)."""
        net, self.tok = self._load_network(self.model_id, adapter_path=self.adapter)
        self.eos = {self.tok.eos_token_id}
        end = self.tok.convert_tokens_to_ids("<|im_end|>")
        if isinstance(end, int) and end >= 0:
            self.eos.add(end)
        # The system prompt is the same for every decision: read it once.
        text = P.render(self.tok, None, [], "", "", [])
        self._static_text = text[: text.index("Elements:")]
        self._static_ids = self._encode(self._static_text)
        cache = self._make_cache(net)
        net(self.mx.array(self._static_ids)[None], cache=cache)
        self._static_state = [c.state for c in cache]
        self.mx.eval(self._static_state)
        return net

    def ensure(self) -> nn.Module:
        """Load the network if it was let go, and return it."""
        with self._lock:
            if self.net is None:
                self.net = self._build()
            return self.net

    def _clear_transient_state(self) -> None:
        previous = getattr(self, "last", None)
        model = getattr(self, "model", getattr(previous, "model", ""))
        self.last = Call(provider=self.provider, model=model)
        prefilter = getattr(self, "pre", None)
        cache = getattr(prefilter, "cache", None)
        if cache is not None:
            cache.clear()

    def release(self) -> bool:
        """Drop the network and its static prompt cache. False when there was nothing to let go."""
        with self._lock:
            self._clear_transient_state()
            if self.net is None:
                return False
            self.net = None
            self._static_state = None
            gc.collect()
            self.mx.clear_cache()
            return True

    def clear_history(self) -> None:
        """Forget the last call and the prefilter's label cache without unloading the model."""
        with self._lock:
            self._clear_transient_state()

    def _encode(self, text: str) -> list[int]:
        return self.tok.encode(text, add_special_tokens=False)

    def resolve_reference(self, text: str) -> str:
        """Propose a subject in isolation from the action cache."""
        from .reference import extract

        with self._lock:
            return extract(self.ensure(), self.tok, text)

    def introduce_topic(self, text: str) -> str:
        """Extract a conversational topic independently of command selection."""
        from .reference import extract

        with self._lock:
            return extract(self.ensure(), self.tok, text, introduction=True)

    def similarities(self, command: str, labels: list[str]) -> list[float]:
        """Compare screen labels locally under the selector lifecycle lock."""
        with self._lock:
            return self.pre.similarities(command, labels)

    def prime(self, snap: Snapshot | None) -> float:
        """Embed the screen's labels ahead of time (called when speech starts). Milliseconds."""
        with self._lock:
            self.ensure()
            if snap is None:
                return 0.0
            t0 = time.perf_counter()
            self.pre.labels([f"{e.kind} {e.label}" for e in snap.elements if e.label])
            return round((time.perf_counter() - t0) * 1e3, 1)

    def _decode_tokens(self, step: Callable[[mx.array], mx.array], first_input: mx.array
                       ) -> Iterator[tuple[int, float]]:
        """Greedy-decode the reply from a step function, one device sync per token.

        Args:
            step: Given the previous token ids, returns the next token's logits.
            first_input: Token ids that start the reply.

        Yields:
            Each chosen token id and its probability, until an end token or `max_tokens`.
        """
        logits = step(first_input)
        for _ in range(self.max_tokens):
            next_token = self.mx.argmax(logits, axis=-1)
            log_prob = (self.mx.take_along_axis(logits, next_token[:, None], axis=-1)[:, 0]
                        - self.mx.logsumexp(logits, axis=-1))
            self.mx.async_eval(next_token, log_prob)
            token = int(next_token.item())
            if token in self.eos:
                return
            yield token, math.exp(float(log_prob.item()))
            logits = step(next_token[:, None])

    def decide(self, lang: str, transcript: str, snap: Snapshot | None, history: list[str]) -> tuple[str, Call]:
        """The model's reply as text, and what it cost. Holds the model for the whole decision."""
        with self._lock:
            self.ensure()
            return self._decide(lang, transcript, snap, history)

    def _decide(self, lang: str, transcript: str, snap: Snapshot | None, history: list[str]) -> tuple[str, Call]:
        mx = self.mx
        call = Call(provider=self.provider, model=self.model)
        t0 = time.perf_counter()
        ids = self.pre.top(snap, transcript, P.K) if snap is not None else []
        call.ms_prefilter = round((time.perf_counter() - t0) * 1e3, 1)
        text = P.render(self.tok, snap, ids, lang, transcript, history)
        assert text.startswith(self._static_text)
        new = self._encode(text[len(self._static_text):])
        cache = self._make_cache(self.net)
        for c, s in zip(cache, self._static_state):
            c.state = s

        def next_logits(token_ids: mx.array) -> mx.array:
            # Only the last prompt position becomes a token, so the output head stays on it.
            hidden = self.net.model(token_ids, cache=cache)[:, -1, :]
            if self.net.args.tie_word_embeddings:
                logits = self.net.model.embed_tokens.as_linear(hidden)
            else:
                logits = self.net.lm_head(hidden)
            return logits.astype(mx.float32)

        out: list[int] = []
        probs: list[float] = []
        for token, probability in self._decode_tokens(next_logits, mx.array(new)[None]):
            if call.ms_first_token is None:
                call.ms_first_token = round((time.perf_counter() - t0) * 1e3, 1)
            out.append(token)
            probs.append(probability)
        call.text = self.tok.decode(out).strip()
        call.confidence = round(min(probs), 3) if probs else 0.0        # the least certain token of the reply
        call.prompt_tokens, call.completion_tokens = len(new), len(out)       # tokens actually processed
        call.tokens_without_cache = len(self._static_ids) + len(new)
        call.candidates = ids
        call.ms_total = round((time.perf_counter() - t0) * 1e3, 1)
        call.ms_first_line = call.ms_total
        call.cost_usd = 0.0
        return call.text, call

    def plan(self, lang: str, transcript: str, snap: Snapshot | None, history: list[str]) -> Iterator[Action]:
        """Apply the shared local selector policy to the model reply."""
        yield from checked_plan(self, lang, transcript, snap, history)
