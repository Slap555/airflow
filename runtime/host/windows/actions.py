from __future__ import annotations

import os

from .diagnostics import WindowsDiagnostics
from .preview_screen import PreviewReader, PreviewScreen


class WindowsActions:
    def __init__(self, diagnostics: WindowsDiagnostics, reader: PreviewReader) -> None:
        self._diagnostics = diagnostics
        self._reader = reader
        self._opted_in = os.environ.get("AIRFLOW_ENABLE_SENDINPUT") == "1"

    def is_enabled(self) -> bool:
        """Require the explicit environment flag and a native input build."""
        return self._opted_in and self._diagnostics.is_input_enabled_in_dll()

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
