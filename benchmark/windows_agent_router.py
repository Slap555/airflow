"""Headless router/visual-parser timing; no microphone, model weights, network or desktop input."""
from __future__ import annotations

import json
from statistics import median
from time import perf_counter_ns

from runtime.host.windows.conversation import Intent, classify
from runtime.host.windows.preview_setup import copy
from runtime.host.windows.preview_screen import project_screen
from runtime.host.windows.tars import VisualDecision, decision
from tests.support.windows_preview import GEOMETRY, TREE

REPEATS = 1000


def measure(operation, expected) -> dict[str, float]:
    samples = []
    for _ in range(REPEATS):
        start = perf_counter_ns()
        result = operation()
        samples.append((perf_counter_ns() - start) / 1_000_000)
        if result != expected:
            raise AssertionError("agent router result changed")
    samples.sort()
    return {"p50_ms": round(median(samples), 4), "p95_ms": round(samples[int(REPEATS * .95)], 4)}


def main() -> None:
    wording = copy("es")
    screen = project_screen(TREE, GEOMETRY)
    results = {
        "conversation": measure(lambda: classify("¿Cómo estás?", wording), Intent.QUESTION),
        "screen_question": measure(lambda: classify("¿Qué ves aquí?", wording), Intent.SCREEN),
        "action": measure(lambda: classify("Pulsa el siete", wording), Intent.ACTION),
        "visual_coordinate": measure(
            lambda: decision("Action: click(start_box='(100,100)')", screen),
            VisualDecision((100, 80), None)),
    }
    print(json.dumps({"scope": "headless_router_only", "repeats": REPEATS, "results": results}, sort_keys=True))


if __name__ == "__main__":
    main()
