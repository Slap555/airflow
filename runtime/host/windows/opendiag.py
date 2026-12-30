from __future__ import annotations

import json
import os
from pathlib import Path


def write_open_diagnostic(transcript: str, qwen_raw: str | None,
                          resolved: tuple[str, str] | None, outcome: str) -> None:
    """Replace the local opt-in diagnostic for the most recent app request."""
    if os.environ.get("AIRFLOW_OPEN_APP_DIAGNOSTICS") != "1":
        return

    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return

    try:
        folder = Path(local) / "Airflow"
        folder.mkdir(parents=True, exist_ok=True)
        report = {"transcript": transcript, "qwen_raw": qwen_raw, "resolve": resolved, "launch": outcome}
        (folder / "open-app-diagnostic.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    except OSError:
        return
