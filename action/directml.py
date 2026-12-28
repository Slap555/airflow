from __future__ import annotations

import io
from typing import TYPE_CHECKING

import numpy as np

from .torch_encoder import BATCH, MAX_TOKENS

if TYPE_CHECKING:
    from .torch_encoder import TorchEncoder

PROVIDER = "DmlExecutionProvider"
CPU_PROVIDER = "CPUExecutionProvider"
INPUTS = ("input_ids", "attention_mask")
OUTPUT = "last_hidden_state"
OPSET = 17


def export_encoder(encoder: TorchEncoder) -> bytes:
    """Export the local CPU encoder with dynamic batch and token dimensions."""
    torch = encoder.torch

    class Graph(torch.nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.model = encoder.net

        def forward(self, input_ids: object, attention_mask: object) -> object:
            return self.model(input_ids=input_ids, attention_mask=attention_mask).last_hidden_state

    sample = encoder.tokenizer(["query: warm up"], return_tensors="pt")
    graph = io.BytesIO()
    axes = {name: {0: "batch", 1: "tokens"} for name in (*INPUTS, OUTPUT)}
    with torch.no_grad():
        torch.onnx.export(Graph().eval(), tuple(sample[name] for name in INPUTS), graph,
                          input_names=list(INPUTS), output_names=[OUTPUT], dynamic_axes=axes,
                          opset_version=OPSET, dynamo=False, external_data=False)
    return graph.getvalue()


def open_session(runtime: object, graph: bytes) -> object:
    """Open a DirectML session, retaining ONNX Runtime's CPU operator fallback."""
    if PROVIDER not in runtime.get_available_providers():
        raise RuntimeError("ONNX Runtime has no DirectML provider")
    options = runtime.SessionOptions()
    options.enable_mem_pattern = False
    options.execution_mode = runtime.ExecutionMode.ORT_SEQUENTIAL
    session = runtime.InferenceSession(graph, sess_options=options, providers=[PROVIDER, CPU_PROVIDER])
    if PROVIDER not in session.get_providers():
        raise RuntimeError("DirectML could not initialize")
    session.disable_fallback()
    return session


def pool(hidden: np.ndarray, attention_mask: np.ndarray) -> np.ndarray:
    """Return the same mask-weighted, normalized embeddings as the torch encoder."""
    mask = attention_mask[..., None].astype(np.float32)
    pooled = (hidden * mask).sum(axis=1) / mask.sum(axis=1)
    return pooled / np.maximum(np.linalg.norm(pooled, axis=-1, keepdims=True), 1e-12)


class DirectMLEncoder:
    name = "directml"

    def __init__(self, session: object, tokenizer: object, hidden_size: int) -> None:
        self.session = session
        self.tokenizer = tokenizer
        self.hidden_size = hidden_size

    def embed(self, texts: list[str], prefix: str = "") -> np.ndarray:
        if not texts:
            return np.zeros((0, self.hidden_size), dtype=np.float32)
        outputs = []
        for index in range(0, len(texts), BATCH):
            batch = self.tokenizer([prefix + text for text in texts[index:index + BATCH]], padding=True,
                                   truncation=True, max_length=MAX_TOKENS, return_tensors="np")
            inputs = {name: np.asarray(batch[name], dtype=np.int64) for name in INPUTS}
            hidden, = self.session.run([OUTPUT], inputs)
            if hidden.shape != (*inputs["attention_mask"].shape, self.hidden_size):
                raise RuntimeError("DirectML returned an unexpected hidden state shape")
            embeddings = pool(hidden, inputs["attention_mask"])
            if not np.isfinite(embeddings).all():
                raise RuntimeError("DirectML returned a non-finite embedding")
            outputs.append(embeddings)
        return np.concatenate(outputs)


def build(encoder: TorchEncoder) -> DirectMLEncoder:
    """Build an accelerated session from the exact local model used by torch."""
    import onnxruntime

    if PROVIDER not in onnxruntime.get_available_providers():
        raise RuntimeError("ONNX Runtime has no DirectML provider")
    session = open_session(onnxruntime, export_encoder(encoder))
    return DirectMLEncoder(session, encoder.tokenizer, encoder.hidden_size)
