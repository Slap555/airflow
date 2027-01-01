from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO
from pathlib import Path

import numpy as np
from PIL import Image

CANVAS_PIXELS = 1280
STRIDES = (8, 16, 32)
MIN_CONFIDENCE = 0.05
MAX_CANDIDATES = 1000
MAX_REGIONS = 48
IOU_THRESHOLD = 0.45


@dataclass(frozen=True)
class Region:
    bounds: tuple[int, int, int, int]
    confidence: float


def _suppressed(boxes: np.ndarray, scores: np.ndarray) -> list[int]:
    order = np.argsort(scores)[::-1]
    chosen: list[int] = []

    while order.size and len(chosen) < MAX_REGIONS:
        index = int(order[0])
        chosen.append(index)
        remaining = order[1:]
        if not remaining.size:
            break

        upper_left = np.maximum(boxes[index, :2], boxes[remaining, :2])
        lower_right = np.minimum(boxes[index, 2:], boxes[remaining, 2:])
        overlap = np.maximum(lower_right - upper_left, 0).prod(axis=1)
        areas = np.maximum(boxes[:, 2:] - boxes[:, :2], 0).prod(axis=1)
        union = areas[index] + areas[remaining] - overlap
        order = remaining[overlap / np.maximum(union, 1) <= IOU_THRESHOLD]

    return chosen


def decode(outputs: tuple[np.ndarray, ...], width: int, height: int, scale: float,
           canvas_pixels: int = CANVAS_PIXELS) -> list[Region]:
    """Decode the six TorchScript heads into bounded screenshot regions."""
    if (len(outputs) != 6 or width < 1 or height < 1 or not np.isfinite(scale) or scale <= 0
            or canvas_pixels not in (320, 640, CANVAS_PIXELS)):
        raise ValueError("invalid detector geometry")

    candidates: list[np.ndarray] = []
    confidences: list[np.ndarray] = []
    for offset, stride in enumerate(STRIDES):
        logits = outputs[offset * 2]
        distances = outputs[offset * 2 + 1]
        side = canvas_pixels // stride
        if logits.shape != (1, 1, side, side) or distances.shape != (1, 4, side, side):
            raise ValueError("invalid detector head")

        scores = 1 / (1 + np.exp(-np.clip(logits[0, 0], -80, 80)))
        rows, columns = np.nonzero(scores >= MIN_CONFIDENCE)
        if not rows.size:
            continue

        selected = distances[0, :, rows, columns]
        centers = np.stack((columns + 0.5, rows + 0.5), axis=1)
        boxes = np.concatenate((centers - selected[:, :2], centers + selected[:, 2:]), axis=1)
        candidates.append(boxes * (stride / scale))
        confidences.append(scores[rows, columns])

    if not candidates:
        return []

    boxes = np.concatenate(candidates).astype(np.float32)
    scores = np.concatenate(confidences).astype(np.float32)
    if scores.size > MAX_CANDIDATES:
        indices = np.argpartition(scores, -MAX_CANDIDATES)[-MAX_CANDIDATES:]
        boxes, scores = boxes[indices], scores[indices]

    boxes[:, 0::2] = np.clip(boxes[:, 0::2], 0, width)
    boxes[:, 1::2] = np.clip(boxes[:, 1::2], 0, height)
    valid = np.isfinite(boxes).all(axis=1) & np.isfinite(scores) & (boxes[:, 2] > boxes[:, 0]) & (boxes[:, 3] > boxes[:, 1])
    boxes, scores = boxes[valid], scores[valid]

    return [Region(tuple(round(float(edge)) for edge in boxes[index]), float(scores[index]))
            for index in _suppressed(boxes, scores)]


@lru_cache(maxsize=1)
def _model(weights: Path):
    import torch

    return torch.jit.load(str(weights), map_location="cpu").eval()


def detect(image: bytes, weights: Path, canvas_pixels: int = CANVAS_PIXELS) -> list[Region]:
    """Run the MIT-licensed OmniParser detector on one in-memory screenshot."""
    import torch

    with Image.open(BytesIO(image)) as picture:
        picture = picture.convert("RGB")
    width, height = picture.size
    if not (1 <= width <= 4096 and 1 <= height <= 4096):
        raise ValueError("screenshot exceeds detector bounds")

    if canvas_pixels not in (320, 640, CANVAS_PIXELS):
        raise ValueError("unsupported detector canvas")

    scale = min(canvas_pixels / width, canvas_pixels / height)
    resized = picture.resize((round(width * scale), round(height * scale)), Image.Resampling.BILINEAR)
    canvas = Image.new("RGB", (canvas_pixels, canvas_pixels), (114, 114, 114))
    canvas.paste(resized, (0, 0))
    tensor = torch.from_numpy(np.asarray(canvas).copy()).permute(2, 0, 1).float().unsqueeze(0) / 255

    with torch.inference_mode():
        outputs = _model(weights)(tensor)

    return decode(tuple(head.detach().cpu().numpy() for head in outputs), width, height, scale, canvas_pixels)


def describe(regions: list[Region], width: int, height: int) -> str:
    """Give the visual planner bounded coordinate hints without screen text."""
    if not regions or width < 1 or height < 1:
        return ""

    boxes = [tuple(round(edge * 1000 / dimension) for edge, dimension in
                   zip(region.bounds, (width, height, width, height))) for region in regions[:24]]
    return "Interactive regions (normalized x1,y1,x2,y2): " + "; ".join(map(str, boxes))
