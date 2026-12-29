from __future__ import annotations

import pytest

from runtime.tensorpack.names import resolve_affine_keys


@pytest.mark.parametrize(("weight", "base"), [
    ("model.embed_tokens.weight", "model.embed_tokens"),
    ("model.layers.0.self_attn.q_proj.weight", "model.layers.0.self_attn.q_proj"),
    ("encoder.layer.0.attention.self.query.weight", "encoder.layer.0.attention.self.query.weight"),
    ("encoder.layer.0.attention.self.query.weight", "encoder.layer.0.attention.self.query"),
    ("parameter", "parameter"),
])
def test_affine_metadata_resolves_both_naming_layouts(weight: str, base: str) -> None:
    scales, biases = base + ".scales", base + ".biases"
    ordinary_bias = weight.removesuffix(".weight") + ".bias"
    names = {weight, scales, biases, ordinary_bias, "norm.weight"}

    assert resolve_affine_keys(weight, names) == (scales, biases)
    assert resolve_affine_keys(ordinary_bias, names) is None
    assert resolve_affine_keys("norm.weight", names) is None


@pytest.mark.parametrize(("metadata", "error"), [
    ({"layer.scales"}, "no biases"),
    ({"layer.biases"}, "no scales"),
    ({"layer.weight.scales"}, "no biases"),
    ({"layer.weight.biases"}, "no scales"),
    ({"layer.scales", "layer.weight.biases"}, "ambiguous"),
    ({"layer.weight.scales", "layer.biases"}, "ambiguous"),
    ({"layer.scales", "layer.biases", "layer.weight.scales", "layer.weight.biases"}, "ambiguous"),
])
def test_incomplete_or_ambiguous_metadata_is_refused(metadata: set[str], error: str) -> None:
    with pytest.raises(ValueError, match=error):
        resolve_affine_keys("layer.weight", {"layer.weight", *metadata})


@pytest.mark.parametrize("weight", ["layer", "layer.weight"])
def test_metadata_cannot_be_shared_by_two_weights(weight: str) -> None:
    with pytest.raises(ValueError, match="shares affine metadata"):
        resolve_affine_keys(weight, {"layer", "layer.weight", "layer.scales", "layer.biases"})
