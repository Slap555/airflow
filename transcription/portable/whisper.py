from __future__ import annotations

from pathlib import Path

import numpy as np

from runtime import models
from transcription.base import SR
from transcription.local import is_complete_model_folder
from transcription.portable.vocabulary import prompt_for, read_vocabulary, vocabulary_path

MODEL_NAME = "whisper-base"
MAX_AUDIO_SECONDS = 30
MAX_NEW_TOKENS = 64
CPU_THREADS = 8
LANGUAGES = ("auto", "en", "es")


def model_folder() -> Path:
    """Resolve the explicitly installed multilingual Whisper pack."""
    folder = Path(models.home()) / MODEL_NAME
    if not is_complete_model_folder(str(folder)):
        raise FileNotFoundError("local Whisper base pack missing; see documentation/WINDOWS_CORE.md")
    return folder


class WhisperCPU:
    def __init__(self, folder: Path, vocabulary: Path | None = None) -> None:
        import torch
        from transformers import WhisperForConditionalGeneration, WhisperProcessor

        torch.set_num_threads(CPU_THREADS)
        self.torch = torch
        options = {"local_files_only": True, "trust_remote_code": False}
        self.processor = WhisperProcessor.from_pretrained(str(folder), **options)
        self.vocabulary = vocabulary if vocabulary is not None else vocabulary_path()
        self.model = WhisperForConditionalGeneration.from_pretrained(
            str(folder), use_safetensors=True, **options).to(device="cpu", dtype=torch.float32).eval()

    def transcribe(self, audio: np.ndarray, language: str) -> str:
        """Transcribe one bounded mono 16 kHz utterance locally, without translation."""
        if language not in LANGUAGES:
            raise ValueError("Windows voice preview supports English, Spanish and automatic language")
        if audio.ndim != 1 or not 0 < audio.size <= SR * MAX_AUDIO_SECONDS or not np.isfinite(audio).all():
            raise ValueError("invalid voice preview audio")

        inputs = self.processor(audio, sampling_rate=SR, return_tensors="pt", return_attention_mask=True)
        options = {} if language == "auto" else {"language": language}
        prompt = prompt_for(read_vocabulary(self.vocabulary))
        if prompt:
            options["prompt_ids"] = self.processor.get_prompt_ids(prompt, return_tensors="pt")
        with self.torch.inference_mode():
            generated = self.model.generate(**inputs, task="transcribe", num_beams=1, do_sample=False,
                                            max_new_tokens=MAX_NEW_TOKENS, return_timestamps=False, **options)

        return self.processor.batch_decode(generated, skip_special_tokens=True)[0].strip()
