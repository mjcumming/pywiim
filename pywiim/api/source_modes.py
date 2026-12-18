"""Playback mode mappings shared by HTTP and UPnP source parsing."""

from .constants import MODE_MAP as _BASE_MODE_MAP

# Extend the legacy mapping with hardware-confirmed input modes.
MODE_MAP: dict[str, str] = {
    **_BASE_MODE_MAP,
    "54": "phono",  # Audio Pro C20 PlayMode (pywiim#71)
}
