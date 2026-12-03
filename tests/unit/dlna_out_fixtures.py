"""DLNA Out responses in the shape a WiiM Pro Plus (firmware Linkplay.4.8.833841) sends them.

Ids and names are fake: the ids are locally made-up numeric strings.
"""

from __future__ import annotations

from typing import Any

FAKE_ID_RECEIVER = "900000001"
FAKE_ID_TV = "900000002"
FAKE_ID_PC = "900000003"


def output(renderer_id: str, name: str, *, selected: bool = False, volume: int = 30) -> dict[str, Any]:
    """One entry of ``outputs`` as the speaker sends it (all fields)."""
    return {
        "id": renderer_id,
        "name": name,
        "type": "Upnp",
        "group_id": "",
        "device": "Default",
        "selected": selected,
        "has_password": False,
        "requires_auth": False,
        "needs_auth_key": False,
        "volume": volume,
    }


LIST_ONE: dict[str, Any] = {"outputs": [output(FAKE_ID_RECEIVER, "Living Room", selected=True)]}

# Receiver and PC both on: enabling a second renderer does not disable the first.
LIST_TWO_SELECTED: dict[str, Any] = {
    "outputs": [
        output(FAKE_ID_PC, "Office PC", selected=True, volume=100),
        output(FAKE_ID_RECEIVER, "Living Room", selected=True),
    ]
}

LIST_NONE_SELECTED: dict[str, Any] = {
    "outputs": [
        output(FAKE_ID_PC, "Office PC"),
        output(FAKE_ID_RECEIVER, "Living Room"),
        output(FAKE_ID_TV, "Bedroom TV"),
    ]
}

LIST_EMPTY: dict[str, Any] = {"outputs": []}

OK_REPLY: dict[str, Any] = {"code": 0}

ENDPOINT_LIST = "/httpapi.asp?command=audio_cast:get_speaker_list"
ENDPOINT_ENABLE = "/httpapi.asp?command=audio_cast:speaker_enable:"
ENDPOINT_DISABLE = "/httpapi.asp?command=audio_cast:speaker_disable:"

ENDPOINT_SERVICES = "/httpapi.asp?command=streamServicesCapability"
ENDPOINT_TOGGLE_ON = "/httpapi.asp?command=SetStreamServicesCapability:Active:AudioCast"
ENDPOINT_TOGGLE_OFF = "/httpapi.asp?command=SetStreamServicesCapability:Deactive:AudioCast"


def _services(audio_cast: dict[str, Any] | None) -> dict[str, Any]:
    """streamServicesCapability body (other services trimmed to two examples)."""
    services: list[dict[str, Any]] = [
        {"id": "Spotify", "version": "1.0", "configurable": True, "active": True},
        {"id": "Airplay", "version": "1.0", "configurable": False, "active": True},
    ]
    if audio_cast is not None:
        services.insert(1, {"id": "AudioCast", "version": "1.0", **audio_cast})
    return {"version": "1.6", "encrypt": "1.0", "streamServices": services}


# The DLNA Out toggle in the WiiM Home app is the "active" flag of the AudioCast entry.
SERVICES_ON: dict[str, Any] = _services({"configurable": True, "active": True})
SERVICES_OFF: dict[str, Any] = _services({"configurable": True, "active": False})
SERVICES_NO_AUDIOCAST: dict[str, Any] = _services(None)

# Commands the library must never send or mention (a unit test checks pywiim/, lowercase match):
# the speaker scan (Michael on wiim#333) and the transcode settings. They are documented, not
# modelled. The DLNA Out toggle was on this list until set_dlna_out_enabled() (ADR 026 section 8).
FORBIDDEN_DLNA_COMMANDS = (
    "scan_speaker",
    "speaker_set_transcode_profile",
    "speaker_set_transcode_buffer_time",
)

STATUS_EX_WIIM: dict[str, Any] = {
    "uuid": "TEST-UUID-0001",
    "DeviceName": "Test Pro Plus",
    "project": "WiiM_Pro_with_gc4a",
    "firmware": "Linkplay.4.8.833841",
}
