from __future__ import annotations

from dataclasses import replace

import pytest

from runtime.host.windows.diagnostics import WindowsDiagnostics
from runtime.host.windows.geometry import Geometry, Rectangle
from runtime.host.windows.schema import FocusTarget
from tools.scripts.windows_dpi import (
    DisplayExpectation, plan_probes, verify_display, verify_probe, wait_for_cursor,
)
from tools.scripts.windows_input import check_read_refusal

TARGET = FocusTarget(1, 2, 3, (4,))


def geometry(scale: int, origin: int = 0) -> Geometry:
    monitor = Rectangle(origin, 0, origin + 1920, 1080)
    desktop = Rectangle(-1920, 0, 1920, 1080) if origin < 0 else monitor
    return Geometry(TARGET, 5, monitor, desktop,
                    Rectangle(origin + 100, 100, origin + 1000, 700), scale)


@pytest.mark.parametrize("scale", [125, 150])
def test_dpi_probes_map_to_actual_physical_coordinates_at_fractional_scales(scale: int) -> None:
    display = geometry(scale)
    verify_display(display, DisplayExpectation(scale, "primary"))
    first, second = plan_probes(display)

    assert abs(first.physical[0] - 400) <= 1
    assert abs(second.physical[0] - 700) <= 1
    assert abs(first.physical[1] - 400) <= 1
    assert first.logical != second.logical
    assert first.action == "move"
    assert second.action == "left_click"


def test_mixed_dpi_secondary_requires_and_preserves_negative_physical_origin() -> None:
    display = geometry(150, -1920)
    verify_display(display, DisplayExpectation(150, "negative-origin"))
    first, second = plan_probes(display)

    assert first.physical[0] < 0
    assert second.physical[0] < 0
    assert first.logical[0] > 0
    assert second.physical[0] - first.physical[0] >= 16


@pytest.mark.parametrize("expectation", [
    DisplayExpectation(150, "any"),
    DisplayExpectation(125, "secondary"),
    DisplayExpectation(125, "negative-origin"),
])
def test_mismatched_scale_or_monitor_refuses_before_pointer_delivery(expectation: DisplayExpectation) -> None:
    with pytest.raises(OSError):
        verify_display(geometry(125), expectation)


def test_small_control_has_no_safe_two_point_probe() -> None:
    display = replace(geometry(125), focus_physical=Rectangle(100, 100, 110, 110))
    with pytest.raises(OSError):
        plan_probes(display)


def test_independent_cursor_measurement_refuses_displacement_over_one_pixel() -> None:
    assert wait_for_cursor((-100, 300), lambda: (-99, 299), 0) == (-99, 299)
    with pytest.raises(OSError, match="physical cursor mismatch"):
        wait_for_cursor((-100, 300), lambda: (-98, 300), 0)


@pytest.mark.parametrize(("expected", "logical"), [
    ((320, 530), (256, 424)),
    ((320, 528), (213, 352)),
])
def test_independent_measurement_rejects_inverse_scale_regression(
    expected: tuple[int, int], logical: tuple[int, int],
) -> None:
    with pytest.raises(OSError, match="physical cursor mismatch"):
        wait_for_cursor(expected, lambda: logical, 0)


def test_verified_probe_reports_measured_position(capsys: pytest.CaptureFixture[str]) -> None:
    class Session:
        def mouse(self, display: Geometry, x: int, y: int, action: str) -> None:
            assert display == probe.geometry
            assert (x, y) == probe.logical
            assert action == probe.action

    probe, _ = plan_probes(geometry(150, -1920))
    verify_probe(Session(), probe, lambda: probe.physical)

    output = capsys.readouterr().out
    assert '"measured_physical"' in output
    assert '"maximum_error_pixels": 0' in output


def security(*, elevated: bool = True, integrity: int = 0x3000,
             caller_integrity: int = 0x2000, ui_access: bool = False) -> dict:
    return {
        "hwnd": 12,
        "caller": {"pid": 1, "elevated": False, "ui_access": False, "integrity_rid": caller_integrity},
        "target": {"pid": 2, "elevated": elevated, "ui_access": ui_access, "integrity_rid": integrity},
        "passes_token_check": not (elevated or ui_access or integrity >= 0x3000 or integrity > caller_integrity),
    }


class RestrictedTarget:
    def __init__(self, status: dict) -> None:
        self.status = status
        self.calls: list[str] = []
        self.read_allowed = False
        self.changed = False

    def call(self, operation: str, payload: dict[str, object]) -> object:
        assert payload == {}
        self.calls.append(operation)
        if operation == "security.foreground":
            if self.changed and len(self.calls) > 1:
                return {**self.status, "hwnd": 13}
            return self.status
        if self.read_allowed and operation == "screen.focused":
            return {"target": {"hwnd": 12, "focus_hwnd": 14, "pid": 2, "runtime_id": [4]},
                    "control_type": 50004}
        assert operation in ("screen.focused", "screen.tree", "screen.geometry")
        raise PermissionError("native security refusal")


def test_elevated_validation_requires_token_evidence_and_three_read_refusals(
    capsys: pytest.CaptureFixture[str],
) -> None:
    transport = RestrictedTarget(security())
    check_read_refusal(WindowsDiagnostics(transport), "elevated")

    assert transport.calls == ["security.foreground", "screen.focused", "screen.tree",
                               "screen.geometry", "security.foreground"]
    output = capsys.readouterr().out
    assert '"elevated": true' in output
    assert '"passes_token_check": false' in output
    assert "PASS: elevated geometry read refused" in output


@pytest.mark.parametrize("token", [
    security(elevated=False, integrity=0x2000, ui_access=True),
    security(elevated=False, integrity=0x3000),
    security(caller_integrity=0x1000),
])
def test_other_restrictions_are_not_misreported_as_verified_elevation(token: dict) -> None:
    transport = RestrictedTarget(token)
    with pytest.raises(OSError):
        check_read_refusal(WindowsDiagnostics(transport), "elevated")
    assert transport.calls == ["security.foreground"]


def test_elevation_validation_fails_if_a_real_read_is_accepted() -> None:
    transport = RestrictedTarget(security())
    transport.read_allowed = True
    with pytest.raises(OSError, match="was accepted"):
        check_read_refusal(WindowsDiagnostics(transport), "elevated")


def test_elevation_validation_rejects_a_changed_foreground() -> None:
    transport = RestrictedTarget(security())
    transport.changed = True
    with pytest.raises(OSError, match="foreground changed"):
        check_read_refusal(WindowsDiagnostics(transport), "elevated")
