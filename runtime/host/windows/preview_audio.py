from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable

import numpy as np

from runtime.audio import CHUNK, SR, Endpointer, InputStream, Mic
from runtime.host import devices

from .feedback import PreviewFailure, Reason

MAX_CAPTURE_SECONDS = 30
MAX_CHUNKS = MAX_CAPTURE_SECONDS * SR // CHUNK


def collect(chunks: Iterable[np.ndarray], check: Callable[[], None]) -> np.ndarray:
    """Capture one utterance until 400 ms of silence, with a 30 second safety bound."""
    endpoint = Endpointer(learns_in_speech=False)
    pre_roll: deque[np.ndarray] = deque(maxlen=4)
    recorded: list[np.ndarray] = []
    for index, chunk in enumerate(chunks):
        check()
        samples = np.asarray(chunk, dtype=np.float32)
        if samples.shape != (CHUNK,) or not np.isfinite(samples).all():
            raise ValueError("invalid microphone chunk")

        boundary = endpoint.feed(samples)
        if boundary == "start":
            recorded.extend(pre_roll)
            pre_roll.clear()
        if recorded or boundary == "start":
            recorded.append(samples.copy())
        else:
            pre_roll.append(samples.copy())
        if boundary == "end" or index + 1 >= MAX_CHUNKS:
            break

    check()
    return np.concatenate(recorded) if recorded else np.empty(0, dtype=np.float32)


def normalize_chunk(samples: np.ndarray, sample_rate: int) -> np.ndarray:
    """Convert a native-rate 80 ms mono block to the model's 16 kHz format."""
    expected = round(sample_rate * CHUNK / SR)
    if sample_rate < 8000 or samples.shape != (expected,):
        raise ValueError("invalid native microphone block")

    if expected == CHUNK:
        return samples.astype(np.float32, copy=False)

    positions = np.arange(CHUNK, dtype=np.float64) * expected / CHUNK
    return np.interp(positions, np.arange(expected), samples).astype(np.float32)


def _open_native_rate(capture: Callable[[np.ndarray], None]) -> InputStream:
    import sounddevice

    if devices.is_microphone_access_denied():
        raise PreviewFailure(Reason.MICROPHONE_DENIED)

    if sounddevice.default.device[0] < 0:
        raise PreviewFailure(Reason.NO_MICROPHONE)

    rate = int(sounddevice.query_devices(kind="input")["default_samplerate"])
    if not 8000 <= rate <= 192000:
        raise ValueError("unsupported microphone sample rate")

    request = devices.InputRequest(sample_rate=rate, block_size=round(rate * CHUNK / SR))
    return devices.open_input(lambda samples: capture(normalize_chunk(samples, rate)), request)


def record(check: Callable[[], None]) -> np.ndarray:
    """Open the existing PortAudio microphone only for the explicit preview."""
    check()
    with Mic(stream=_open_native_rate) as microphone:
        return collect(microphone, check)


def record_stream(check: Callable[[], None], consume: Callable[[Iterable[np.ndarray]], str]) -> str:
    """Keep the microphone open while the cloud provider confirms a turn."""
    check()
    with Mic(stream=_open_native_rate) as microphone:
        return consume(microphone)
