from __future__ import annotations

import numpy as np
import pytest

from runtime.host.windows.omni import CANVAS_PIXELS, STRIDES, Region, decode, describe


def heads(canvas_pixels: int = CANVAS_PIXELS) -> tuple[np.ndarray, ...]:
    outputs = []
    for stride in STRIDES:
        side = canvas_pixels // stride
        outputs.extend((np.full((1, 1, side, side), -80, dtype=np.float32),
                        np.zeros((1, 4, side, side), dtype=np.float32)))

    return tuple(outputs)


def test_detector_decodes_a_box_on_a_letterboxed_window() -> None:
    outputs = heads()
    outputs[0][0, 0, 20, 40] = 8
    outputs[1][0, :, 20, 40] = 2

    regions = decode(outputs, 640, 320, 2)

    assert regions[0].bounds == (154, 74, 170, 90)
    assert regions[0].confidence > 0.99
    assert describe(regions, 640, 320) == "Interactive regions (normalized x1,y1,x2,y2): (241, 231, 266, 281)"


@pytest.mark.parametrize("canvas_pixels", [320, 640])
def test_smaller_canvases_map_regions_back_to_physical_pixels(canvas_pixels: int) -> None:
    outputs = heads(canvas_pixels)
    outputs[0][0, 0, 5, 10] = 8
    outputs[1][0, :, 5, 10] = 2

    regions = decode(outputs, 640, 320, canvas_pixels / 640, canvas_pixels)

    multiplier = 640 / canvas_pixels
    assert regions[0].bounds == tuple(round(edge * multiplier) for edge in (68, 28, 100, 60))


def test_detector_rejects_overlapping_and_outside_candidates() -> None:
    outputs = heads()
    outputs[0][0, 0, 0, 0] = 10
    outputs[0][0, 0, 0, 1] = 9
    outputs[1][0, :, 0, 0] = 3
    outputs[1][0, :, 0, 1] = 3
    outputs[0][0, 0, 2, 2] = float("nan")

    regions = decode(outputs, 30, 20, 1)

    assert len(regions) == 1
    assert regions[0].bounds == (0, 0, 28, 20)


@pytest.mark.parametrize("scale", [0, -1, float("nan")])
def test_detector_refuses_invalid_scale(scale: float) -> None:
    with pytest.raises(ValueError, match="geometry"):
        decode(heads(), 640, 320, scale)


def test_region_hints_are_bounded_and_contain_no_screen_content() -> None:
    regions = [Region((0, 0, 100, 100), 0.8)] * 40

    hint = describe(regions, 200, 200)

    assert hint.count("(0, 0, 500, 500)") == 24
    assert describe(regions, 0, 200) == ""
