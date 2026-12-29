from __future__ import annotations

from typing import NoReturn

from ..base import Audio, Browser, Clipboard, Input, Pixels, ScreenReader, Secrets, Voice
from ..files import LocalFiles
from .actions import WindowsActions
from .launch import WindowsApps
from .bridge import Bridge, Transport
from .diagnostics import WindowsDiagnostics
from .guards import WindowsGuards
from .permissions import WindowsPermissions
from .preview_screen import PreviewReader

DESKTOP_UNAVAILABLE = (
    "Windows desktop execution is disabled until UI Automation, input and stop guards "
    "have passed the native readiness gate; see documentation/PORTING.md"
)


def refuse_desktop() -> NoReturn:
    raise PermissionError(DESKTOP_UNAVAILABLE)


class WindowsHost:
    def __init__(self, transport: Transport | None = None) -> None:
        self.transport = transport if transport is not None else Bridge()
        self.diagnostics = WindowsDiagnostics(self.transport)
        self.files = LocalFiles()
        self.guards = WindowsGuards(self.diagnostics)
        self.permissions = WindowsPermissions()
        self.preview_reader = PreviewReader(self.diagnostics)
        self.actions = WindowsActions(self.diagnostics, self.preview_reader)
        self._apps = WindowsApps(self.diagnostics)

    def native_version(self) -> int | None:
        """Read the bridge version, not its desktop readiness."""
        return self.diagnostics.native_version()

    @property
    def screen(self) -> ScreenReader:
        refuse_desktop()

    @property
    def input(self) -> Input:
        refuse_desktop()

    @property
    def apps(self) -> WindowsApps:
        return self._apps

    @property
    def browser(self) -> Browser:
        refuse_desktop()

    @property
    def pixels(self) -> Pixels:
        refuse_desktop()

    @property
    def clipboard(self) -> Clipboard:
        refuse_desktop()

    @property
    def secrets(self) -> Secrets:
        refuse_desktop()

    @property
    def audio(self) -> Audio:
        refuse_desktop()

    @property
    def voice(self) -> Voice:
        refuse_desktop()
