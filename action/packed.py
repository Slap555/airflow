from __future__ import annotations

import json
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
    config = json.loads((folder / "config.json").read_text(encoding="utf-8"))
    quantization = config.pop("quantization")
    if config.get("model_type") != "bert" or quantization.get("mode", "affine") != "affine":
        raise ValueError("the packed prefilter must be an affine BERT model")

    tensors = restore(str(folder), int(quantization["bits"]), int(quantization["group_size"]))
    pooling = any(name.startswith("pooler.") for name in tensors)
    model = build(config, pooling)
    model.load_state_dict(tensors, strict=True)
    return model
