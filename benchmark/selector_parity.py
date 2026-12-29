from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Iterator, Sequence
from dataclasses import asdict
from pathlib import Path

from benchmark.selector_smoke import (
    DEFAULT_REPEATS, MODEL_PARTS, REQUESTS, WARM_UP_RUNS, ModelFolders, Selector,
    SelectorCall, SelectorFactory, build_selector, force_offline_environment,
    is_correct_target, run_smoke,
)
from runtime import models
from runtime.actions import Action
from runtime.snapshot import Snapshot

DEFAULT_THREADS = 8


def verify_packs(root: Path, manifest: dict) -> dict[str, str]:
    """Require every locked file to match the released trained packs."""
    verified = {}
    for part in MODEL_PARTS:
        files = (manifest.get(part) or {}).get("files") or {}
        if not files:
            raise ValueError(f"no locked files for {part}")

        for relative, expected in files.items():
            path = root / part / relative
            if not path.is_file() or path.stat().st_size != expected["bytes"]:
                raise ValueError(f"missing or wrong-sized model file: {part}/{relative}")
            if models.digest(str(path)) != expected["sha256"]:
                raise ValueError(f"model SHA-256 mismatch: {part}/{relative}")
            verified[f"{part}/{relative}"] = expected["sha256"]

    return verified


def build_cpu(folders: ModelFolders, threads: int) -> Selector:
    """Load the production selector and prefilter explicitly on CPU."""
    import torch

    from action.prefilter import Prefilter
    from action.torch_selector import TorchSelector

    torch.set_num_threads(threads)
    torch.set_num_interop_threads(1)
    return TorchSelector(str(folders.selector),
                         prefilter=Prefilter(str(folders.prefilter), local_only=True))


class RecordingSelector:
    def __init__(self, selector: Selector) -> None:
        self.selector = selector
        self.cases: list[dict] = []
        self.prime_ms: dict[int, float] = {}

    @property
    def last(self) -> SelectorCall:
        """Expose the production call timings to the common benchmark."""
        return self.selector.last

    def prime(self, snapshot: Snapshot) -> float:
        """Record label embedding preparation time separately."""
        milliseconds = self.selector.prime(snapshot)
        self.prime_ms[len(snapshot.elements)] = milliseconds
        return milliseconds

    def plan(self, language: str, transcript: str, snapshot: Snapshot,
             history: list[str]) -> Iterator[Action]:
        """Record only synthetic fixture actions, never execute them."""
        request = next(request for request in REQUESTS if request.command == transcript)
        actions = list(self.selector.plan(language, transcript, snapshot, history))
        self.cases.append({"buttons": len(snapshot.elements), "language": language,
                           "request": transcript, "expected_label": request.target_label,
                           "actions": [action.line() for action in actions],
                           "correct": is_correct_target(actions, snapshot, request)})
        yield from actions


def measure(root: Path, repeats: int, factory: SelectorFactory) -> dict:
    """Reuse the common bilingual workload and capture its checked actions."""
    recordings: list[RecordingSelector] = []
    load_ms: list[float] = []

    def record(folders: ModelFolders) -> RecordingSelector:
        started = time.perf_counter()
        selector = RecordingSelector(factory(folders))
        load_ms.append(round((time.perf_counter() - started) * 1000, 1))
        recordings.append(selector)
        return selector

    summary = run_smoke(root, repeats, record)
    recording = recordings[0]
    return {"summary": asdict(summary), "load_ms": load_ms[0],
            "prime_ms": recording.prime_ms, "cases": recording.cases[1 + WARM_UP_RUNS:]}


def compare(report: dict, reference: dict) -> dict:
    """Compare checked action lines only for identical models and workloads."""
    if not isinstance(reference, dict) or report["weights"] != reference.get("weights"):
        raise ValueError("reference used different model files")

    cases, expected = report["cases"], reference.get("cases")
    if not isinstance(expected, list) or len(cases) != len(expected):
        raise ValueError("reference used a different workload")

    differences = []
    for index, (actual, previous) in enumerate(zip(cases, expected, strict=True)):
        keys = ("buttons", "language", "request", "expected_label")
        if not isinstance(previous, dict) or any(actual[key] != previous.get(key) for key in keys):
            raise ValueError("reference used a different workload")
        if not isinstance(previous.get("actions"), list) or not all(
                isinstance(action, str) for action in previous["actions"]):
            raise ValueError("reference is missing checked actions")
        if actual["actions"] != previous["actions"]:
            differences.append(index)

    return {"exact_matches": len(cases) - len(differences), "requests": len(cases),
            "different_case_indices": differences}


def main(argv: Sequence[str] | None = None) -> int:
    """Run an offline CPU benchmark, optionally compare an MLX reference report."""
    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--backend", choices=("cpu", "mlx"), default="cpu")
    parser.add_argument("--threads", type=int, default=DEFAULT_THREADS)
    parser.add_argument("--repeats", type=int, default=DEFAULT_REPEATS)
    parser.add_argument("--reference", type=Path)
    arguments = parser.parse_args(argv)
    if arguments.threads < 1 or arguments.repeats < 1:
        parser.error("--threads and --repeats must be positive")
    if arguments.backend == "mlx" and sys.platform != "darwin":
        parser.error("the MLX reference must be run on macOS")

    force_offline_environment(os.environ)
    try:
        verified = verify_packs(arguments.models, models.lock())
        factory = build_selector if arguments.backend == "mlx" else lambda folders: build_cpu(folders, arguments.threads)
        report = measure(arguments.models, arguments.repeats, factory)
        report.update(backend=arguments.backend, weights=verified,
                      threads=arguments.threads if arguments.backend == "cpu" else None)
        if arguments.reference:
            reference = json.loads(arguments.reference.read_text(encoding="utf-8-sig"))
            report["parity"] = compare(report, reference)
    except (OSError, ValueError) as error:
        parser.error(str(error))

    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
