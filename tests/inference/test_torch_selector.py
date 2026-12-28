from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

import action
from action.ruled import RulesOnly
from action.torch_decode import TokenStep, decode
from action.torch_selector import TorchSelector
from action.torchmodels import load_selector
from runtime.planner import BrainError
from runtime.snapshot import Element, Snapshot


class Model:
    def __init__(self) -> None:
        self.loaded = None

    def load_state_dict(self, tensors: dict, *, strict: bool) -> None:
        self.loaded = (tensors, strict)


@pytest.mark.parametrize("tied", [True, False])
def test_qwen_uses_shared_affine_reader_and_restores_only_tied_head(tmp_path: Path, tied: bool) -> None:
    config = {"model_type": "qwen3", "tie_word_embeddings": tied}
    quantization = {"bits": 4, "group_size": 64, "mode": "affine"}
    (tmp_path / "config.json").write_text(json.dumps({**config, "quantization": quantization}), encoding="utf-8")
    embedding = object()
    tensors = {"model.embed_tokens.weight": embedding}
    if not tied:
        tensors["lm_head.weight"] = object()
    restored = []
    model = Model()

    def restore(folder: str, bits: int, group_size: int) -> dict:
        restored.append((folder, bits, group_size))
        return tensors

    def build(configuration: dict) -> Model:
        assert configuration == config
        return model

    assert load_selector(tmp_path, restore=restore, build=build) is model
    assert restored == [(str(tmp_path), 4, 64)]
    assert model.loaded[1] is True
    assert (model.loaded[0]["lm_head.weight"] is embedding) is tied


def test_non_affine_qwen_pack_is_rejected_before_importing_torch(tmp_path: Path) -> None:
    (tmp_path / "config.json").write_text(
        '{"model_type":"qwen3","quantization":{"mode":"mxfp4","bits":4,"group_size":64}}', encoding="utf-8")
    with pytest.raises(ValueError, match="affine qwen3"):
        load_selector(tmp_path)


class RecordingDecoder:
    eos = {99}

    def __init__(self, steps: list[tuple[int, float]], reply: str) -> None:
        self.steps = steps
        self.reply = reply
        self.calls = []
        self.tokenizer = self

    def apply_chat_template(self, messages: list[dict], **options: object) -> str:
        assert options["enable_thinking"] is False
        return "\n".join(message["content"] for message in messages)

    def encode(self, text: str, *, add_special_tokens: bool) -> list[int]:
        assert "Command:" in text
        assert not add_special_tokens
        return [2, 3, 4]

    def decode(self, tokens: list[int]) -> str:
        return self.reply

    def step(self, previous: list[int], cache: Any) -> TokenStep:
        if cache is None:
            self.current = iter(self.steps)
        self.calls.append((previous, cache))
        token, probability = next(self.current)
        return TokenStep(token, probability, len(self.calls))


class FakePrefilter:
    def __init__(self) -> None:
        self.cache = {"old": object()}

    def top(self, snap: Snapshot, transcript: str, count: int) -> list[int]:
        return [1]


def screen() -> Snapshot:
    return Snapshot({"name": "Test"}, elements=[Element(1, "AXButton", "button", "Save"),
                                                Element(2, "AXButton", "button", "Cancel")])


def test_greedy_decode_uses_fresh_cache_and_one_token_steps() -> None:
    backend = RecordingDecoder([(7, .8), (8, .6), (99, .9)], "press #1")
    first = []
    reply = decode(backend.step, [2, 3, 4], backend.eos, 5, lambda: first.append(True))
    assert reply.complete
    assert reply.tokens == [7, 8]
    assert reply.probabilities == [.8, .6]
    assert backend.calls == [([2, 3, 4], None), ([7], 1), ([8], 2)]
    assert first == [True]


@pytest.mark.parametrize("reply,target", [("press #1", 1), ("press #2", None), ("press #1\npress #", None)])
def test_cpu_selector_uses_the_same_action_validation(tmp_path: Path, reply: str, target: int | None) -> None:
    backend = RecordingDecoder([(7, .8), (8, .6), (99, .9)], reply)
    selector = TorchSelector(str(tmp_path), prefilter=FakePrefilter(), loader=lambda _: backend)
    actions = list(selector.plan("en", "press Save", screen(), []))
    assert [(item.verb, item.target) for item in actions] == ([("press", target)] if target is not None else [("wait", None)])
    assert selector.last.confidence == .6
    assert selector.last.candidates == [1]
    assert selector.last.cost_usd == 0


def test_token_limit_fails_closed_and_release_clears_cache(tmp_path: Path) -> None:
    backend = RecordingDecoder([(7, .8)], "press #1")
    prefilter = FakePrefilter()
    selector = TorchSelector(str(tmp_path), max_tokens=1, prefilter=prefilter, loader=lambda _: backend)
    assert [item.verb for item in selector.plan("en", "press Save", screen(), [])] == ["wait"]
    assert selector.release() is True
    assert not prefilter.cache
    assert selector.release() is False
    assert selector.ensure() is backend


def test_bad_token_probability_is_not_accepted() -> None:
    backend = RecordingDecoder([(7, float("nan"))], "press #1")
    with pytest.raises(ValueError, match="invalid token probability"):
        decode(backend.step, [2], backend.eos, 1, lambda: None)


def test_windows_automatic_without_weights_stays_rules_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    assert isinstance(action.make("auto", is_trained=lambda: False), RulesOnly)
    with pytest.raises(BrainError, match="MLX is unavailable"):
        action.make("mlx", is_trained=lambda: True)
    with pytest.raises(BrainError, match="the local selector is missing"):
        action.require_selector("torch", is_trained=lambda: False)


def test_cpu_selector_rejects_a_missing_folder_without_loading_any_model(tmp_path: Path) -> None:
    with pytest.raises(BrainError, match="local Qwen selector is missing"):
        TorchSelector(str(tmp_path / "missing"))


def test_missing_kv_cache_is_not_silently_used_to_decode(tmp_path: Path) -> None:
    def step(previous: list[int], cache: Any) -> TokenStep:
        return TokenStep(7, .8, None)

    with pytest.raises(ValueError, match="no KV cache"):
        decode(step, [2], {99}, 2, lambda: None)
