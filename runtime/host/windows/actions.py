from __future__ import annotations

import os

from .diagnostics import WindowsDiagnostics
from .fastscroll import ScrollDecision
from .preview_screen import PreviewReader, PreviewScreen
from .schema import FocusTarget
from .tars import VisualDecision


class WindowsActions:
    def __init__(self, diagnostics: WindowsDiagnostics, reader: PreviewReader) -> None:
        self._diagnostics = diagnostics
        self._reader = reader
        self._opted_in = os.environ.get("AIRFLOW_ENABLE_SENDINPUT") == "1"

    def is_enabled(self) -> bool:
        """Require the explicit environment flag and a native input build."""
        return self._opted_in and self._diagnostics.is_input_enabled_in_dll()

    def type_text(self, target: FocusTarget, text: str, generation: int | None) -> None:
        """Deliver a bounded utterance only through the guarded native action path."""
        if not self.is_enabled() or generation is None or not text or len(text) > 256:
            raise PermissionError("native dictation is not armed")

        self._diagnostics.type_target({
            "generation": generation,
            "target": {"hwnd": target.hwnd, "pid": target.pid, "focus_hwnd": target.focus_hwnd,
                       "runtime_id": list(target.runtime_id)},
            "text": text,
        })

    def click(self, screen: PreviewScreen, element_id: int, generation: int | None) -> None:
        """Recheck the selected button before asking native code to recheck and click."""
        if not self.is_enabled() or generation is None:
            raise PermissionError("native click is not armed")

        self._reader.confirm(screen, element_id)
        element = screen.snapshot.get(element_id)
        node = screen.tree.nodes[element_id - 1]
        if element is None or element.kind != "button" or node.bounds_physical is None:
            raise PermissionError("the verified button is unavailable")

        focus = screen.tree.target
        self._diagnostics.click_target({
            "generation": generation,
            "focus": {"hwnd": focus.hwnd, "pid": focus.pid,
                      "focus_hwnd": focus.focus_hwnd, "runtime_id": list(focus.runtime_id)},
            "runtime_id": list(node.runtime_id),
            "bounds_physical": {
                "left": node.bounds_physical[0], "top": node.bounds_physical[1],
                "right": node.bounds_physical[2], "bottom": node.bounds_physical[3],
            },
        })

    def click_visual(self, screen: PreviewScreen, decision: VisualDecision, generation: int | None) -> None:
        """Send a bounded point for independent native window and token revalidation."""
        self._diagnostics.click_visual(self._visual_target(screen, decision.point, generation))

    def scroll_visual(self, screen: PreviewScreen, decision: ScrollDecision, generation: int | None) -> None:
        """Send one local wheel step through the guarded native worker."""
        if decision.delta not in (-120, 120):
            raise PermissionError("invalid visual scroll")

        self._diagnostics.scroll_visual({
            "target": self._visual_target(screen, decision.point, generation), "delta": decision.delta,
        })

    def _visual_target(self, screen: PreviewScreen, point: tuple[int, int],
                       generation: int | None) -> dict[str, object]:
        if not self.is_enabled() or generation is None:
            raise PermissionError("native visual input is not armed")
        self._reader.confirm_window(screen)
        security = self._diagnostics.read_security()
        if security.hwnd != screen.tree.target.hwnd or not security.passes_token_check or security.target.is_restricted():
            raise PermissionError("visual window security changed")
        root = screen.tree.nodes[0]
        bounds = root.bounds_physical
        if bounds is None or screen.tree.redacted_subtrees or not (
            bounds[0] <= point[0] < bounds[2] and bounds[1] <= point[1] < bounds[3]
        ):
            raise PermissionError("visual point is not in a verified window")
        return {
            "generation": generation,
            "hwnd": screen.tree.target.hwnd,
            "frame_pid": security.target.pid,
            "root_runtime_id": list(root.runtime_id),
            "window_bounds": dict(zip(("left", "top", "right", "bottom"), bounds)),
            "x": point[0], "y": point[1],
        }

    def invoke(self, screen: PreviewScreen, element_id: int, generation: int | None) -> None:
        """Recheck one pinned button before the native MTA worker invokes it."""
        window = self._reader.pinned
        if not self.is_enabled() or generation is None or window is None:
            raise PermissionError("background invocation is not armed")

        self._reader.confirm(screen, element_id)
        element = screen.snapshot.get(element_id)
        node = screen.tree.nodes[element_id - 1]
        if element is None or element.kind != "button" or node.bounds_physical is None:
            raise PermissionError("the verified button is unavailable")
        if screen.tree.target.hwnd != window.hwnd or screen.tree.nodes[0].runtime_id != window.root_runtime_id:
            raise PermissionError("pinned window changed")

        self._diagnostics.invoke_target({
            "generation": generation,
            "window": {"hwnd": window.hwnd, "frame_pid": window.frame_pid,
                       "root_runtime_id": list(window.root_runtime_id)},
            "runtime_id": list(node.runtime_id),
            "bounds_physical": {
                "left": node.bounds_physical[0], "top": node.bounds_physical[1],
                "right": node.bounds_physical[2], "bottom": node.bounds_physical[3],
            },
        })
