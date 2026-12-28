from __future__ import annotations


class WindowsPermissions:
    def status(self, checks: dict | None = None) -> dict[str, bool | None]:
        """Report only verified capabilities; Windows permissions are not macOS TCC grants."""
        return {"accessibility": None, "input_monitoring": None, "microphone": None,
                "screen_recording": None, "automation": None}

    def request(self, name: str, askers: dict | None = None) -> None:
        """No Windows desktop permission can be granted by this incomplete adapter."""

    def settings_url(self, name: str) -> str:
        return "ms-settings:privacy-microphone" if name == "microphone" else ""
