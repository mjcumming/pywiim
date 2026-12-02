"""Unit tests for DLNA Out (audio_cast): parsing, client methods, capability probe, safety."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock

import pytest

import pywiim
from pywiim.api.base import ApiResponse
from pywiim.api.dlna_out import (
    DlnaRenderer,
    mask_dlna_ids_in_text,
    mask_renderer_id,
    parse_speaker_list,
    parse_stream_services,
)
from pywiim.capabilities import WiiMCapabilities
from pywiim.exceptions import WiiMError, WiiMRequestError
from pywiim.models import DeviceInfo
from tests.unit.dlna_out_fixtures import (
    ENDPOINT_DISABLE,
    ENDPOINT_ENABLE,
    ENDPOINT_LIST,
    ENDPOINT_SERVICES,
    ENDPOINT_TOGGLE_OFF,
    ENDPOINT_TOGGLE_ON,
    FAKE_ID_PC,
    FAKE_ID_RECEIVER,
    FAKE_ID_TV,
    FORBIDDEN_DLNA_COMMANDS,
    LIST_EMPTY,
    LIST_ONE,
    LIST_TWO_SELECTED,
    OK_REPLY,
    SERVICES_NO_AUDIOCAST,
    SERVICES_OFF,
    SERVICES_ON,
    STATUS_EX_WIIM,
    output,
)

PYWIIM_SOURCE = Path(pywiim.__file__).parent


class TestParseSpeakerList:
    def test_one_renderer(self):
        assert parse_speaker_list(LIST_ONE) == [
            DlnaRenderer(id=FAKE_ID_RECEIVER, name="Living Room", type="Upnp", selected=True)
        ]

    def test_several_selected_keep_device_order(self):
        renderers = parse_speaker_list(LIST_TWO_SELECTED)
        assert renderers is not None
        assert [(r.id, r.selected) for r in renderers] == [(FAKE_ID_PC, True), (FAKE_ID_RECEIVER, True)]

    def test_empty_list_is_valid(self):
        assert parse_speaker_list(LIST_EMPTY) == []

    def test_volume_and_auth_fields_are_not_kept(self):
        renderer = parse_speaker_list(LIST_ONE)[0]  # type: ignore[index]
        for name in ("volume", "group_id", "device", "has_password", "requires_auth", "needs_auth_key"):
            assert not hasattr(renderer, name)

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (True, True),
            ("true", True),
            (1, True),
            ("1", True),
            (False, False),
            ("false", False),
            (0, False),
            (None, False),
        ],
    )
    def test_selected_variants(self, value, expected):
        entry = {**output(FAKE_ID_TV, "TV"), "selected": value}
        assert parse_speaker_list({"outputs": [entry]})[0].selected is expected  # type: ignore[index]

    def test_missing_selected_is_false(self):
        entry = output(FAKE_ID_TV, "TV")
        del entry["selected"]
        assert parse_speaker_list({"outputs": [entry]})[0].selected is False  # type: ignore[index]

    def test_entries_without_a_usable_id_are_skipped(self):
        bad = [{"name": "No id"}, {"id": "", "name": "Empty"}, {"id": 5, "name": "Int"}, "text", None]
        parsed = parse_speaker_list({"outputs": [*bad, output(FAKE_ID_TV, "TV")]})
        assert [r.id for r in parsed] == [FAKE_ID_TV]  # type: ignore[union-attr]

    def test_duplicate_id_first_wins(self):
        parsed = parse_speaker_list({"outputs": [output(FAKE_ID_TV, "First"), output(FAKE_ID_TV, "Second")]})
        assert [r.name for r in parsed] == ["First"]  # type: ignore[union-attr]

    def test_missing_name_and_type_default_to_empty_and_unknown(self):
        parsed = parse_speaker_list({"outputs": [{"id": FAKE_ID_TV}]})
        assert parsed == [DlnaRenderer(id=FAKE_ID_TV, name="", type="", selected=False)]

    @pytest.mark.parametrize(
        "bad",
        [None, "unknown command", [], 5, {}, {"outputs": None}, {"outputs": "x"}, {"outputs": {}}, {"code": 0}],
    )
    def test_invalid_shapes_return_none(self, bad):
        assert parse_speaker_list(bad) is None


class TestParseStreamServices:
    def test_on(self):
        assert parse_stream_services(SERVICES_ON)["AudioCast"] == {  # type: ignore[index]
            "version": "1.0",
            "configurable": True,
            "active": True,
        }

    def test_off_is_present_but_inactive(self):
        assert parse_stream_services(SERVICES_OFF)["AudioCast"]["active"] is False  # type: ignore[index]

    def test_no_audiocast_entry(self):
        services = parse_stream_services(SERVICES_NO_AUDIOCAST)
        assert services is not None and "AudioCast" not in services and "Spotify" in services

    @pytest.mark.parametrize("bad", [None, "unknown command", [], {}, {"streamServices": None}, {"streamServices": {}}])
    def test_invalid_shapes_return_none(self, bad):
        assert parse_stream_services(bad) is None

    def test_entries_without_an_id_are_skipped(self):
        services = parse_stream_services({"streamServices": [{"active": True}, "x", {"id": "A", "active": True}]})
        assert list(services) == ["A"]  # type: ignore[arg-type]


class TestMasking:
    def test_mask_renderer_id_keeps_length_only(self):
        assert mask_renderer_id(FAKE_ID_RECEIVER) == "X" * len(FAKE_ID_RECEIVER)
        assert FAKE_ID_RECEIVER not in mask_renderer_id(FAKE_ID_RECEIVER)  # type: ignore[operator]

    @pytest.mark.parametrize("value", [None, ""])
    def test_mask_renderer_id_empty(self, value):
        assert mask_renderer_id(value) is None

    def test_mask_ids_in_error_text(self):
        text = f"GET {ENDPOINT_ENABLE}{FAKE_ID_RECEIVER} failed; also speaker_disable:{FAKE_ID_TV}."
        masked = mask_dlna_ids_in_text(text)
        assert FAKE_ID_RECEIVER not in masked and FAKE_ID_TV not in masked
        assert "speaker_enable:" in masked and "speaker_disable:" in masked

    def test_diagnostics_dict_masks_id_keeps_name(self):
        renderer = DlnaRenderer(id=FAKE_ID_PC, name="Office PC", type="Upnp", selected=True)
        assert renderer.diagnostics_dict() == {
            "id": "X" * len(FAKE_ID_PC),
            "name": "Office PC",
            "type": "Upnp",
            "selected": True,
        }


class TestClientRead:
    @pytest.mark.asyncio
    async def test_get_renderers(self, mock_client):
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed=LIST_TWO_SELECTED, raw=None))
        renderers = await mock_client.get_dlna_renderers()
        assert renderers is not None and len(renderers) == 2
        mock_client._request.assert_awaited_once_with(ENDPOINT_LIST)

    @pytest.mark.asyncio
    async def test_empty_list_is_empty_not_none(self, mock_client):
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed=LIST_EMPTY, raw=None))
        assert await mock_client.get_dlna_renderers() == []

    @pytest.mark.asyncio
    async def test_unknown_command_raw_is_none(self, mock_client):
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed=None, raw="unknown command"))
        assert await mock_client.get_dlna_renderers() is None

    @pytest.mark.asyncio
    async def test_transport_error_is_none(self, mock_client):
        mock_client._request = AsyncMock(side_effect=WiiMError("timeout"))
        assert await mock_client.get_dlna_renderers() is None


class TestClientReadStatus:
    """read_dlna_renderers is the tri-state read the player uses: ok / failed (toggle off) / unreadable."""

    @pytest.mark.asyncio
    async def test_ok(self, mock_client):
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed=LIST_ONE, raw=None))
        result = await mock_client.read_dlna_renderers()
        assert result.status == "ok" and len(result.renderers) == 1

    @pytest.mark.asyncio
    async def test_empty_list_is_ok(self, mock_client):
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed=LIST_EMPTY, raw=None))
        result = await mock_client.read_dlna_renderers()
        assert (result.status, result.renderers) == ("ok", [])

    @pytest.mark.asyncio
    @pytest.mark.parametrize("raw", ["Failed", "failed", " Failed\n"])
    async def test_failed_text(self, mock_client, raw):
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed=None, raw=raw))
        result = await mock_client.read_dlna_renderers()
        assert (result.status, result.renderers) == ("failed", None)

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "response",
        [
            ApiResponse(parsed=None, raw="unknown command"),
            ApiResponse(parsed=None, raw=""),
            ApiResponse(parsed={"code": 0}, raw=None),
        ],
    )
    async def test_other_replies_are_unreadable(self, mock_client, response):
        mock_client._request = AsyncMock(return_value=response)
        assert (await mock_client.read_dlna_renderers()).status == "unreadable"

    @pytest.mark.asyncio
    async def test_transport_error_is_unreadable(self, mock_client):
        mock_client._request = AsyncMock(side_effect=WiiMError("timeout"))
        assert (await mock_client.read_dlna_renderers()).status == "unreadable"

    @pytest.mark.asyncio
    async def test_get_dlna_renderers_is_none_for_failed(self, mock_client):
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed=None, raw="Failed"))
        assert await mock_client.get_dlna_renderers() is None


class TestClientActiveFlag:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(("body", "expected"), [(SERVICES_ON, True), (SERVICES_OFF, False)])
    async def test_reads_the_audiocast_flag(self, mock_client, body, expected):
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed=body, raw=None))
        assert await mock_client.get_dlna_out_active() is expected
        mock_client._request.assert_awaited_once_with(ENDPOINT_SERVICES)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("value", ["true", "1", 1])
    async def test_flag_variants(self, mock_client, value):
        body = {"streamServices": [{"id": "AudioCast", "active": value}]}
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed=body, raw=None))
        assert await mock_client.get_dlna_out_active() is True

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "response",
        [
            ApiResponse(parsed=SERVICES_NO_AUDIOCAST, raw=None),
            ApiResponse(parsed=None, raw="unknown command"),
            ApiResponse(parsed={"streamServices": [{"id": "AudioCast"}]}, raw=None),
        ],
    )
    async def test_none_when_absent_or_unreadable(self, mock_client, response):
        mock_client._request = AsyncMock(return_value=response)
        assert await mock_client.get_dlna_out_active() is None

    @pytest.mark.asyncio
    async def test_none_on_transport_error(self, mock_client):
        mock_client._request = AsyncMock(side_effect=WiiMError("timeout"))
        assert await mock_client.get_dlna_out_active() is None


class TestClientWrites:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("reply", [{"code": 0}, {"code": "0"}])
    async def test_enable_sends_exact_endpoint_and_accepts_code_zero(self, mock_client, reply):
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed=reply, raw=None))
        assert await mock_client.enable_dlna_renderer(FAKE_ID_RECEIVER) is None
        mock_client._request.assert_awaited_once_with(f"{ENDPOINT_ENABLE}{FAKE_ID_RECEIVER}")

    @pytest.mark.asyncio
    async def test_disable_sends_exact_endpoint(self, mock_client):
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed=OK_REPLY, raw=None))
        await mock_client.disable_dlna_renderer(FAKE_ID_RECEIVER)
        mock_client._request.assert_awaited_once_with(f"{ENDPOINT_DISABLE}{FAKE_ID_RECEIVER}")

    @pytest.mark.asyncio
    @pytest.mark.parametrize("method", ["enable_dlna_renderer", "disable_dlna_renderer"])
    @pytest.mark.parametrize(
        "response",
        [
            ApiResponse(parsed=None, raw="unknown command"),
            ApiResponse(parsed=None, raw="Failed"),
            ApiResponse(parsed=None, raw="OK"),
            ApiResponse(parsed=None, raw=""),
            ApiResponse(parsed=None, raw=None),
            ApiResponse(parsed={"code": 1}, raw=None),
            ApiResponse(parsed={"code": -1}, raw=None),
            ApiResponse(parsed={"status": "OK"}, raw=None),
            ApiResponse(parsed={"code": True}, raw=None),
            ApiResponse(parsed=["code"], raw=None),
        ],
    )
    async def test_anything_but_code_zero_raises(self, mock_client, method, response):
        mock_client._request = AsyncMock(return_value=response)
        with pytest.raises(WiiMRequestError) as excinfo:
            await getattr(mock_client, method)(FAKE_ID_RECEIVER)
        assert FAKE_ID_RECEIVER not in str(excinfo.value)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("method", ["enable_dlna_renderer", "disable_dlna_renderer"])
    async def test_failed_means_turned_off(self, mock_client, method):
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed=None, raw="Failed"))
        with pytest.raises(WiiMRequestError, match=r"^DLNA Out is turned off \(") as excinfo:
            await getattr(mock_client, method)(FAKE_ID_RECEIVER)
        assert FAKE_ID_RECEIVER not in str(excinfo.value)

    @pytest.mark.asyncio
    async def test_long_raw_text_is_truncated_in_the_message(self, mock_client):
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed=None, raw="x" * 500))
        with pytest.raises(WiiMRequestError) as excinfo:
            await mock_client.enable_dlna_renderer(FAKE_ID_RECEIVER)
        assert len(str(excinfo.value)) < 200

    @pytest.mark.asyncio
    @pytest.mark.parametrize("method", ["enable_dlna_renderer", "disable_dlna_renderer"])
    @pytest.mark.parametrize("bad", ["", "1:2", "1/../x", "1&x", "1 2", "1?x", "a" * 65, 900000001, None, True])
    async def test_invalid_id_raises_value_error_and_sends_nothing(self, mock_client, method, bad):
        mock_client._request = AsyncMock()
        with pytest.raises(ValueError):
            await getattr(mock_client, method)(bad)
        mock_client._request.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_transport_error_propagates(self, mock_client):
        mock_client._request = AsyncMock(side_effect=WiiMRequestError("boom"))
        with pytest.raises(WiiMRequestError):
            await mock_client.disable_dlna_renderer(FAKE_ID_RECEIVER)


class TestClientToggleWrite:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(("active", "endpoint"), [(True, ENDPOINT_TOGGLE_ON), (False, ENDPOINT_TOGGLE_OFF)])
    async def test_sends_exact_endpoint_and_accepts_plain_ok(self, mock_client, active, endpoint):
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed=None, raw="OK"))
        assert await mock_client.set_dlna_out_active(active) is None
        mock_client._request.assert_awaited_once_with(endpoint)

    @pytest.mark.asyncio
    async def test_ok_with_whitespace_is_accepted(self, mock_client):
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed=None, raw=" OK\n"))
        await mock_client.set_dlna_out_active(True)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("active", [True, False])
    @pytest.mark.parametrize(
        "response",
        [
            ApiResponse(parsed=None, raw="Failed"),
            ApiResponse(parsed=None, raw="unknown command"),
            ApiResponse(parsed=None, raw="ok"),
            ApiResponse(parsed=None, raw=""),
            ApiResponse(parsed=None, raw=None),
            ApiResponse(parsed={"code": 0}, raw=None),
            ApiResponse(parsed={"status": "OK"}, raw="OK"),
            ApiResponse(parsed=["OK"], raw=None),
        ],
    )
    async def test_anything_but_plain_ok_raises(self, mock_client, active, response):
        mock_client._request = AsyncMock(return_value=response)
        with pytest.raises(WiiMRequestError, match="DLNA Out could not be turned"):
            await mock_client.set_dlna_out_active(active)

    @pytest.mark.asyncio
    async def test_message_says_which_way_and_truncates_the_reply(self, mock_client):
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed=None, raw="x" * 500))
        with pytest.raises(WiiMRequestError, match="turned off") as excinfo:
            await mock_client.set_dlna_out_active(False)
        assert len(str(excinfo.value)) < 200

    @pytest.mark.asyncio
    @pytest.mark.parametrize("bad", [1, 0, "on", "off", None])
    async def test_non_bool_raises_value_error_and_sends_nothing(self, mock_client, bad):
        mock_client._request = AsyncMock()
        with pytest.raises(ValueError):
            await mock_client.set_dlna_out_active(bad)
        mock_client._request.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_transport_error_propagates(self, mock_client):
        mock_client._request = AsyncMock(side_effect=WiiMRequestError("boom"))
        with pytest.raises(WiiMRequestError):
            await mock_client.set_dlna_out_active(True)


def _info(**extra):
    return DeviceInfo.model_validate({**STATUS_EX_WIIM, **extra})


def _probe_client(mock_client, services_result):
    """_request answers streamServicesCapability with *services_result* (body, ApiResponse or exception)."""
    calls: list[str] = []

    def side_effect(endpoint, **kwargs):
        calls.append(endpoint)
        if "streamServicesCapability" in endpoint or "audio_cast:" in endpoint:
            if isinstance(services_result, Exception):
                raise services_result
            if isinstance(services_result, ApiResponse):
                return services_result
            return ApiResponse(parsed=services_result, raw=None)
        return ApiResponse(parsed={"status": "ok"}, raw=None)

    mock_client._request = AsyncMock(side_effect=side_effect)
    mock_client.get_status = AsyncMock(return_value={"status": "ok"})
    return calls


def _dlna_calls(calls):
    return [c for c in calls if "audio_cast" in c or "treamServicesCapability" in c]


class TestCapabilityProbe:
    @pytest.mark.asyncio
    async def test_supported_when_the_toggle_is_on(self, mock_client):
        calls = _probe_client(mock_client, SERVICES_ON)
        caps = await WiiMCapabilities().detect_capabilities(mock_client, _info())
        assert caps["is_wiim_device"] is True
        assert caps["supports_dlna_out"] is True
        assert _dlna_calls(calls) == [ENDPOINT_SERVICES]

    @pytest.mark.asyncio
    async def test_supported_when_the_toggle_is_off(self, mock_client):
        """#225: the entry is present but inactive. That is still support."""
        _probe_client(mock_client, SERVICES_OFF)
        caps = await WiiMCapabilities().detect_capabilities(mock_client, _info())
        assert caps["supports_dlna_out"] is True

    @pytest.mark.asyncio
    async def test_no_audiocast_entry_is_false(self, mock_client):
        _probe_client(mock_client, SERVICES_NO_AUDIOCAST)
        caps = await WiiMCapabilities().detect_capabilities(mock_client, _info())
        assert caps["supports_dlna_out"] is False

    @pytest.mark.asyncio
    async def test_unknown_command_raw_is_false(self, mock_client):
        _probe_client(mock_client, ApiResponse(parsed=None, raw="unknown command"))
        caps = await WiiMCapabilities().detect_capabilities(mock_client, _info())
        assert caps["supports_dlna_out"] is False

    @pytest.mark.asyncio
    async def test_unknown_command_error_is_false(self, mock_client):
        _probe_client(mock_client, WiiMError("unknown command"))
        caps = await WiiMCapabilities().detect_capabilities(mock_client, _info())
        assert caps["supports_dlna_out"] is False

    @pytest.mark.asyncio
    async def test_wrong_shape_is_false(self, mock_client):
        _probe_client(mock_client, {"error": "unsupported_command"})
        caps = await WiiMCapabilities().detect_capabilities(mock_client, _info())
        assert caps["supports_dlna_out"] is False

    @pytest.mark.asyncio
    async def test_transient_error_is_inconclusive(self, mock_client):
        _probe_client(mock_client, WiiMError("connection reset"))
        caps = await WiiMCapabilities().detect_capabilities(mock_client, _info())
        assert caps["supports_dlna_out"] is None

    @pytest.mark.asyncio
    async def test_non_wiim_device_sends_no_request(self, mock_client):
        calls = _probe_client(mock_client, SERVICES_ON)
        info = DeviceInfo.model_validate(
            {"uuid": "u", "DeviceName": "Arylic", "project": "ARYLIC_A50", "firmware": "Linkplay.4.6.415145"}
        )
        caps = await WiiMCapabilities().detect_capabilities(mock_client, info)
        assert caps["is_wiim_device"] is False
        assert caps["supports_dlna_out"] is False
        assert _dlna_calls(calls) == []

    @pytest.mark.asyncio
    async def test_probe_only_reads(self, mock_client):
        calls = _probe_client(mock_client, SERVICES_ON)
        await WiiMCapabilities().detect_capabilities(mock_client, _info())
        assert not any("speaker_enable" in c or "speaker_disable" in c or "scan" in c.lower() for c in calls)
        assert not any("SetStreamServicesCapability" in c for c in calls)
        assert not any("get_speaker_list" in c for c in calls)

    def test_static_detection_defaults_to_false(self):
        from pywiim.capabilities import detect_device_capabilities

        assert detect_device_capabilities(_info()).get("supports_dlna_out", False) is False


class TestSafety:
    def test_library_source_never_mentions_scan_or_transcode_commands(self):
        offenders = [
            f"{path.name}: {cmd}"
            for path in PYWIIM_SOURCE.rglob("*.py")
            for cmd in FORBIDDEN_DLNA_COMMANDS
            if cmd in path.read_text(encoding="utf-8").lower()
        ]
        assert offenders == []

    @pytest.mark.asyncio
    async def test_every_call_stays_on_the_allowed_endpoints(self, mock_client):
        sent: list[str] = []

        async def request(endpoint, **kwargs):
            sent.append(endpoint)
            if endpoint == ENDPOINT_LIST:
                return ApiResponse(parsed=LIST_ONE, raw=None)
            return ApiResponse(parsed=OK_REPLY, raw=None)

        mock_client._request = AsyncMock(side_effect=request)
        await mock_client.get_dlna_renderers()
        await mock_client.enable_dlna_renderer(FAKE_ID_TV)
        await mock_client.disable_dlna_renderer(FAKE_ID_TV)
        assert sent == [ENDPOINT_LIST, f"{ENDPOINT_ENABLE}{FAKE_ID_TV}", f"{ENDPOINT_DISABLE}{FAKE_ID_TV}"]

    @pytest.mark.asyncio
    async def test_state_reads_use_only_the_two_read_endpoints(self, mock_client):
        sent: list[str] = []

        async def request(endpoint, **kwargs):
            sent.append(endpoint)
            return ApiResponse(parsed=SERVICES_ON if endpoint == ENDPOINT_SERVICES else LIST_ONE, raw=None)

        mock_client._request = AsyncMock(side_effect=request)
        await mock_client.read_dlna_renderers()
        await mock_client.get_dlna_out_active()
        assert sent == [ENDPOINT_LIST, ENDPOINT_SERVICES]

    def test_exported_from_package(self):
        assert pywiim.DlnaRenderer is DlnaRenderer
