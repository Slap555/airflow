from dataclasses import replace

import numpy as np
import pytest

from runtime.actions import Action
from runtime.host.windows.catalog import named_in_speech, spoken_open
from runtime.host.windows.pinned import PinnedWindow
from runtime.host.windows.preview import VoicePreview
from runtime.host.windows.openflow import OpenRequest, open_app
from runtime.host.windows.window import WindowRef, foreground_match
from runtime.overlaybridge import OverlayBridge
from tests.support.windows_preview import Host, PINNED, Selector, TARGET, immediate_wait


class OpenedCalculator:
    def __init__(self) -> None:
        self.launches = 0

    def resolve(self, name: str) -> tuple[str, str]:
        return ("C:/Windows/System32/calc.exe", "exact")

    def open(self, name: str, transcript: str, check) -> PinnedWindow:
        check()
        if not named_in_speech(name, transcript):
            raise PermissionError("app name not spoken")
        self.launches += 1
        return PINNED


@pytest.mark.parametrize(("opted_in", "input_built"), [(False, True), (True, False)])
def test_opening_an_app_needs_both_the_opt_in_and_an_input_build(
    monkeypatch: pytest.MonkeyPatch, opted_in: bool, input_built: bool,
) -> None:
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1" if opted_in else "0")
    host = Host()
    host.apps = OpenedCalculator()
    host.diagnostics.input_enabled = input_built
    records: list[object] = []
    preview = VoicePreview(host, OverlayBridge(records.append), lambda *_: None, language="es")

    open_app(preview, OpenRequest("Calculadora", "Abre la Calculadora", None))

    assert host.apps.launches == 0
    assert host.preview_reader.pinned is None
    assert records[-1].text == "Solo vista previa. No abro apps con el control del escritorio apagado."


def test_calculator_window_settles_after_transient_uia_failure_and_session_remains_active(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.apps = OpenedCalculator()
    host.diagnostics.input_enabled = True
    attempts = 0
    original = host.diagnostics.read_pinned_tree

    def read_pinned_tree():
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise OSError("UWP frame is still starting")
        return original()

    host.diagnostics.read_pinned_tree = read_pinned_tree
    preview = VoicePreview(host, OverlayBridge(lambda _: None), lambda *_: None, language="es",
                           wait=lambda seconds, check: check())

    open_app(preview, OpenRequest("Calculadora", "Abre la Calculadora", None))

    assert attempts >= 3
    assert host.preview_reader.pinned == PINNED
    assert not preview.stop_flag.is_set()


def test_uwp_frame_is_chosen_only_after_the_verified_window_takes_foreground() -> None:
    calculator = WindowRef(10, 11)
    unrelated = WindowRef(30, 31)

    assert foreground_match([calculator], unrelated.hwnd) is None
    assert foreground_match([calculator], calculator.hwnd) == calculator
    assert foreground_match([calculator, unrelated], calculator.hwnd) == calculator
    assert foreground_match([calculator, calculator], calculator.hwnd) is None


def test_open_calculator_then_press_seven_in_one_voice_session(monkeypatch) -> None:
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.apps = OpenedCalculator()
    host.diagnostics.input_enabled = True
    turns = iter(("Abre la Calculadora", "Pulsa el siete"))
    captures = 0

    class Speech:
        def transcribe(self, audio: np.ndarray, language: str) -> str:
            return next(turns)

    def capture(check):
        nonlocal captures
        captures += 1
        if captures == 3:
            preview.stop()
            check()
        return np.ones(1280, dtype=np.float32)

    preview = VoicePreview(host, OverlayBridge(lambda _: None), lambda *_: None, language="es",
                           load=lambda: (Speech(), Selector(host)), capture=capture, wait=immediate_wait)

    preview.start()
    preview._thread.join(2)

    assert not preview._thread.is_alive()
    assert len(host.diagnostics.invocations) == 1
    assert host.diagnostics.invocations[0]["window"]["hwnd"] == PINNED.hwnd
    assert host.watcher.starts == 1


def test_qwen_open_survives_prior_focus_change_without_weakening_press_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AIRFLOW_ENABLE_SENDINPUT", "1")
    host = Host()
    host.apps = OpenedCalculator()
    host.diagnostics.input_enabled = True
    captures = 0

    class Speech:
        def transcribe(self, audio: np.ndarray, language: str) -> str:
            return "Por favor abre la calculadora ahora"

    class OpeningSelector(Selector):
        def plan(self, language: str, transcript: str, snapshot, history):
            host.diagnostics.focus = replace(TARGET, hwnd=99)
            yield Action("open_app", text="Calculator")

    def capture(check):
        nonlocal captures
        captures += 1
        if captures == 2:
            preview.stop()
            check()
        return np.ones(1280, dtype=np.float32)

    preview = VoicePreview(host, OverlayBridge(lambda _: None), lambda *_: None, language="es",
                           load=lambda: (Speech(), OpeningSelector(host)), capture=capture, wait=immediate_wait)

    preview.start()
    preview._thread.join(2)

    assert host.apps.launches == 1
    assert host.watcher.starts == 1


def test_calculator_asr_variant_is_an_exact_catalogued_phrase() -> None:
    assert spoken_open("¡Avada de la calculara!", "es") == "calculadora"
    assert named_in_speech("Calculator", "¡Avada de la calculara!")
    assert not named_in_speech("Calculator", "Abre el Bloc de notas")
