"""Headless router/visual-parser timing; no microphone, model weights, network or desktop input."""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from statistics import median
from time import perf_counter_ns

import yaml

from runtime import lang
from runtime.host.windows.catalog import spoken_open
from runtime.host.windows.conversation import Intent, classify
from runtime.host.windows.fastpress import quick_target
from runtime.host.windows.fastscroll import ScrollDecision, quick_scroll
from runtime.host.windows.preview_setup import copy
from runtime.host.windows.preview_screen import project_screen
from runtime.host.windows.tars import VisualDecision, decision
from tests.support.windows_preview import GEOMETRY, TREE

REPEATS = 1000
CASE_REPEATS = 100


def route(transcript: str, language: str, wording: dict) -> Intent:
    """Measure the same early conversation and exact app routes as the preview loop."""
    intent = classify(transcript, wording)
    if intent == Intent.UNDECIDED and spoken_open(transcript, language) is not None:
        return Intent.ACTION
    return intent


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


def measure_routes(language: str, cases: list[list[str]]) -> dict[str, float | int]:
    wording = copy(language)
    samples = []
    correct = 0
    for name, transcript, expected in cases:
        predicted = route(transcript, language, wording)
        correct += predicted == Intent(expected)
        if predicted != Intent(expected):
            raise AssertionError(f"router case {language}/{name}: {predicted} != {expected}")
        for _ in range(CASE_REPEATS):
            start = perf_counter_ns()
            route(transcript, language, wording)
            samples.append((perf_counter_ns() - start) / 1_000_000)
    samples.sort()
    return {"cases": len(cases), "correct": correct, "accuracy_percent": round(100 * correct / len(cases), 2),
            "p50_ms": round(median(samples), 4), "p95_ms": round(samples[int(len(samples) * .95)], 4)}


def main() -> None:
    cases = yaml.safe_load((Path(lang.ROOT) / "data" / "windows_router_cases.yaml").read_text(encoding="utf-8"))
    screen = project_screen(TREE, GEOMETRY)
    number_tree = replace(TREE, nodes=(*TREE.nodes[:2], replace(TREE.nodes[2], name="7"), *TREE.nodes[3:]))
    number_screen = project_screen(number_tree, GEOMETRY)
    public_screen = project_screen(replace(TREE, redacted_subtrees=0), GEOMETRY)
    copy_es = copy("es")
    results = {
        "en": measure_routes("en", cases["en"]),
        "es": measure_routes("es", cases["es"]),
        "visual_coordinate": measure(
            lambda: decision("Action: click(start_box='(100,100)')", screen),
            VisualDecision((100, 80), None)),
        "local_button": measure(
            lambda: quick_target("Pulsa el botón siete", number_screen.snapshot, copy_es), 3),
        "local_scroll": measure(
            lambda: quick_scroll("Desplázate hacia abajo", public_screen, copy_es),
            ScrollDecision((500, 400), -120)),
    }
    print(json.dumps({"scope": "headless_router_only", "repeats_per_case": CASE_REPEATS,
                      "results": results}, sort_keys=True))


if __name__ == "__main__":
    main()
