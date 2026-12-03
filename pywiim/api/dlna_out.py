"""DLNA Out (audio cast to DLNA renderers) API.

Lists the renderers the speaker can cast to and turns each one on or off. Verified on a WiiM Pro
Plus (firmware Linkplay.4.8.833841); other models and firmware are not tested.

Facts (see ADR 026):
- Every command needs the ``audio_cast:`` prefix; ``get_speaker_list`` without it is ``unknown
  command``.
- ``audio_cast:get_speaker_list`` returns ``{"outputs": [{"id", "name", "type", "selected", ...}]}``.
  Several renderers can be ``selected`` at once. Renderers come and go (a TV is listed only while
  it is on).
- ``audio_cast:speaker_enable:<id>`` and ``audio_cast:speaker_disable:<id>`` answer ``{"code":0}``.
  Only that reply counts as success; plain text such as ``unknown command`` or ``Failed`` never does.
- The "Enable DLNA Out" toggle of the WiiM Home app is the ``active`` flag of the ``AudioCast`` entry in
  ``streamServicesCapability``, set with ``SetStreamServicesCapability:Active:AudioCast`` /
  ``…:Deactive:AudioCast`` (plain ``OK``). While it is off, the list and both writes
  answer plain ``Failed``; so does the list for about 2 seconds after the toggle is turned on.

The speaker scan, the transcode settings and the renderer volume are deliberately not modelled.
Renderer ids are masked in diagnostics and in error text.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any, Literal

from ..exceptions import WiiMError, WiiMRequestError
from .constants import (
    API_ENDPOINT_AUDIO_CAST_SERVICE_OFF,
    API_ENDPOINT_AUDIO_CAST_SERVICE_ON,
    API_ENDPOINT_AUDIO_CAST_SPEAKER_DISABLE,
    API_ENDPOINT_AUDIO_CAST_SPEAKER_ENABLE,
    API_ENDPOINT_AUDIO_CAST_SPEAKER_LIST,
    API_ENDPOINT_STREAM_SERVICES_CAPABILITY,
)

_LOGGER = logging.getLogger(__name__)

# The id is pasted into the command, so it may not contain ':', '/', '?', '&' or whitespace.
_RENDERER_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_ID_IN_COMMAND_RE = re.compile(r"(speaker_(?:enable|disable):)[^\s'\"&]+")
_MAX_REPLY_TEXT = 80
_AUDIO_CAST_SERVICE_ID = "AudioCast"
TURNED_OFF_MESSAGE = "DLNA Out is turned off"


@dataclass(frozen=True)
class DlnaRenderer:
    """One DLNA renderer from ``audio_cast:get_speaker_list``.

    Attributes:
        id: Identifies the renderer in the current list (a numeric string on the tested firmware).
            Use the id from the latest list for enable/disable. The speaker can assign a new id and
            then rejects the old one with ``{"code": -1}``, so do not persist it. Masked in
            diagnostics.
        name: Display label, for example ``"Living Room"``. The user can change it on the
            renderer and the list follows at once, so it is not a key either.
        type: Renderer type as reported (``"Upnp"``).
        selected: True while DLNA Out plays to this renderer. Several can be selected at once.
    """

    id: str
    name: str
    type: str
    selected: bool

    def diagnostics_dict(self) -> dict[str, Any]:
        """Dictionary safe for diagnostics: the id is masked, the name is kept."""
        return {"id": mask_renderer_id(self.id), "name": self.name, "type": self.type, "selected": self.selected}


def mask_renderer_id(renderer_id: str | None) -> str | None:
    """Return *renderer_id* with every character masked (length only), or None when empty."""
    if not renderer_id:
        return None
    return "X" * len(renderer_id)


def mask_dlna_ids_in_text(text: str) -> str:
    """Mask renderer ids that appear in a command inside *text* (for example an error message)."""
    return _ID_IN_COMMAND_RE.sub(lambda m: m.group(1) + "XXXXXXXXX", text)


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value == 1
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true"}
    return False


def parse_speaker_list(parsed: Any) -> list[DlnaRenderer] | None:
    """Parse an ``audio_cast:get_speaker_list`` body.

    Returns:
        The renderers in device order (an empty list for ``{"outputs": []}``), or None when the
        body is not a valid list reply (plain text, error object, no ``outputs`` list). Entries
        without a usable id are skipped; for a duplicate id the first entry wins.
    """
    if not isinstance(parsed, dict):
        return None
    outputs = parsed.get("outputs")
    if not isinstance(outputs, list):
        return None
    renderers: list[DlnaRenderer] = []
    seen: set[str] = set()
    for entry in outputs:
        if not isinstance(entry, dict):
            continue
        renderer_id = entry.get("id")
        if not isinstance(renderer_id, str) or not renderer_id.strip() or renderer_id in seen:
            continue
        seen.add(renderer_id)
        name = entry.get("name")
        kind = entry.get("type")
        renderers.append(
            DlnaRenderer(
                id=renderer_id,
                name=name.strip() if isinstance(name, str) else "",
                type=kind.strip() if isinstance(kind, str) else "",
                selected=_truthy(entry.get("selected")),
            )
        )
    return renderers


def parse_stream_services(parsed: Any) -> dict[str, dict[str, Any]] | None:
    """Parse a ``streamServicesCapability`` body into ``{service id: entry}``.

    Returns None when the body is not a valid reply (plain text, no ``streamServices`` list). A valid
    reply without an ``AudioCast`` entry is a dict without that key. Entries without a string id are
    skipped.
    """
    if not isinstance(parsed, dict):
        return None
    services = parsed.get("streamServices")
    if not isinstance(services, list):
        return None
    result: dict[str, dict[str, Any]] = {}
    for entry in services:
        if isinstance(entry, dict) and isinstance(entry.get("id"), str):
            result[entry["id"]] = {k: v for k, v in entry.items() if k != "id"}
    return result


def audio_cast_service_active(parsed: Any) -> bool | None:
    """The ``active`` flag of the ``AudioCast`` entry, or None (no entry, no flag, invalid reply)."""
    services = parse_stream_services(parsed)
    if services is None or _AUDIO_CAST_SERVICE_ID not in services:
        return None
    active = services[_AUDIO_CAST_SERVICE_ID].get("active")
    if isinstance(active, bool):
        return active
    if isinstance(active, int) and active in (0, 1):
        return bool(active)
    if isinstance(active, str) and active.strip().lower() in {"1", "true", "0", "false"}:
        return active.strip().lower() in {"1", "true"}
    return None


@dataclass(frozen=True)
class DlnaListResult:
    """Outcome of one ``audio_cast:get_speaker_list`` read.

    Attributes:
        status: ``"ok"`` (a valid list, possibly empty), ``"failed"`` (the speaker answered the plain
            text ``Failed``: the DLNA Out toggle is off, or the toggle was just turned on), or
            ``"unreadable"`` (anything else, including transport errors).
        renderers: The renderers when ``status`` is ``"ok"``, otherwise None.
    """

    status: Literal["ok", "failed", "unreadable"]
    renderers: list[DlnaRenderer] | None


def _is_failed_text(response: Any) -> bool:
    return response.parsed is None and str(response.raw or "").strip().lower() == "failed"


def check_renderer_id(renderer_id: Any) -> str:
    if not isinstance(renderer_id, str) or not _RENDERER_ID_RE.match(renderer_id):
        raise ValueError("DLNA renderer id must be 1-64 characters from A-Z, a-z, 0-9, '_' and '-'")
    return renderer_id


def _require_code_zero(response: Any, action: str) -> None:
    """Raise WiiMRequestError unless the reply is a parsed dict with ``code`` 0 (never echoes the id)."""
    parsed = response.parsed
    if isinstance(parsed, dict):
        code = parsed.get("code")
        if not isinstance(code, bool) and str(code).strip() == "0":
            return
        raise WiiMRequestError(f"DLNA Out {action} was not accepted by the device (code {code!r})")
    if _is_failed_text(response):
        raise WiiMRequestError(f"{TURNED_OFF_MESSAGE} (DLNA Out {action} answered Failed)")
    text = str(response.raw or "").strip()[:_MAX_REPLY_TEXT]
    raise WiiMRequestError(f"DLNA Out {action} was not accepted by the device (reply {text!r})")


class DlnaOutAPI:
    """DLNA Out mixin for the client: the speaker list, enable and disable."""

    async def get_dlna_renderers(self) -> list[DlnaRenderer] | None:
        """Read ``audio_cast:get_speaker_list``.

        Returns:
            The renderers (possibly empty), or None when the command is unsupported, the toggle is
            off (plain ``Failed``), the body is not a valid list reply, or the request failed. Use
            :meth:`read_dlna_renderers` to tell these apart.
        """
        try:
            response = await self._request(API_ENDPOINT_AUDIO_CAST_SPEAKER_LIST)  # type: ignore[attr-defined]
        except WiiMError as err:
            _LOGGER.debug("audio_cast:get_speaker_list failed: %s", mask_dlna_ids_in_text(str(err)))
            return None
        return parse_speaker_list(response.parsed)

    async def read_dlna_renderers(self) -> DlnaListResult:
        """Read ``audio_cast:get_speaker_list`` and say why a read has no list.

        ``"failed"`` is the speaker's plain ``Failed`` reply, which means the toggle is off (or was
        turned on a moment ago); ask :meth:`get_dlna_out_active` to tell the two apart.
        """
        try:
            response = await self._request(API_ENDPOINT_AUDIO_CAST_SPEAKER_LIST)  # type: ignore[attr-defined]
        except WiiMError as err:
            _LOGGER.debug("audio_cast:get_speaker_list failed: %s", mask_dlna_ids_in_text(str(err)))
            return DlnaListResult("unreadable", None)
        renderers = parse_speaker_list(response.parsed)
        if renderers is not None:
            return DlnaListResult("ok", renderers)
        if _is_failed_text(response):
            return DlnaListResult("failed", None)
        return DlnaListResult("unreadable", None)

    async def get_dlna_out_active(self) -> bool | None:
        """Read the DLNA Out toggle (``AudioCast`` ``active`` in ``streamServicesCapability``).

        Returns:
            True or False, or None when the entry is missing or the reply is unreadable.
            :meth:`set_dlna_out_active` writes it.
        """
        try:
            response = await self._request(API_ENDPOINT_STREAM_SERVICES_CAPABILITY)  # type: ignore[attr-defined]
        except WiiMError as err:
            _LOGGER.debug("streamServicesCapability failed: %s", err)
            return None
        return audio_cast_service_active(response.parsed)

    async def set_dlna_out_active(self, active: bool) -> None:
        """Turn the DLNA Out toggle on or off ("Enable DLNA Out" in the WiiM Home app).

        Turning it off ends casting. Turning it on makes the speaker list its renderers again within
        a few seconds, and a renderer that was selected before resumes casting by itself (ADR 026).

        Raises:
            ValueError: If ``active`` is not a bool (nothing is sent).
            WiiMRequestError: If the reply is anything but the plain text ``OK``.
        """
        if not isinstance(active, bool):
            raise ValueError("active must be True or False")
        endpoint = API_ENDPOINT_AUDIO_CAST_SERVICE_ON if active else API_ENDPOINT_AUDIO_CAST_SERVICE_OFF
        response = await self._request(endpoint)  # type: ignore[attr-defined]
        if response.parsed is None and str(response.raw or "").strip() == "OK":
            return
        text = str(response.raw or "").strip()[:_MAX_REPLY_TEXT]
        raise WiiMRequestError(f"DLNA Out could not be turned {'on' if active else 'off'} (reply {text!r})")

    async def enable_dlna_renderer(self, renderer_id: str) -> None:
        """Turn DLNA Out on for one renderer (others keep their state).

        Raises:
            ValueError: If ``renderer_id`` is not a plain id (nothing is sent).
            WiiMRequestError: If the reply is anything but ``{"code":0}``. A plain ``Failed`` means the
                DLNA Out toggle is off.
        """
        check_renderer_id(renderer_id)
        response = await self._request(  # type: ignore[attr-defined]
            f"{API_ENDPOINT_AUDIO_CAST_SPEAKER_ENABLE}{renderer_id}"
        )
        _require_code_zero(response, "enable")

    async def disable_dlna_renderer(self, renderer_id: str) -> None:
        """Turn DLNA Out off for one renderer (others keep their state).

        Raises:
            ValueError: If ``renderer_id`` is not a plain id (nothing is sent).
            WiiMRequestError: If the reply is anything but ``{"code":0}``.
        """
        check_renderer_id(renderer_id)
        response = await self._request(  # type: ignore[attr-defined]
            f"{API_ENDPOINT_AUDIO_CAST_SPEAKER_DISABLE}{renderer_id}"
        )
        _require_code_zero(response, "disable")
