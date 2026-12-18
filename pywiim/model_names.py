"""Helpers for LinkPlay/WiiM raw model identifiers."""

from __future__ import annotations

import re

__all__ = [
    "is_known_wiim_model",
    "is_wiim_ultra",
    "is_wiim_display_model",
    "is_wiim_12v_trigger_model",
    "model_from_device_id",
    "to_friendly_model_name",
]

# Raw `project` aliases seen on WiiM firmware variants.
# Keep this list conservative and add entries when confirmed by real devices.
_WIIM_MODEL_ALIASES: frozenset[str] = frozenset(
    {
        "wiim_mini",
        "wiim_pro",
        "wiim_pro_plus",
        "wiim_amp",
        "wiim_amp_pro",
        "wiim_ultra",
        "wiim_pro_with_gc4a",
        "wiim_amp_4layer",
        "muzo_mini",
    }
)

# First 8 hex characters of the UPnP UDN or getStatusEx uuid. Linkplay's SDK
# (wiimDeviceType) uses the same slice. Several ids share one product name
# (MFi and no-MFi). Used only when the project string does not already name a model.
_DEVICE_ID_MODELS: dict[str, str] = {
    "FF970016": "WiiM Mini",
    "FF98F09C": "WiiM Pro",
    "FF98F3C7": "WiiM Pro",
    "FF98FCDE": "WiiM Pro Plus",
    "FF98F0BC": "WiiM Pro Plus",
    "FF98F359": "WiiM Amp",
    "FF98FC04": "WiiM Amp",
    "FF98F2F7": "WiiM Amp",
    "FF49BC43": "WiiM Amp",
    "FF98FC37": "WiiM Amp Pro",
    "FF98F9ED": "WiiM Amp Ultra",
    "FF98F56B": "WiiM CI MOD A80",
    "FF98FB4F": "WiiM CI MOD S",
    "FF98F7F4": "WiiM Ultra",
}


def model_from_device_id(device_id: str | None) -> str | None:
    """Return the product name for a UDN or uuid prefix, if the prefix is known."""
    if not device_id:
        return None
    compact = device_id.strip()
    if compact.lower().startswith("uuid:"):
        compact = compact[5:]
    compact = compact.replace("-", "").upper()
    if len(compact) < 8:
        return None
    return _DEVICE_ID_MODELS.get(compact[:8])


_FRIENDLY_MODEL_MAP: dict[str, str] = {
    "muzo_mini": "WiiM Mini",
    "wiim_mini": "WiiM Mini",
    "wiim_pro": "WiiM Pro",
    "wiim_pro_plus": "WiiM Pro Plus",
    "wiim_pro_with_gc4a": "WiiM Pro",
    "wiim_amp": "WiiM Amp",
    "wiim_amp_4layer": "WiiM Amp",
    "wiim_amp_pro": "WiiM Amp Pro",
    "wiim_ultra": "WiiM Ultra",
    "up2stream": "Arylic Up2Stream",
    "s10+": "Arylic S10+",
    "s10_plus": "Arylic S10+",
    "addon_c10": "Audio Pro Addon C10",
    "a10": "Audio Pro A10",
    "a15": "Audio Pro A15",
    "a28": "Audio Pro A28",
    "c10": "Audio Pro C10",
    "c20": "Audio Pro C20",
    "c20_speaker": "Audio Pro C20",
    "edifier_ms50a": "Edifier MS50A",
}


def _normalize_model_key(model: str | None) -> str:
    """Normalize raw model string for matching."""
    if not model:
        return ""
    key = model.strip().lower()
    key = re.sub(r"[\s\-]+", "_", key)
    key = re.sub(r"_+", "_", key)
    return key


def is_known_wiim_model(model: str | None) -> bool:
    """Return True if model string matches known WiiM raw identifiers."""
    key = _normalize_model_key(model)
    if not key:
        return False
    return key in _WIIM_MODEL_ALIASES or key.startswith("wiim_") or key == "wiimu"


def is_wiim_ultra(model: str | None) -> bool:
    """Return True if model is a WiiM Ultra-family device."""
    key = _normalize_model_key(model)
    if not key:
        return False
    return key == "wiim_ultra" or (key.startswith("wiim_") and "ultra" in key)


def is_wiim_display_model(model: str | None) -> bool:
    """Return True if this model has an LCD (``setLightOperationBrightConfig``).

    Ultra-family devices and WiiM Sound. Sound Lite has no screen.
    """
    if is_wiim_ultra(model):
        return True
    key = _normalize_model_key(model)
    return key.startswith("wiim_sound") and "lite" not in key


# Models known to ship a 12V trigger output (hardware). Do not infer from HTTP at connect:
# some stacks answer getTriggeroutStatus or accept setTriggeroutStatus without real hardware.
_WIIM_12V_TRIGGER_EXACT: frozenset[str] = frozenset(
    {
        "wiim_ultra",
        "wiim_pro",
        "wiim_pro_plus",
        "wiim_pro_with_gc4a",
    }
)


def is_wiim_12v_trigger_model(model: str | None) -> bool:
    """Return True if this WiiM model is expected to have 12V trigger hardware.

    Ultra, Pro, and Pro Plus lines ship the jack. We avoid runtime probing so we
    never toggle trigger output during capability detection or verification.
    """
    key = _normalize_model_key(model)
    if not key:
        return False
    if key in _WIIM_12V_TRIGGER_EXACT:
        return True
    if key.startswith("wiim_") and "ultra" in key:
        return True
    if key.startswith("wiim_") and "pro_plus" in key:
        return True
    return False


def to_friendly_model_name(model: str | None, device_id: str | None = None) -> str | None:
    """Convert raw project model to branding-friendly name when known.

    ``device_id`` is the UPnP UDN or getStatusEx uuid. Its product prefix is
    used when the project string does not already name a model.
    """
    key = _normalize_model_key(model)
    if not key:
        return model_from_device_id(device_id)

    friendly = _FRIENDLY_MODEL_MAP.get(key)
    if friendly:
        return friendly

    # Heuristic fallback for unseen WiiM raw project variants.
    if key.startswith("wiim_"):
        if "pro_plus" in key:
            return "WiiM Pro Plus"
        if "amp_pro" in key:
            return "WiiM Amp Pro"
        if "amp" in key and "ultra" in key:
            return "WiiM Amp Ultra"
        if "ultra" in key:
            return "WiiM Ultra"
        if "ci_mod_a80" in key or "ci_mode_a80" in key:
            return "WiiM CI MOD A80"
        if "ci_mod_s" in key or "ci_mode_s" in key:
            return "WiiM CI MOD S"
        if "amp" in key:
            return "WiiM Amp"
        if "mini" in key:
            return "WiiM Mini"
        if "pro" in key:
            return "WiiM Pro"
        return model_from_device_id(device_id) or model

    # Known Arylic model families used in vendor detection.
    if "up2stream" in key:
        return "Arylic Up2Stream"
    if "s10+" in key or "s10_plus" in key or "s10plus" in key:
        return "Arylic S10+"
    if "arylic" in key:
        return "Arylic"

    # Known Audio Pro model families used in vendor detection.
    if "addon" in key and "c10" in key:
        return "Audio Pro Addon C10"
    if key in {"a10", "a15", "a28", "c10"}:
        return f"Audio Pro {key.upper()}"
    if "audio_pro" in key or "audio pro" in key:
        return "Audio Pro"

    return model_from_device_id(device_id) or model
