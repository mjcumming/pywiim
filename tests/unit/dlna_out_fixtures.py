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

# Never sent in v1 (Michael on wiim#333). A unit test fails if it appears under pywiim/.
FORBIDDEN_DLNA_COMMANDS = ("scan_speaker",)

STATUS_EX_WIIM: dict[str, Any] = {
    "uuid": "TEST-UUID-0001",
    "DeviceName": "Test Pro Plus",
    "project": "WiiM_Pro_with_gc4a",
    "firmware": "Linkplay.4.8.833841",
}
