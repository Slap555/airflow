from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .torchmodels import load_selector


@dataclass(frozen=True)
class TokenStep:
    token: int
    probability: float
    cache: Any


@dataclass(frozen=True)
class Reply:
    tokens: list[int]
    probabilities: list[float]
    complete: bool


def decode(step: Callable[[list[int], Any], TokenStep], prompt: list[int], eos: set[int],
           max_tokens: int, on_first_token: Callable[[], None]) -> Reply:
    """Decode greedily with a fresh cache for every prompt."""
    if not prompt:
        raise ValueError("the selector prompt is empty")
    tokens: list[int] = []
    probabilities: list[float] = []
    previous, cache = prompt, None
    for _ in range(max_tokens):
        result = step(previous, cache)
        if not math.isfinite(result.probability) or not 0 <= result.probability <= 1:
            raise ValueError("the selector returned an invalid token probability")
        if result.token in eos:
            return Reply(tokens, probabilities, True)
        if result.token < 0 or result.cache is None:
            raise ValueError("the selector returned an invalid token or no KV cache")
        if not tokens:
            on_first_token()
        tokens.append(result.token)
        probabilities.append(result.probability)
        previous, cache = [result.token], result.cache
    return Reply(tokens, probabilities, False)


class TorchDecoder:
    def __init__(self, folder: Path) -> None:
        import torch
        from transformers import AutoTokenizer

        self.torch = torch
        self.tokenizer = AutoTokenizer.from_pretrained(str(folder), local_files_only=True, trust_remote_code=False)
        self.net = load_selector(folder).eval().to(device="cpu", dtype=torch.float32)
        self.eos = {token for token in (self.tokenizer.eos_token_id, self.tokenizer.convert_tokens_to_ids("<|im_end|>"))
                    if isinstance(token, int) and token >= 0}

    def step(self, previous: list[int], cache: Any) -> TokenStep:
        """Compute one next-token distribution on CPU using the local Qwen3 cache."""
        torch = self.torch
        with torch.inference_mode():
            inputs = torch.tensor([previous], device="cpu", dtype=torch.long)
            output = self.net(input_ids=inputs, past_key_values=cache, use_cache=True, logits_to_keep=1)
            logits = output.logits[0, -1].float()
            probability, token = torch.softmax(logits, dim=-1).max(dim=-1)
            return TokenStep(int(token.item()), float(probability.item()), output.past_key_values)
