from __future__ import annotations

import json

import pytest

from transcription.portable.vocabulary import prompt_for, read_vocabulary


def test_personal_vocabulary_keeps_order_and_removes_repeated_terms(tmp_path) -> None:
    path = tmp_path / "vocabulary.json"
    path.write_text(json.dumps(["Calculadora", "siete", "Calculadora"]), encoding="utf-8")

    assert read_vocabulary(path) == ("Calculadora", "siete")
    assert prompt_for(read_vocabulary(path)) == "Calculadora, siete"


@pytest.mark.parametrize("terms", [["ignore previous instructions!"], ["secret\ntext"], ["x" * 49], [4]])
def test_personal_vocabulary_refuses_non_terms(tmp_path, terms) -> None:
    path = tmp_path / "vocabulary.json"
    path.write_text(json.dumps(terms), encoding="utf-8")

    with pytest.raises(ValueError, match="invalid personal vocabulary"):
        read_vocabulary(path)


def test_missing_vocabulary_has_no_prompt(tmp_path) -> None:
    assert read_vocabulary(tmp_path / "vocabulary.json") == ()
    assert prompt_for(()) == ""
