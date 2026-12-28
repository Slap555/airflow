from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Protocol

import numpy as np

from .directml import build
from .torch_encoder import TorchEncoder

LOGGER = logging.getLogger(__name__)


class Encoder(Protocol):
    name: str

    def embed(self, texts: list[str], prefix: str = "") -> np.ndarray: ...


class WindowsEncoder:
    def __init__(self, folder: str, device: str = "auto", *,
                 torch_factory: Callable[..., TorchEncoder] = TorchEncoder,
                 directml_factory: Callable[[TorchEncoder], Encoder] = build) -> None:
        if device not in ("auto", "directml", "cpu", "cuda"):
            raise ValueError(f"unknown Windows prefilter device: {device}")
        self.folder = folder
        self._lock = threading.Lock()
        self.torch_factory = torch_factory
        self.device = "cpu"
        self.encoder: Encoder = self._build(device, directml_factory)

    @property
    def name(self) -> str:
        return self.encoder.name

    def _cpu(self) -> TorchEncoder:
        return self.torch_factory(self.folder, "cpu", local_only=True)

    def _build(self, device: str, directml_factory: Callable[[TorchEncoder], Encoder]) -> Encoder:
        if device == "cpu":
            return self._cpu()
        if device == "cuda":
            return self._cuda()
        cpu = self._cpu()
        try:
            accelerated = directml_factory(cpu)
        except Exception as error:  # noqa: BLE001  optional native runtime or ONNX export can fail
            LOGGER.warning("DirectML prefilter unavailable; using CPU: %s", error)
            return cpu
        self.device = "directml"
        return accelerated

    def _cuda(self) -> TorchEncoder:
        try:
            accelerated = self.torch_factory(self.folder, "cuda", local_only=True)
        except RuntimeError as error:
            LOGGER.warning("CUDA prefilter unavailable; using CPU: %s", error)
            return self._cpu()
        self.device = accelerated.device
        return accelerated

    def embed(self, texts: list[str], prefix: str = "") -> np.ndarray:
        with self._lock:
            return self._embed(texts, prefix)

    def _embed(self, texts: list[str], prefix: str) -> np.ndarray:
        if self.device == "cpu":
            return self.encoder.embed(texts, prefix)
        try:
            return self.encoder.embed(texts, prefix)
        except Exception as error:  # noqa: BLE001  native providers can fail after initialization
            LOGGER.warning("%s prefilter failed; using CPU: %s", self.device, error)
        self.encoder = self._cpu()
        self.device = "cpu"
        return self.encoder.embed(texts, prefix)
