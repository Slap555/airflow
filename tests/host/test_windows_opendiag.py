import json

import pytest

from runtime.host.windows.feedback import PreviewFailure, Reason
from runtime.host.windows.opendiag import write_open_diagnostic
from runtime.host.windows.preview import VoicePreview
from runtime.host.windows.openflow import OpenRequest, open_app
from runtime.overlaybridge import OverlayBridge
from tests.support.windows_preview import Host


def test_open_diagnostic_is_disabled_by_default(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("AIRFLOW_OPEN_APP_DIAGNOSTICS", raising=False)

    write_open_diagnostic("Abre la Calculadora", None, None, "refused")

    assert not (tmp_path / "Airflow").exists()


def test_open_diagnostic_records_only_latest_request(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("AIRFLOW_OPEN_APP_DIAGNOSTICS", "1")
    path = tmp_path / "Airflow" / "open-app-diagnostic.json"

    write_open_diagnostic("Abre la Calculadora", None, None, "refused")
    write_open_diagnostic("Abre Edge", 'open_app "Edge"', ("C:/Edge.exe", "exact"), "pinned")

    assert json.loads(path.read_text(encoding="utf-8")) == {
        "transcript": "Abre Edge", "qwen_raw": 'open_app "Edge"',
        "resolve": ["C:/Edge.exe", "exact"], "launch": "pinned",
    }


def test_open_failure_preserves_guard_and_reports_resolve(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("AIRFLOW_OPEN_APP_DIAGNOSTICS", "1")
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.diagnostics.input_enabled = True

    class Apps:
        def resolve(self, name: str) -> None:
            return None

        def open(self, name: str, transcript: str, check) -> None:
            raise PermissionError("not installed")

    host.apps = Apps()
    preview = VoicePreview(host, OverlayBridge(lambda _: None), lambda *_: None)

    with pytest.raises(PreviewFailure) as error:
        open_app(preview, OpenRequest("calculadora", "Abre la Calculadora", None))

    assert error.value.reason is Reason.FOCUS_CHANGED
    path = tmp_path / "Airflow" / "open-app-diagnostic.json"
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "transcript": "Abre la Calculadora", "qwen_raw": None, "resolve": None,
        "launch": "refused:windows_preview_focus_changed",
    }
