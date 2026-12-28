from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from runtime import weights

if TYPE_CHECKING:
    import torch
    from transformers import PreTrainedModel


def _bert(config: dict, pooling: bool) -> PreTrainedModel:
    from transformers import BertConfig, BertModel

    configuration = BertConfig.from_dict(config)
    configuration._attn_implementation = "eager"
    return BertModel(configuration, add_pooling_layer=pooling)


def load_encoder(folder: Path, *, restore: Callable[[str, int, int], dict[str, torch.Tensor]] = weights.load,
                 build: Callable[[dict, bool], PreTrainedModel] = _bert) -> PreTrainedModel:
    """Restore the project's affine-packed BERT encoder without downloading a model."""
    config, tensors = weights.load_configured(folder, "bert", restore=restore)
    pooling = any(name.startswith("pooler.") for name in tensors)
    model = build(config, pooling)
    model.load_state_dict(tensors, strict=True)
    return model


def _qwen(config: dict) -> PreTrainedModel:
    from transformers import Qwen3Config, Qwen3ForCausalLM

    configuration = Qwen3Config.from_dict(config)
    return Qwen3ForCausalLM(configuration)


def load_selector(folder: Path, *, restore: Callable[[str, int, int], dict[str, torch.Tensor]] = weights.load,
                  build: Callable[[dict], PreTrainedModel] = _qwen) -> PreTrainedModel:
    """Load the project's merged Qwen3 pack strictly; restore only a documented tied head."""
    config, tensors = weights.load_configured(folder, "qwen3", restore=restore)
    if config.get("tie_word_embeddings") is True:
        embedding = tensors["model.embed_tokens.weight"]
        head = tensors.get("lm_head.weight")
        if head is not None and not head.equal(embedding):
            raise ValueError("the tied Qwen output head disagrees with the embedding weights")
        tensors["lm_head.weight"] = embedding
    model = build(config)
    model.load_state_dict(tensors, strict=True)
    return model
