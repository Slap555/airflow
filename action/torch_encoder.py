"""The prefilter's encoder on torch: a fallback and the Windows local CPU backend.

It loads multilingual-e5-small through transformers and pools its last hidden state over the
attention mask, exactly as the prefilter always did. A runtime that has MLX never reaches this
module (action/mlx_encoder.py), so the product does not need torch installed.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from runtime.host.windows.device import select_device

BATCH = 128
MAX_TOKENS = 48


def _is_packed(folder: str) -> bool:
    """Whether the weights in `folder` are packed for MLX (action/mlx_encoder.py), which this
    encoder reads only in local-only mode."""
    try:
        with (Path(folder) / "config.json").open(encoding="utf-8") as handle:
            return bool((json.load(handle) or {}).get("quantization"))
    except (OSError, ValueError):
        return False


class TorchEncoder:
    name = "torch"

    def __init__(self, folder: str, device: str = "cpu", *, local_only: bool = False) -> None:
        """Load the model in `folder` on `device` when torch can run there, else the processor."""
        packed = _is_packed(folder)
        if packed and not local_only:
            raise RuntimeError(f"{folder}: the prefilter is packed for MLX and this machine has no MLX to read it")
        if local_only and not Path(folder).is_dir():
            raise FileNotFoundError(f"local prefilter weights are missing: {folder}")
        import torch
        from transformers import AutoModel, AutoTokenizer
        self.torch = torch
        self.device = select_device(torch, device)
        options = {"local_files_only": True, "trust_remote_code": False} if local_only else {}
        self.tokenizer = AutoTokenizer.from_pretrained(folder, **options)
        if packed:
            from .torchmodels import load_encoder
            self.net = load_encoder(Path(folder))
        else:
            model_options = {"attn_implementation": "eager", **options} if local_only else options
            self.net = AutoModel.from_pretrained(folder, **model_options)
        self.net = self.net.eval().to(self.device)
        self.hidden_size = int(self.net.config.hidden_size)

    def embed(self, texts: list[str], prefix: str = "") -> np.ndarray:
        """One unit vector per text, the prefix glued in front of each ("query: " or "passage: ")."""
        if not texts:
            return np.zeros((0, self.hidden_size), dtype=np.float32)
        torch = self.torch
        out = []
        with torch.no_grad():
            for index in range(0, len(texts), BATCH):
                batch = self.tokenizer([prefix + text for text in texts[index:index + BATCH]], padding=True,
                                       truncation=True, max_length=MAX_TOKENS,
                                       return_tensors="pt").to(self.device)
                hidden = self.net(**batch).last_hidden_state
                mask = batch["attention_mask"][..., None]
                pooled = (hidden * mask).sum(1) / mask.sum(1)
                out.append(torch.nn.functional.normalize(pooled, dim=-1).cpu().numpy())
        return np.concatenate(out)
