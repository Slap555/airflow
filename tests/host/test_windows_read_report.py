from __future__ import annotations

import pytest

from runtime.host.windows.read_report import parse_report


def failure() -> dict[str, object]:
    return {"stage": "element_password", "reason": "password_state_unknown", "hwnd": 42,
            "pid": 100, "depth": 3, "node": 1, "child_index": 2, "hresult": None}


def test_failure_is_distinct_from_a_partial_success() -> None:
    refused = parse_report({"result": None, "failure": failure(), "warnings": []})
    partial = parse_report({"result": {"nodes": []}, "failure": None, "warnings": [failure()]})

    assert refused.failure is not None
    assert refused.failure.reason == "password_state_unknown"
    assert partial.failure is None
    assert partial.warnings[0].child_index == 2


@pytest.mark.parametrize("answer", [
    {"result": {}, "failure": failure(), "warnings": []},
    {"result": None, "failure": None, "warnings": []},
    {"result": {}, "failure": None, "warnings": [failure()] * 33},
    {"result": None, "failure": {**failure(), "pid": -1}, "warnings": []},
    {"result": None, "failure": {**failure(), "reason": "line\ncontent"}, "warnings": []},
])
def test_inspection_rejects_ambiguous_or_malformed_diagnostics(answer: object) -> None:
    with pytest.raises(OSError):
        parse_report(answer)
