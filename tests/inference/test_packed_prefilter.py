from __future__ import annotations

import json
from pathlib import Path

import pytest

from action.torchmodels import load_encoder


class FakeModel:
    def __init__(self) -> None:
        self.loaded = []

    def load_state_dict(self, tensors: dict, *, strict: bool) -> None:
        self.loaded.append((tensors, strict))


@pytest.mark.parametrize("pooling", [True, False])
def test_packed_encoder_restores_affine_weights_and_loads_strictly(tmp_path: Path, pooling: bool) -> None:
    config = {"model_type": "bert", "hidden_size": 384}
    quantization = {"bits": 8, "group_size": 64, "mode": "affine"}
    (tmp_path / "config.json").write_text(json.dumps({**config, "quantization": quantization}), encoding="utf-8")
    tensors = {"embeddings.word_embeddings.weight": object()}
    if pooling:
        tensors["pooler.dense.weight"] = object()
    model = FakeModel()
    restored = []
    built = []

    def restore(folder: str, bits: int, group_size: int) -> dict:
        restored.append((folder, bits, group_size))
        return tensors

    def build(configuration: dict, has_pooler: bool) -> FakeModel:
        built.append((configuration, has_pooler))
        return model

    assert load_encoder(tmp_path, restore=restore, build=build) is model
    assert restored == [(str(tmp_path), 8, 64)]
    assert built == [(config, pooling)]
    assert model.loaded == [(tensors, True)]


@pytest.mark.parametrize("model_type, mode", [("qwen3", "affine"), ("bert", "other")])
def test_unsupported_packed_prefilter_fails_before_restoring_weights(tmp_path: Path, model_type: str, mode: str) -> None:
    config = {"model_type": model_type, "quantization": {"bits": 8, "group_size": 64, "mode": mode}}
    (tmp_path / "config.json").write_text(json.dumps(config), encoding="utf-8")
    with pytest.raises(ValueError, match="affine bert"):
        load_encoder(tmp_path)
