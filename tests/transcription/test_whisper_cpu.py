from __future__ import annotations

from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from transcription.portable.whisper import MAX_AUDIO_SECONDS, WhisperCPU, model_folder


def test_whisper_folder_requires_local_weights(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AIRFLOW_MODELS", str(tmp_path))
    with pytest.raises(FileNotFoundError):
        model_folder()

    folder = tmp_path / "whisper-base"
    folder.mkdir()
    (folder / "config.json").write_text("{}", encoding="utf-8")
    (folder / "model.safetensors").write_bytes(b"fixture")
    assert model_folder() == folder


@pytest.mark.parametrize("language", ["en", "es", "auto"])
def test_whisper_transcribes_bounded_audio_without_translation(language: str, tmp_path: Path) -> None:
    options = {}

    class Processor:
        def __call__(self, audio, **kwargs):
            assert audio.shape == (16000,)
            assert kwargs == {"sampling_rate": 16000, "return_tensors": "pt", "return_attention_mask": True}
            return {"input_features": "features"}

        def batch_decode(self, generated, *, skip_special_tokens):
            assert generated == "tokens" and skip_special_tokens
            return ["  Save  "]

    def generate(**kwargs):
        options.update(kwargs)
        return "tokens"

    speech = WhisperCPU.__new__(WhisperCPU)
    speech.vocabulary = tmp_path / "vocabulary.json"
    speech.processor = Processor()
    speech.model = SimpleNamespace(generate=generate)
    speech.torch = SimpleNamespace(inference_mode=nullcontext)
    assert speech.transcribe(np.ones(16000, dtype=np.float32), language) == "Save"
    assert options["task"] == "transcribe"
    assert options["max_new_tokens"] == 64
    assert options["do_sample"] is False
    assert options.get("language") == (None if language == "auto" else language)
    assert options["input_features"] == "features"
    with pytest.raises(ValueError):
        speech.transcribe(np.empty(0, dtype=np.float32), language)
    with pytest.raises(ValueError):
        speech.transcribe(np.ones(MAX_AUDIO_SECONDS * 16000 + 1, dtype=np.float32), language)


def test_whisper_passes_personal_terms_as_initial_prompt(tmp_path: Path) -> None:
    vocabulary = tmp_path / "vocabulary.json"
    vocabulary.write_text('["Calculadora", "siete"]', encoding="utf-8")
    options = {}

    class Processor:
        def __call__(self, audio, **kwargs):
            return {}

        def get_prompt_ids(self, prompt, *, return_tensors):
            assert (prompt, return_tensors) == ("Calculadora, siete", "pt")
            return "prompt tokens"

        def batch_decode(self, generated, *, skip_special_tokens):
            return ["siete"]

    speech = WhisperCPU.__new__(WhisperCPU)
    speech.vocabulary = vocabulary
    speech.processor = Processor()
    speech.model = SimpleNamespace(generate=lambda **kwargs: options.update(kwargs))
    speech.torch = SimpleNamespace(inference_mode=nullcontext)

    assert speech.transcribe(np.ones(16000, dtype=np.float32), "es") == "siete"
    assert options["prompt_ids"] == "prompt tokens"
