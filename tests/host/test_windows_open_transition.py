from runtime.host.windows.pinned import PinnedWindow
from runtime.host.windows.preview import VoicePreview
from runtime.overlaybridge import OverlayBridge
from tests.support.windows_preview import Host, PINNED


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
