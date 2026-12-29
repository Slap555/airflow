from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from benchmark.selector_parity import compare, measure, verify_packs
from benchmark.selector_smoke import FILLER_COUNTS, REQUESTS, synthetic_snapshot
from runtime.actions import Action
from tests.benchmarks.test_selector_smoke import (
    FakeFactory, FakeSelector, correct_answers, write_models,
)


def test_verify_checks_full_manifest(tmp_path: Path) -> None:
    root = write_models(tmp_path / "models")
    manifest = {}
    expected = {}
    for part in ("selector", "prefilter"):
        files = {}
        for file in (root / part).iterdir():
            contents = file.read_bytes()
            digest = hashlib.sha256(contents).hexdigest()
            files[file.name] = {"bytes": len(contents), "sha256": digest}
            expected[f"{part}/{file.name}"] = digest
        manifest[part] = {"files": files}

    assert verify_packs(root, manifest) == expected

    (root / "selector" / "config.json").write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        verify_packs(root, manifest)

    (root / "selector" / "config.json").unlink()
    with pytest.raises(ValueError, match="missing or wrong-sized"):
        verify_packs(root, manifest)


def test_measure_preserves_workload_and_records_checked_action_lines(tmp_path: Path) -> None:
    root = write_models(tmp_path / "models")
    selector = FakeSelector(correct_answers(synthetic_snapshot(36)))
    report = measure(root, 1, FakeFactory(selector))

    assert len(report["cases"]) == len(FILLER_COUNTS) * len(REQUESTS)
    assert len(selector.calls) == len(report["cases"]) + 2
    assert report["cases"][0] == {
        "buttons": 48, "language": "en", "request": REQUESTS[0].command,
        "expected_label": REQUESTS[0].target_label, "actions": ["press #1", "done"], "correct": True,
    }
    assert all(case["correct"] for case in report["cases"])
    assert report["prime_ms"] == {48: 0.0, 160: 0.0}
    assert report["load_ms"] >= 0
    assert report["summary"]["sizes"]["148"]["languages"]["es"]["accuracy"] == 1


def test_compare_exposes_exact_actions_and_rejects_incomparable_reports(tmp_path: Path) -> None:
    root = write_models(tmp_path / "models")
    answers = correct_answers(synthetic_snapshot(36))
    reference = measure(root, 1, FakeFactory(FakeSelector(answers)))
    reference["weights"] = {"selector/model.safetensors": "same"}
    answers[REQUESTS[0].command] = [Action("press", target=1)]
    report = measure(root, 1, FakeFactory(FakeSelector(answers)))
    report["weights"] = reference["weights"]

    assert compare(report, reference) == {
        "exact_matches": 22, "requests": 24, "different_case_indices": [0, 12],
    }
    assert compare(report, report)["exact_matches"] == 24
    reference["cases"][0]["request"] = "different"
    with pytest.raises(ValueError, match="different workload"):
        compare(report, reference)
    reference["weights"] = {}
    with pytest.raises(ValueError, match="different model files"):
        compare(report, reference)
