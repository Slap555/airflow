from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from action.directml import CPU_PROVIDER, PROVIDER, DirectMLEncoder, open_session, pool
from action.torch_encoder import TorchEncoder
from action.windows_encoder import WindowsEncoder


class FakeEncoder:
    name = "torch"

    def __init__(self, device: str = "cpu", fail: bool = False) -> None:
        self.device = device
        self.fail = fail

    def embed(self, texts: list[str], prefix: str = "") -> np.ndarray:
        if self.fail:
            raise RuntimeError("device removed")
        return np.ones((len(texts), 2), dtype=np.float32)


class Factory:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, bool]] = []

    def __call__(self, folder: str, device: str, *, local_only: bool) -> FakeEncoder:
        self.calls.append((folder, device, local_only))
        return FakeEncoder(device)


def unavailable(encoder: FakeEncoder) -> FakeEncoder:
    raise RuntimeError("GPU unavailable")


@pytest.mark.parametrize("device", ["auto", "directml"])
def test_unavailable_directml_uses_local_cpu(device: str) -> None:
    factory = Factory()
    encoder = WindowsEncoder("local", device, torch_factory=factory, directml_factory=unavailable)
    assert encoder.device == "cpu"
    assert factory.calls == [("local", "cpu", True)]
    assert encoder.embed(["save"]).shape == (1, 2)


def test_cpu_never_attempts_directml() -> None:
    factory = Factory()
    calls = []

    def accelerated(encoder: FakeEncoder) -> FakeEncoder:
        calls.append(encoder)
        return encoder

    encoder = WindowsEncoder("local", "cpu", torch_factory=factory, directml_factory=accelerated)
    assert encoder.device == "cpu"
    assert not calls


def test_failed_directml_inference_retries_on_local_cpu() -> None:
    factory = Factory()
    encoder = WindowsEncoder("local", torch_factory=factory,
                             directml_factory=lambda _: FakeEncoder("directml", fail=True))
    assert encoder.device == "directml"
    assert encoder.embed(["save"]).tolist() == [[1.0, 1.0]]
    assert encoder.device == "cpu"
    encoder.embed(["save"])
    assert factory.calls == [("local", "cpu", True), ("local", "cpu", True)]


def test_explicit_cuda_does_not_attempt_directml() -> None:
    factory = Factory()
    encoder = WindowsEncoder("local", "cuda", torch_factory=factory, directml_factory=unavailable)
    assert encoder.device == "cuda"
    assert factory.calls == [("local", "cuda", True)]


def test_invalid_device_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown Windows prefilter device"):
        WindowsEncoder("local", "mps")


def test_missing_local_folder_never_reaches_transformers(tmp_path) -> None:
    with pytest.raises(FileNotFoundError, match="local prefilter weights are missing"):
        TorchEncoder(str(tmp_path / "missing"), local_only=True)


class FakeRuntime:
    ExecutionMode = SimpleNamespace(ORT_SEQUENTIAL="sequential")

    def __init__(self, available: list[str], active: list[str]) -> None:
        self.available = available
        self.active = active
        self.calls = []
        self.fallback_disabled = False

    def disable_fallback(self) -> None:
        self.fallback_disabled = True

    def get_available_providers(self) -> list[str]:
        return self.available

    def SessionOptions(self) -> SimpleNamespace:
        return SimpleNamespace()

    def InferenceSession(self, graph: bytes, sess_options: object, providers: list[str]) -> object:
        self.calls.append((graph, sess_options, providers))
        return SimpleNamespace(get_providers=lambda: self.active, disable_fallback=self.disable_fallback)


def test_directml_session_uses_sequential_execution_and_cpu_operator_fallback() -> None:
    runtime = FakeRuntime([PROVIDER, CPU_PROVIDER], [PROVIDER, CPU_PROVIDER])
    open_session(runtime, b"graph")
    graph, options, providers = runtime.calls[0]
    assert graph == b"graph"
    assert options.enable_mem_pattern is False
    assert options.execution_mode == "sequential"
    assert providers == [PROVIDER, CPU_PROVIDER]
    assert runtime.fallback_disabled


@pytest.mark.parametrize("available,active", [([CPU_PROVIDER], [CPU_PROVIDER]),
                                              ([PROVIDER, CPU_PROVIDER], [CPU_PROVIDER])])
def test_unavailable_or_inactive_provider_is_not_reported_as_directml(available, active) -> None:
    with pytest.raises(RuntimeError, match="DirectML"):
        open_session(FakeRuntime(available, active), b"graph")


def test_pooling_masks_padding_and_normalizes() -> None:
    hidden = np.array([[[3, 4], [100, 100]], [[0, 2], [0, 4]]], dtype=np.float32)
    mask = np.array([[1, 0], [1, 1]])
    assert np.allclose(pool(hidden, mask), [[0.6, 0.8], [0, 1]])


class FakeTokenizer:
    def __init__(self) -> None:
        self.texts = []

    def __call__(self, texts: list[str], **options: object) -> dict[str, np.ndarray]:
        self.texts.extend(texts)
        assert options["return_tensors"] == "np"
        assert options["max_length"] == 48
        return {"input_ids": np.ones((len(texts), 2)), "attention_mask": np.ones((len(texts), 2))}


class FakeSession:
    def __init__(self) -> None:
        self.batches = []

    def run(self, outputs: list[str], inputs: dict[str, np.ndarray]) -> list[np.ndarray]:
        assert outputs == ["last_hidden_state"]
        assert all(value.dtype == np.int64 for value in inputs.values())
        count = len(inputs["input_ids"])
        self.batches.append(count)
        return [np.tile(np.array([[[3, 4]]], dtype=np.float32), (count, 2, 1))]


def test_directml_embed_batches_and_preserves_text_order() -> None:
    session = FakeSession()
    tokenizer = FakeTokenizer()
    encoder = DirectMLEncoder(session, tokenizer, 2)
    texts = [str(index) for index in range(129)]
    results = encoder.embed(texts, "query: ")
    assert session.batches == [128, 1]
    assert tokenizer.texts == ["query: " + text for text in texts]
    assert np.allclose(results, [[0.6, 0.8]] * 129)
    assert encoder.embed([]).shape == (0, 2)
