import numpy as np

from runtime.host.windows.pinned import PinnedWindow
from runtime.host.windows.preview import VoicePreview
from runtime.host.windows.window import WindowRef, foreground_match
from runtime.overlaybridge import OverlayBridge
from tests.support.windows_preview import Host, PINNED, Selector, immediate_wait


class OpenedCalculator:
    def resolve(self, name: str) -> tuple[str, str]:
        return ("C:/Windows/System32/calc.exe", "exact")

    def open(self, name: str, transcript: str, check) -> PinnedWindow:
        check()
        return PINNED


def test_calculator_window_settles_after_transient_uia_failure_and_session_remains_active() -> None:
    host = Host()
    host.apps = OpenedCalculator()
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

    preview._open_app("Calculadora", "Abre la Calculadora", None)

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
