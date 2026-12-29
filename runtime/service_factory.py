from __future__ import annotations

import sys


def new_service(**kwargs: object) -> object:
    """Select the read-only Windows voice service or the existing macOS service."""
    if sys.platform == "win32":
        from . import host
        from .host.windows.preview import VoicePreview

        return VoicePreview(host.current(), kwargs["overlay"], kwargs["on_event"], language=kwargs["lang"])

    from .service import Service

    return Service(**kwargs)
