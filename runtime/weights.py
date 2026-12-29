from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from .tensorpack.limits import DEFAULT_GROUP_SIZE

if TYPE_CHECKING:
    import torch


def load(folder: str, bits: int, group_size: int = DEFAULT_GROUP_SIZE) -> dict[str, torch.Tensor]:
    """Load the model in `folder` as float32 CPU tensors.

    A packed uint32 weight is dequantized using its affine scales and biases. Both the MLX
    sibling keys (`layer.scales`, `layer.biases`) and the prefilter's weight-suffixed keys
    (`layer.weight.scales`, `layer.weight.biases`) are supported. Other parameters are kept,
    floating ones in float32. torch and safetensors are imported on the first call.

    Args:
        folder: Folder holding `model.safetensors`.
        bits: Bit width the weights were packed with, one of 4, 6 or 8.
        group_size: Number of values each scale and bias covers.

    Returns:
        Each parameter by name, on the CPU.

    Raises:
        FileNotFoundError: The folder holds no `model.safetensors`.
        ValueError: The bit width, a shape or a packed weight is not one this format defines.
    """
    from .tensorpack import read

    return read.load_folder(folder, bits, group_size)


def load_configured(folder: Path, model_type: str, *,
                    restore: Callable[[str, int, int], dict[str, torch.Tensor]] = load
                    ) -> tuple[dict, dict[str, torch.Tensor]]:
    """Read a local affine pack, using the shared tensor restoration implementation."""
    configuration = json.loads((folder / "config.json").read_text(encoding="utf-8"))
    if not isinstance(configuration, dict) or configuration.get("model_type") != model_type:
        raise ValueError(f"the local pack must be an affine {model_type} model")
    packing = configuration.pop("quantization", None)
    if not isinstance(packing, dict) or packing.get("mode", "affine") != "affine":
        raise ValueError(f"the local pack must be an affine {model_type} model")
    bits, group_size = packing.get("bits"), packing.get("group_size")
    if type(bits) is not int or type(group_size) is not int:
        raise ValueError("the local pack must declare integer bits and group_size")

    return configuration, restore(str(folder), bits, group_size)
