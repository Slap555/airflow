from __future__ import annotations

import argparse
from io import BytesIO
import json
from pathlib import Path
from statistics import median
from time import perf_counter

from PIL import Image, ImageDraw

from runtime.host.windows.omni import detect


def benchmark(weights: Path, repeats: int, canvas_pixels: int) -> dict[str, object]:
    """Measure cold load and warmed detector calls on a generated image."""
    if repeats < 2 or repeats > 20 or not weights.is_file():
        raise ValueError("provide local detector weights and 2 to 20 repeats")

    picture = Image.new("RGB", (1280, 720), "white")
    drawing = ImageDraw.Draw(picture)
    for index in range(48):
        left = (index % 8) * 154 + 12
        top = (index // 8) * 100 + 12
        drawing.rectangle((left, top, left + 120, top + 60), outline="black", width=2)
    memory = BytesIO()
    picture.save(memory, format="PNG")
    image = memory.getvalue()

    times = []
    for _ in range(repeats + 1):
        start = perf_counter()
        regions = detect(image, weights, canvas_pixels)
        times.append(round((perf_counter() - start) * 1000, 2))

    warm = sorted(times[1:])
    return {"model": "icon_detect_v3", "device": "cpu", "image": [1280, 720], "canvas": canvas_pixels,
            "cold_ms": times[0], "warm_p50_ms": median(warm),
            "warm_p95_ms": warm[min(len(warm) - 1, int(len(warm) * 0.95))],
            "regions": len(regions), "scope": "synthetic_latency_only"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Local CPU latency of the OmniParser detector")
    parser.add_argument("--weights", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--canvas", type=int, choices=(320, 640, 1280), default=1280)
    arguments = parser.parse_args()
    print(json.dumps(benchmark(arguments.weights, arguments.repeats, arguments.canvas)))
