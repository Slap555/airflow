from pathlib import Path

import pytest

from runtime.host.windows.catalog import AppSpec, known_apps, named_in_speech, spoken_open
from runtime.host.windows.launch import WindowsApps
from runtime.host.windows.pinned import PinnedWindow, parse_pinned
from runtime.host.windows.window import WindowRef


class Finder:
    def __init__(self, window: WindowRef) -> None:
        self.window = window

    def locate(self, spec: AppSpec, check) -> WindowRef:
        check()
        return self.window


class Pin:
    def __init__(self, window: PinnedWindow) -> None:
        self.window = window
        self.unpinned = False

    def pin_window(self, hwnd: int, frame_pid: int) -> PinnedWindow:
        return self.window

    def unpin_window(self) -> None:
        self.unpinned = True


def test_known_alias_launches_one_fixed_executable_and_pins_the_same_window(tmp_path: Path) -> None:
    executable = tmp_path / "calc.exe"
    executable.touch()
    spec = AppSpec("calculator", executable, tmp_path / "ApplicationFrameHost.exe",
                   tmp_path / "WindowsApps", "ApplicationFrameWindow", hosted_package="Microsoft.WindowsCalculator")
    pin = Pin(PinnedWindow(10, 11, (42, 10)))
    launches: list[Path] = []
    apps = WindowsApps(pin, installed={"calculator": spec}, finder=Finder(WindowRef(10, 11)),
                       launch=launches.append)

    window = apps.open("Calculadora", "Abre la calculadora")

    assert launches == [executable]
    assert window == pin.window
    assert apps.resolve("calculadora") == (str(executable), "exact")
    assert apps.resolve("Calculadora.exe") is None


def test_unnamed_or_unlisted_app_never_launches(tmp_path: Path) -> None:
    executable = tmp_path / "calc.exe"
    executable.touch()
    spec = AppSpec("calculator", executable, executable, tmp_path / "WindowsApps")
    launches: list[Path] = []
    apps = WindowsApps(Pin(PinnedWindow(10, 11, (42, 10))), installed={"calculator": spec},
                       finder=Finder(WindowRef(10, 11)), launch=launches.append)

    with pytest.raises(PermissionError):
        apps.open("Calculadora", "Abre el calendario")
    with pytest.raises(PermissionError):
        apps.open("cmd", "Abre cmd")

    assert apps.launch(str(tmp_path / "cmd.exe")) is False
    assert launches == []
    assert named_in_speech("calculadora", "Abre la calculadora")
    assert not named_in_speech("calculadora", "Abre la calculadoramente")


def test_model_english_alias_requires_the_same_app_to_be_spoken_in_spanish(tmp_path: Path) -> None:
    executable = tmp_path / "calc.exe"
    executable.touch()
    spec = AppSpec("calculator", executable, executable, tmp_path / "WindowsApps")
    launches: list[Path] = []
    apps = WindowsApps(Pin(PinnedWindow(10, 11, (42, 10))), installed={"calculator": spec},
                       finder=Finder(WindowRef(10, 11)), launch=launches.append)

    apps.open("Calculator", "Por favor abre la calculadora ahora")

    assert launches == [executable]
    with pytest.raises(PermissionError):
        apps.open("Calculator", "Abre el Bloc de notas")
    assert launches == [executable]


def test_changed_window_after_native_pin_is_rejected(tmp_path: Path) -> None:
    executable = tmp_path / "notepad.exe"
    executable.touch()
    pin = Pin(PinnedWindow(20, 11, (42, 10)))
    apps = WindowsApps(pin, installed={"notepad": AppSpec("notepad", executable, executable, tmp_path)},
                       finder=Finder(WindowRef(10, 11)), launch=lambda _: None)

    with pytest.raises(OSError, match="changed"):
        apps.open("Notepad", "Open Notepad")

    assert pin.unpinned


def test_cancelled_launch_does_not_start_an_application(tmp_path: Path) -> None:
    executable = tmp_path / "notepad.exe"
    executable.touch()
    launches: list[Path] = []
    apps = WindowsApps(Pin(PinnedWindow(10, 11, (42, 10))),
                       installed={"notepad": AppSpec("notepad", executable, executable, tmp_path)},
                       finder=Finder(WindowRef(10, 11)), launch=launches.append)

    def stop() -> None:
        raise InterruptedError("double Escape")

    with pytest.raises(InterruptedError):
        apps.open("Notepad", "Open Notepad", stop)

    assert launches == []


def test_stop_after_native_pin_releases_the_pinned_window(tmp_path: Path) -> None:
    executable = tmp_path / "notepad.exe"
    executable.touch()
    pin = Pin(PinnedWindow(10, 11, (42, 10)))
    apps = WindowsApps(pin, installed={"notepad": AppSpec("notepad", executable, executable, tmp_path)},
                       finder=Finder(WindowRef(10, 11)), launch=lambda _: None)
    checks = 0

    def stop_after_pin() -> None:
        nonlocal checks
        checks += 1
        if checks == 4:
            raise InterruptedError("double Escape")

    with pytest.raises(InterruptedError):
        apps.open("Notepad", "Open Notepad", stop_after_pin)

    assert pin.unpinned


def test_packaged_app_requires_a_known_package_and_exact_executable(tmp_path: Path) -> None:
    packages = tmp_path / "WindowsApps"
    frame = tmp_path / "ApplicationFrameHost.exe"
    spec = AppSpec("calculator", tmp_path / "calc.exe", frame, packages,
                   "ApplicationFrameWindow", hosted_package="Microsoft.WindowsCalculator")
    calculator = packages / "Microsoft.WindowsCalculator_123" / "CalculatorApp.exe"
    unrelated = packages / "Microsoft.Other_123" / "CalculatorApp.exe"

    assert spec.accepts(frame, "ApplicationFrameWindow", calculator)
    assert not spec.accepts(frame, "ApplicationFrameWindow", unrelated)
    assert not spec.accepts(frame, "ApplicationFrameWindow", calculator.with_name("other.exe"))
    assert not spec.accepts(frame, "OtherClass", calculator)
    assert not spec.accepts(frame, "ApplicationFrameWindow", None)


def test_calculator_catalog_accepts_only_its_verified_packaged_window(tmp_path: Path) -> None:
    spec = known_apps(tmp_path, tmp_path, tmp_path / "Program Files", tmp_path / "Program Files (x86)")[
        "calculator"]
    calculator = spec.windows_apps / "Microsoft.WindowsCalculator_123" / "CalculatorApp.exe"
    unrelated = spec.windows_apps / "Microsoft.Other_123" / "CalculatorApp.exe"

    assert spec.accepts(calculator, "WinUIDesktopWin32WindowClass", None)
    assert spec.accepts(spec.window_image, "ApplicationFrameWindow", calculator)
    assert not spec.accepts(unrelated, "WinUIDesktopWin32WindowClass", None)
    assert not spec.accepts(spec.window_image, "OtherClass", calculator)
    assert not spec.accepts(calculator, "WinUIDesktopWin32WindowClass", unrelated)


def test_pinned_reply_refuses_missing_or_malformed_identity() -> None:
    assert parse_pinned({"hwnd": 10, "frame_pid": 11, "root_runtime_id": [42, 10]}) == PinnedWindow(
        10, 11, (42, 10))

    with pytest.raises(OSError):
        parse_pinned({"hwnd": 10, "frame_pid": 11, "root_runtime_id": []})
    with pytest.raises(OSError):
        parse_pinned({"hwnd": 10, "frame_pid": 11, "root_runtime_id": [42], "extra": 1})


def test_spoken_open_routes_only_complete_requests_in_each_language() -> None:
    assert spoken_open("Abre la Calculadora.", "es") == "calculadora"
    assert spoken_open("Open Notepad!", "en") == "notepad"
    assert spoken_open("Open calculator and send a message", "en") is None
    assert spoken_open("Run cmd", "en") is None
    assert named_in_speech("calculadora", "Abre la Calculadora.")
    assert spoken_open("Abre la Calculadora", "en") == "calculadora"
    assert spoken_open("Abre el Bloc de notas", "es") == "bloc de notas"
    assert spoken_open("Abre Edge", "es") == "edge"
    assert spoken_open("Abre el Explorador", "es") == "explorador"
