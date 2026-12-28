from __future__ import annotations

from typing import NoReturn

from ..base import Apps, Audio, Browser, Clipboard, Input, Pixels, ScreenReader, Secrets, Voice
from ..files import LocalFiles
from .bridge import Bridge, Transport
from .guards import WindowsGuards
from .permissions import WindowsPermissions

DESKTOP_UNAVAILABLE = (
    "Windows desktop execution is disabled until UI Automation, input and stop guards "
    "have passed the native readiness gate; see documentation/PORTING.md"
)


def refuse_desktop() -> NoReturn:
    raise PermissionError(DESKTOP_UNAVAILABLE)


class WindowsHost:
    def __init__(self, transport: Transport | None = None) -> None:
        self.transport = transport if transport is not None else Bridge()
        self.files = LocalFiles()
        self.guards = WindowsGuards()
        self.permissions = WindowsPermissions()

    def native_version(self) -> int | None:
        """Read the bridge version, not its desktop readiness."""
        try:
            result = self.transport.call("system.version", {})
        except OSError:
            return None
        return result if type(result) is int and result == 1 else None

    @property
    def screen(self) -> ScreenReader:
        refuse_desktop()

    @property
    def input(self) -> Input:
        refuse_desktop()

    @property
    def apps(self) -> Apps:
        refuse_desktop()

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
