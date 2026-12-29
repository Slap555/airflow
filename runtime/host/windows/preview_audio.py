from __future__ import annotations

from collections.abc import Callable, Iterable

import numpy as np

from runtime.audio import CHUNK, SR, InputStream, Mic
from runtime.host import devices

from .feedback import PreviewFailure, Reason

CAPTURE_SECONDS = 6
CHECK_INTERVAL_CHUNKS = 5
MINIMUM_LOUD_CHUNKS = 3
RMS_FLOOR = 0.008
MAX_CHUNKS = CAPTURE_SECONDS * SR // CHUNK


def collect(chunks: Iterable[np.ndarray], check: Callable[[], None]) -> np.ndarray:
    """Collect a bounded utterance, rejecting silence and checking the read-only target."""
    recorded = []
    loud = 0
    for index, chunk in enumerate(chunks):
        if index % CHECK_INTERVAL_CHUNKS == 0:
            check()
        samples = np.asarray(chunk, dtype=np.float32)
        if samples.shape != (CHUNK,) or not np.isfinite(samples).all():
            raise ValueError("invalid microphone chunk")

        recorded.append(samples.copy())
        loud += float(np.sqrt(np.mean(samples ** 2))) >= RMS_FLOOR
        if len(recorded) >= MAX_CHUNKS:
            break

    check()
    if loud < MINIMUM_LOUD_CHUNKS:
        return np.empty(0, dtype=np.float32)

    return np.concatenate(recorded)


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
