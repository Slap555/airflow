from __future__ import annotations

from dataclasses import dataclass

from runtime.snapshot import Element, Snapshot

from .diagnostics import WindowsDiagnostics
from .geometry import Geometry
from .pinned import PinnedWindow
from .schema import FocusTarget
from .tree import ForegroundTree, TreeNode

# UI Automation control-type IDs, mapped to the selector's existing AX vocabulary.
CONTROL_TYPES = {
    50000: ("AXButton", "button"),
    50002: ("AXCheckBox", "checkbox"),
    50003: ("AXPopUpButton", "popup"),
    50005: ("AXLink", "link"),
    50007: ("AXRow", "row"),
    50011: ("AXMenuItem", "menuitem"),
    50013: ("AXRadioButton", "radio"),
    50019: ("AXRadioButton", "tab"),
    50024: ("AXRow", "row"),
    50029: ("AXCell", "cell"),
}

Frame = tuple[float, float, float, float]


@dataclass(frozen=True)
class PreviewScreen:
    tree: ForegroundTree
    geometry: Geometry
    snapshot: Snapshot


def _logical_frame(bounds: tuple[int, int, int, int], geometry: Geometry) -> Frame | None:
    left, top, right, bottom = bounds
    monitor = geometry.monitor_physical
    if not (monitor.left <= left < right <= monitor.right and monitor.top <= top < bottom <= monitor.bottom):
        return None

    scale = geometry.scale_percent / 100
    return ((left - monitor.left) / scale, (top - monitor.top) / scale,
            (right - left) / scale, (bottom - top) / scale)


def _element(index: int, node: TreeNode, geometry: Geometry) -> Element | None:
    kind = CONTROL_TYPES.get(node.control_type)
    if kind is None or not node.name or not node.enabled or node.offscreen or node.bounds_physical is None:
        return None

    frame = _logical_frame(node.bounds_physical, geometry)
    if frame is None:
        return None

    return Element(index + 1, *kind, node.name, frame=list(frame),
                   focused=node.runtime_id == geometry.target.runtime_id)


def project_screen(tree: ForegroundTree, geometry: Geometry) -> PreviewScreen:
    """Build a local, read-only snapshot on the validated single display."""
    monitor = geometry.monitor_physical
    if tree.target != geometry.target or monitor != geometry.virtual_physical or (monitor.left, monitor.top) != (0, 0):
        raise PermissionError("voice preview requires a stable foreground on one display")

    elements = [element for index, node in enumerate(tree.nodes)
                if (element := _element(index, node, geometry)) is not None]
    return PreviewScreen(tree, geometry, Snapshot(app={"name": "Windows", "pid": tree.target.pid}, elements=elements))


class PreviewReader:
    def __init__(self, diagnostics: WindowsDiagnostics) -> None:
        self.diagnostics = diagnostics
        self.pinned: PinnedWindow | None = None

    def adopt(self, window: PinnedWindow) -> None:
        """Use only the window whose root identity the native worker still confirms."""
        tree = self.diagnostics.read_pinned_tree()
        if tree.target.hwnd != window.hwnd or tree.nodes[0].runtime_id != window.root_runtime_id:
            self.diagnostics.unpin_window()
            raise OSError("pinned UI Automation root changed")
        self.pinned = window

    def unpin(self) -> None:
        """Drop both local and native target identity when the voice session ends."""
        if self.pinned is None:
            return
        self.pinned = None
        self.diagnostics.unpin_window()

    def abandon(self) -> None:
        """Release a native pin even if adoption never completed."""
        if self.pinned is not None:
            self.unpin()
        else:
            self.diagnostics.unpin_window()

    def pin_button(self, screen: PreviewScreen, element_id: int) -> tuple[PreviewScreen, int] | None:
        """Prefer guarded InvokePattern for a freshly rechecked foreground UIA button."""
        if self.pinned is not None:
            return screen, element_id
        node = screen.tree.nodes[element_id - 1]
        try:
            self.confirm(screen, element_id)
            security = self.diagnostics.read_security()
            if (security.hwnd != screen.tree.target.hwnd or not security.passes_token_check
                    or security.target.is_restricted()):
                return None
            window = self.diagnostics.pin_window(security.hwnd, security.target.pid)
            self.adopt(window)
            pinned_screen = self.capture()
            matches = [index + 1 for index, candidate in enumerate(pinned_screen.tree.nodes)
                       if candidate.runtime_id == node.runtime_id and
                       candidate.bounds_physical == node.bounds_physical and
                       candidate.control_type == node.control_type and pinned_screen.snapshot.get(index + 1)]
            if len(matches) == 1 and pinned_screen.snapshot.get(matches[0]).frame == screen.snapshot.get(element_id).frame:
                return pinned_screen, matches[0]
        except (OSError, PermissionError):
            pass
        self.abandon()
        return None

    def capture(self) -> PreviewScreen:
        """Read the redacted tree and geometry, checking the foreground again."""
        if self.pinned is not None and self.diagnostics.read_security().hwnd != self.pinned.hwnd:
            self.unpin()
        if self.pinned is not None:
            tree = self.diagnostics.read_pinned_tree()
            geometry = self.diagnostics.read_pinned_geometry()
            self.require_focus(tree.target)
            if tree.nodes[0].runtime_id != self.pinned.root_runtime_id:
                raise PermissionError("pinned UI Automation root changed")
            return project_screen(tree, geometry)

        tree = self.diagnostics.read_tree()
        geometry = self.diagnostics.read_geometry()
        self.require_focus(tree.target)
        return project_screen(tree, geometry)

    def require_focus(self, target: FocusTarget) -> None:
        """Refuse a changed, elevated, password or unreadable foreground."""
        if self.pinned is not None:
            current = self.diagnostics.read_pinned_geometry().target
            if current != target or current.hwnd != self.pinned.hwnd:
                raise PermissionError("voice preview pinned window changed")
            return

        if self.diagnostics.read_focused().target != target:
            raise PermissionError("voice preview foreground changed")

    def confirm(self, screen: PreviewScreen, element_id: int) -> Frame:
        """Re-read the target identity, bounds and DPI before showing the ring."""
        element = screen.snapshot.get(element_id)
        if element is None or element.frame is None:
            raise PermissionError("voice preview target was not shown")

        node = screen.tree.nodes[element_id - 1]
        current = self.capture()
        if current.geometry != screen.geometry or node not in current.tree.nodes:
            raise PermissionError("voice preview target changed")

        return tuple(element.frame)

    def confirm_window(self, screen: PreviewScreen) -> None:
        """Require unchanged native root, geometry and verified window before pixels leave memory."""
        current = self.capture()
        if (current.tree.target != screen.tree.target or current.tree.nodes[0] != screen.tree.nodes[0]
                or current.geometry != screen.geometry or current.tree.redacted_subtrees):
            raise PermissionError("visual target changed")
