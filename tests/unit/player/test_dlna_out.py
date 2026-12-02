"""Player-level tests for DLNA Out: cached renderers, refresh helper, enable/disable, diagnostics."""

from __future__ import annotations

import time
from unittest.mock import AsyncMock, MagicMock, PropertyMock

import pytest

from pywiim.api.base import ApiResponse
from pywiim.api.dlna_out import DlnaRenderer
from pywiim.exceptions import WiiMError, WiiMRequestError
from pywiim.models import DeviceInfo
from pywiim.player import Player
from pywiim.polling import PollingStrategy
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
    LIST_EMPTY,
    LIST_NONE_SELECTED,
    LIST_ONE,
    LIST_TWO_SELECTED,
    OK_REPLY,
    SERVICES_OFF,
    SERVICES_ON,
    STATUS_EX_WIIM,
)


def _make_player(mock_client, *, supported=True):
    type(mock_client).capabilities = PropertyMock(return_value={"supports_dlna_out": supported})
    player = Player(mock_client)
    player._on_state_changed = MagicMock()
    return player


def _answer(mock_client, body):
    mock_client._request = AsyncMock(return_value=ApiResponse(parsed=body, raw=None))


FAILED = ApiResponse(parsed=None, raw="Failed")


def _route(mock_client, *, list_reply=None, services_reply=None):
    """Answer the two read endpoints separately; returns the list of endpoints requested."""
    calls: list[str] = []

    def reply(value):
        return value if isinstance(value, ApiResponse) else ApiResponse(parsed=value, raw=None)

    async def request(endpoint, **kwargs):
        calls.append(endpoint)
        if endpoint == ENDPOINT_LIST:
            if isinstance(list_reply, Exception):
                raise list_reply
            return reply(list_reply)
        if endpoint == ENDPOINT_SERVICES:
            if isinstance(services_reply, Exception):
                raise services_reply
            return reply(services_reply)
        return ApiResponse(parsed=OK_REPLY, raw=None)

    mock_client._request = AsyncMock(side_effect=request)
    return calls


def _selected(player):
    return {r.id: r.selected for r in player.dlna_renderers or ()}


class TestPlayerState:
    def test_supports_flag_follows_capabilities(self, mock_client):
        assert _make_player(mock_client, supported=True).supports_dlna_out is True
        assert _make_player(mock_client, supported=False).supports_dlna_out is False

    def test_supports_flag_inconclusive_is_false(self, mock_client):
        type(mock_client).capabilities = PropertyMock(return_value={"supports_dlna_out": None})
        assert Player(mock_client).supports_dlna_out is False

    def test_supports_flag_missing_is_false(self, mock_client):
        type(mock_client).capabilities = PropertyMock(return_value={})
        assert Player(mock_client).supports_dlna_out is False

    def test_none_when_unsupported(self, mock_client):
        player = _make_player(mock_client, supported=False)
        player._dlna_renderers = (DlnaRenderer(FAKE_ID_TV, "TV", "Upnp", True),)
        assert player.dlna_renderers is None

    def test_none_before_first_read(self, mock_client):
        assert _make_player(mock_client).dlna_renderers is None

    @pytest.mark.asyncio
    async def test_refresh_sets_tuple_and_notifies(self, mock_client):
        player = _make_player(mock_client)
        _answer(mock_client, LIST_TWO_SELECTED)
        await player._refresh_dlna_renderers()
        assert isinstance(player.dlna_renderers, tuple)
        assert _selected(player) == {FAKE_ID_PC: True, FAKE_ID_RECEIVER: True}
        player._on_state_changed.assert_called_once()

    @pytest.mark.asyncio
    async def test_unchanged_read_does_not_notify(self, mock_client):
        player = _make_player(mock_client)
        _answer(mock_client, LIST_ONE)
        await player._refresh_dlna_renderers()
        player._on_state_changed.reset_mock()
        await player._refresh_dlna_renderers()
        player._on_state_changed.assert_not_called()

    @pytest.mark.asyncio
    async def test_selected_change_notifies(self, mock_client):
        player = _make_player(mock_client)
        _answer(mock_client, LIST_TWO_SELECTED)
        await player._refresh_dlna_renderers()
        player._on_state_changed.reset_mock()
        _answer(mock_client, LIST_NONE_SELECTED)
        await player._refresh_dlna_renderers()
        player._on_state_changed.assert_called_once()
        assert _selected(player) == {FAKE_ID_PC: False, FAKE_ID_RECEIVER: False, FAKE_ID_TV: False}

    @pytest.mark.asyncio
    async def test_renderer_disappears_and_reappears(self, mock_client):
        player = _make_player(mock_client)
        _answer(mock_client, LIST_NONE_SELECTED)
        await player._refresh_dlna_renderers()
        assert FAKE_ID_TV in _selected(player)
        _answer(mock_client, LIST_TWO_SELECTED)  # TV switched off: not listed
        await player._refresh_dlna_renderers()
        assert FAKE_ID_TV not in _selected(player)
        _answer(mock_client, LIST_NONE_SELECTED)  # TV back on
        await player._refresh_dlna_renderers()
        assert _selected(player)[FAKE_ID_TV] is False

    @pytest.mark.asyncio
    async def test_same_id_with_changed_name_is_the_same_renderer(self, mock_client):
        """The name is a label the user can change; the id is the key. Selection survives a rename."""
        player = _make_player(mock_client)
        _answer(mock_client, LIST_ONE)
        await player._refresh_dlna_renderers()
        player._on_state_changed.reset_mock()
        renamed = {"outputs": [{**LIST_ONE["outputs"][0], "name": "[AV] Living Room"}]}
        _answer(mock_client, renamed)
        await player._refresh_dlna_renderers()
        assert player.dlna_renderers == (DlnaRenderer(FAKE_ID_RECEIVER, "[AV] Living Room", "Upnp", True),)
        player._on_state_changed.assert_called_once()  # the name changed, so the state changed

    @pytest.mark.asyncio
    async def test_renderer_comes_back_under_a_new_id(self, mock_client):
        """The speaker can assign a new id (seen once on a Pro Plus). The old id is then rejected."""
        player = _make_player(mock_client)
        _answer(mock_client, LIST_ONE)
        await player._refresh_dlna_renderers()
        player._on_state_changed.reset_mock()
        new_id = "900000099"
        _answer(mock_client, {"outputs": [{**LIST_ONE["outputs"][0], "id": new_id, "selected": False}]})
        await player._refresh_dlna_renderers()
        assert player.dlna_renderers == (DlnaRenderer(new_id, "Living Room", "Upnp", False),)
        assert FAKE_ID_RECEIVER not in _selected(player)
        player._on_state_changed.assert_called_once()

        # the old id is rejected by the device with {"code": -1}: nothing changes
        player._on_state_changed.reset_mock()
        before = player.dlna_renderers
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed={"code": -1}, raw=None))
        with pytest.raises(WiiMRequestError):
            await player.enable_dlna_renderer(FAKE_ID_RECEIVER)
        assert player.dlna_renderers == before
        player._on_state_changed.assert_not_called()

        # the new id works
        _answer(mock_client, OK_REPLY)
        await player.enable_dlna_renderer(new_id)
        assert _selected(player) == {new_id: True}

    @pytest.mark.asyncio
    async def test_write_after_rename_keeps_the_new_name(self, mock_client):
        player = _make_player(mock_client)
        _answer(mock_client, {"outputs": [{**LIST_ONE["outputs"][0], "name": "[AV] Living Room", "selected": False}]})
        await player._refresh_dlna_renderers()
        _answer(mock_client, OK_REPLY)
        await player.enable_dlna_renderer(FAKE_ID_RECEIVER)
        assert player.dlna_renderers == (DlnaRenderer(FAKE_ID_RECEIVER, "[AV] Living Room", "Upnp", True),)

    @pytest.mark.asyncio
    async def test_failed_read_keeps_previous_list_and_does_not_notify(self, mock_client):
        player = _make_player(mock_client)
        _answer(mock_client, LIST_ONE)
        await player._refresh_dlna_renderers()
        player._on_state_changed.reset_mock()
        mock_client._request = AsyncMock(side_effect=WiiMError("timeout"))
        await player._refresh_dlna_renderers()
        assert _selected(player) == {FAKE_ID_RECEIVER: True}
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed=None, raw="unknown command"))
        await player._refresh_dlna_renderers()
        assert _selected(player) == {FAKE_ID_RECEIVER: True}
        player._on_state_changed.assert_not_called()

    @pytest.mark.asyncio
    async def test_valid_empty_list_replaces(self, mock_client):
        player = _make_player(mock_client)
        _answer(mock_client, LIST_ONE)
        await player._refresh_dlna_renderers()
        _answer(mock_client, LIST_EMPTY)
        await player._refresh_dlna_renderers()
        assert player.dlna_renderers == ()

    @pytest.mark.asyncio
    async def test_inconclusive_capability_becomes_true_after_a_good_read(self, mock_client):
        caps = {"supports_dlna_out": None}
        type(mock_client).capabilities = PropertyMock(return_value=caps)
        mock_client._capabilities = caps
        player = Player(mock_client)
        _answer(mock_client, LIST_ONE)
        await player._refresh_dlna_renderers()
        assert caps["supports_dlna_out"] is True

    @pytest.mark.asyncio
    async def test_stale_read_is_dropped_when_a_write_happened_meanwhile(self, mock_client):
        player = _make_player(mock_client)
        _answer(mock_client, LIST_NONE_SELECTED)
        await player._refresh_dlna_renderers()

        async def slow_list(endpoint, **kwargs):
            # The write lands while the list read is in flight; the read carries the old state.
            if endpoint == ENDPOINT_LIST:
                await player.enable_dlna_renderer(FAKE_ID_TV)
                return ApiResponse(parsed=LIST_NONE_SELECTED, raw=None)
            return ApiResponse(parsed=OK_REPLY, raw=None)

        mock_client._request = AsyncMock(side_effect=slow_list)
        await player._refresh_dlna_renderers()
        assert _selected(player)[FAKE_ID_TV] is True

    @pytest.mark.asyncio
    async def test_get_dlna_renderers_reads_now(self, mock_client):
        player = _make_player(mock_client)
        _answer(mock_client, LIST_ONE)
        result = await player.get_dlna_renderers()
        assert result == player.dlna_renderers
        assert result is not None and len(result) == 1
        assert player._last_dlna_out_check != 0

    @pytest.mark.asyncio
    async def test_get_dlna_renderers_unsupported(self, mock_client):
        player = _make_player(mock_client, supported=False)
        mock_client._request = AsyncMock()
        assert await player.get_dlna_renderers() is None
        mock_client._request.assert_not_awaited()


class TestEnabledState:
    """dlna_out_enabled follows the AudioCast `active` flag; a Failed list read is checked against it."""

    def test_none_before_first_read_and_when_unsupported(self, mock_client):
        assert _make_player(mock_client).dlna_out_enabled is None
        unsupported = _make_player(mock_client, supported=False)
        unsupported._dlna_out_enabled = True
        assert unsupported.dlna_out_enabled is None

    @pytest.mark.asyncio
    async def test_good_list_read_means_enabled(self, mock_client):
        player = _make_player(mock_client)
        calls = _route(mock_client, list_reply=LIST_ONE)
        await player._refresh_dlna_renderers()
        assert player.dlna_out_enabled is True
        assert calls == [ENDPOINT_LIST]

    @pytest.mark.asyncio
    async def test_failed_then_inactive_means_off_and_no_renderers(self, mock_client):
        player = _make_player(mock_client)
        _answer(mock_client, LIST_ONE)
        await player._refresh_dlna_renderers()
        player._on_state_changed.reset_mock()
        calls = _route(mock_client, list_reply=FAILED, services_reply=SERVICES_OFF)
        await player._refresh_dlna_renderers()
        assert calls == [ENDPOINT_LIST, ENDPOINT_SERVICES]
        assert player.dlna_out_enabled is False
        assert player.dlna_renderers == ()
        assert player.supports_dlna_out is True
        player._on_state_changed.assert_called_once()

    @pytest.mark.asyncio
    async def test_failed_on_first_read_with_toggle_off(self, mock_client):
        player = _make_player(mock_client)
        _route(mock_client, list_reply=FAILED, services_reply=SERVICES_OFF)
        await player._refresh_dlna_renderers()
        assert (player.dlna_out_enabled, player.dlna_renderers) == (False, ())

    @pytest.mark.asyncio
    async def test_failed_but_active_keeps_the_list_and_retries_later(self, mock_client):
        """Right after toggle-on the list answers Failed for about 2 s while the flag is already on."""
        player = _make_player(mock_client)
        _answer(mock_client, LIST_ONE)
        await player._refresh_dlna_renderers()
        player._on_state_changed.reset_mock()
        calls = _route(mock_client, list_reply=FAILED, services_reply=SERVICES_ON)
        await player._refresh_dlna_renderers()
        assert calls == [ENDPOINT_LIST, ENDPOINT_SERVICES]
        assert player.dlna_out_enabled is True
        assert _selected(player) == {FAKE_ID_RECEIVER: True}
        player._on_state_changed.assert_not_called()

    @pytest.mark.asyncio
    async def test_failed_but_active_before_any_list_sets_enabled_only(self, mock_client):
        player = _make_player(mock_client)
        _route(mock_client, list_reply=FAILED, services_reply=SERVICES_ON)
        await player._refresh_dlna_renderers()
        assert player.dlna_out_enabled is True
        assert player.dlna_renderers is None
        player._on_state_changed.assert_called_once()

    @pytest.mark.asyncio
    async def test_failed_and_flag_unreadable_keeps_everything(self, mock_client):
        player = _make_player(mock_client)
        _answer(mock_client, LIST_ONE)
        await player._refresh_dlna_renderers()
        player._on_state_changed.reset_mock()
        _route(mock_client, list_reply=FAILED, services_reply=WiiMError("timeout"))
        await player._refresh_dlna_renderers()
        assert player.dlna_out_enabled is True
        assert _selected(player) == {FAKE_ID_RECEIVER: True}
        player._on_state_changed.assert_not_called()

    @pytest.mark.asyncio
    async def test_unreadable_list_does_not_check_the_flag(self, mock_client):
        player = _make_player(mock_client)
        calls = _route(mock_client, list_reply=ApiResponse(parsed=None, raw="unknown command"))
        await player._refresh_dlna_renderers()
        assert calls == [ENDPOINT_LIST]
        assert player.dlna_out_enabled is None

    @pytest.mark.asyncio
    async def test_while_off_only_the_flag_is_read(self, mock_client):
        player = _make_player(mock_client)
        _route(mock_client, list_reply=FAILED, services_reply=SERVICES_OFF)
        await player._refresh_dlna_renderers()
        player._on_state_changed.reset_mock()
        calls = _route(mock_client, list_reply=FAILED, services_reply=SERVICES_OFF)
        await player._refresh_dlna_renderers()
        assert calls == [ENDPOINT_SERVICES]
        assert (player.dlna_out_enabled, player.dlna_renderers) == (False, ())
        player._on_state_changed.assert_not_called()

    @pytest.mark.asyncio
    async def test_turning_it_on_in_the_app_is_picked_up(self, mock_client):
        player = _make_player(mock_client)
        _route(mock_client, list_reply=FAILED, services_reply=SERVICES_OFF)
        await player._refresh_dlna_renderers()
        player._on_state_changed.reset_mock()
        calls = _route(mock_client, list_reply=LIST_TWO_SELECTED, services_reply=SERVICES_ON)
        await player._refresh_dlna_renderers()
        assert calls == [ENDPOINT_SERVICES, ENDPOINT_LIST]
        assert player.dlna_out_enabled is True
        assert _selected(player) == {FAKE_ID_PC: True, FAKE_ID_RECEIVER: True}

    @pytest.mark.asyncio
    async def test_turned_on_but_list_still_failing_keeps_empty_and_enabled(self, mock_client):
        player = _make_player(mock_client)
        _route(mock_client, list_reply=FAILED, services_reply=SERVICES_OFF)
        await player._refresh_dlna_renderers()
        _route(mock_client, list_reply=FAILED, services_reply=SERVICES_ON)
        await player._refresh_dlna_renderers()
        assert player.dlna_out_enabled is True
        assert player.dlna_renderers == ()

    @pytest.mark.asyncio
    async def test_flag_unreadable_while_off_keeps_off(self, mock_client):
        player = _make_player(mock_client)
        _route(mock_client, list_reply=FAILED, services_reply=SERVICES_OFF)
        await player._refresh_dlna_renderers()
        _route(mock_client, services_reply=WiiMError("timeout"))
        await player._refresh_dlna_renderers()
        assert player.dlna_out_enabled is False

    @pytest.mark.asyncio
    async def test_get_dlna_renderers_while_off_returns_empty_tuple(self, mock_client):
        player = _make_player(mock_client)
        _route(mock_client, list_reply=FAILED, services_reply=SERVICES_OFF)
        assert await player.get_dlna_renderers() == ()


class TestPlayerWrites:
    async def _player_with_list(self, mock_client, body=LIST_NONE_SELECTED):
        player = _make_player(mock_client)
        _answer(mock_client, body)
        await player._refresh_dlna_renderers()
        player._on_state_changed.reset_mock()
        _answer(mock_client, OK_REPLY)
        return player

    @pytest.mark.asyncio
    async def test_enable_updates_locally_notifies_and_sends_one_request(self, mock_client):
        player = await self._player_with_list(mock_client)
        await player.enable_dlna_renderer(FAKE_ID_RECEIVER)
        mock_client._request.assert_awaited_once_with(f"{ENDPOINT_ENABLE}{FAKE_ID_RECEIVER}")
        assert _selected(player)[FAKE_ID_RECEIVER] is True
        player._on_state_changed.assert_called_once()

    @pytest.mark.asyncio
    async def test_disable_updates_locally(self, mock_client):
        player = await self._player_with_list(mock_client, LIST_TWO_SELECTED)
        await player.disable_dlna_renderer(FAKE_ID_RECEIVER)
        mock_client._request.assert_awaited_once_with(f"{ENDPOINT_DISABLE}{FAKE_ID_RECEIVER}")
        assert _selected(player) == {FAKE_ID_PC: True, FAKE_ID_RECEIVER: False}

    @pytest.mark.asyncio
    async def test_disabling_one_leaves_the_other_selected(self, mock_client):
        player = await self._player_with_list(mock_client, LIST_TWO_SELECTED)
        await player.disable_dlna_renderer(FAKE_ID_PC)
        assert _selected(player)[FAKE_ID_RECEIVER] is True

    @pytest.mark.asyncio
    async def test_write_marks_list_and_output_status_due_without_reading(self, mock_client):
        player = await self._player_with_list(mock_client)
        player._last_dlna_out_check = 123.0
        player._last_audio_output_check = 123.0
        await player.enable_dlna_renderer(FAKE_ID_TV)
        assert player._last_dlna_out_check == 0
        assert player._last_audio_output_check == 0
        assert mock_client._request.await_count == 1

    @pytest.mark.asyncio
    async def test_already_in_that_state_does_not_notify(self, mock_client):
        player = await self._player_with_list(mock_client, LIST_TWO_SELECTED)
        await player.enable_dlna_renderer(FAKE_ID_RECEIVER)
        player._on_state_changed.assert_not_called()

    @pytest.mark.asyncio
    async def test_id_not_in_list_is_sent_but_not_added(self, mock_client):
        player = await self._player_with_list(mock_client, LIST_ONE)
        await player.enable_dlna_renderer(FAKE_ID_TV)
        mock_client._request.assert_awaited_once_with(f"{ENDPOINT_ENABLE}{FAKE_ID_TV}")
        assert FAKE_ID_TV not in _selected(player)
        player._on_state_changed.assert_not_called()

    @pytest.mark.asyncio
    async def test_write_before_first_read_works(self, mock_client):
        player = _make_player(mock_client)
        _answer(mock_client, OK_REPLY)
        await player.enable_dlna_renderer(FAKE_ID_TV)
        assert player.dlna_renderers is None

    @pytest.mark.asyncio
    @pytest.mark.parametrize("method", ["enable_dlna_renderer", "disable_dlna_renderer"])
    async def test_rejected_write_leaves_state_and_does_not_notify(self, mock_client, method):
        player = await self._player_with_list(mock_client)
        before = player.dlna_renderers
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed=None, raw="Failed"))
        with pytest.raises(WiiMRequestError):
            await getattr(player, method)(FAKE_ID_RECEIVER)
        assert player.dlna_renderers == before
        player._on_state_changed.assert_not_called()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("method", ["enable_dlna_renderer", "disable_dlna_renderer"])
    @pytest.mark.parametrize(
        "reply",
        [FAILED, ApiResponse(parsed={"code": -1}, raw=None), ApiResponse(parsed=None, raw="unknown command")],
    )
    async def test_any_rejected_write_marks_the_list_due_without_a_request(self, mock_client, method, reply):
        player = await self._player_with_list(mock_client)
        player._last_dlna_out_check = 123.0
        mock_client._request = AsyncMock(return_value=reply)
        with pytest.raises(WiiMRequestError):
            await getattr(player, method)(FAKE_ID_RECEIVER)
        assert player._last_dlna_out_check == 0
        assert mock_client._request.await_count == 1

    @pytest.mark.asyncio
    async def test_failed_write_says_the_toggle_is_off(self, mock_client):
        player = await self._player_with_list(mock_client)
        mock_client._request = AsyncMock(return_value=FAILED)
        with pytest.raises(WiiMRequestError, match=r"^DLNA Out is turned off \("):
            await player.enable_dlna_renderer(FAKE_ID_RECEIVER)

    @pytest.mark.asyncio
    async def test_accepted_write_while_marked_off_corrects_enabled(self, mock_client):
        player = _make_player(mock_client)
        _route(mock_client, list_reply=FAILED, services_reply=SERVICES_OFF)
        await player._refresh_dlna_renderers()
        player._on_state_changed.reset_mock()
        _answer(mock_client, OK_REPLY)
        await player.enable_dlna_renderer(FAKE_ID_RECEIVER)
        assert player.dlna_out_enabled is True
        player._on_state_changed.assert_called_once()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("method", ["enable_dlna_renderer", "disable_dlna_renderer"])
    async def test_invalid_id_raises_value_error(self, mock_client, method):
        player = _make_player(mock_client)
        mock_client._request = AsyncMock()
        with pytest.raises(ValueError):
            await getattr(player, method)("1:2")
        mock_client._request.assert_not_awaited()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("method", ["enable_dlna_renderer", "disable_dlna_renderer"])
    async def test_unsupported_raises_and_sends_nothing(self, mock_client, method):
        player = _make_player(mock_client, supported=False)
        mock_client._request = AsyncMock()
        with pytest.raises(WiiMError, match="DLNA Out is not supported"):
            await getattr(player, method)(FAKE_ID_TV)
        mock_client._request.assert_not_awaited()


PLAIN_OK = ApiResponse(parsed=None, raw="OK")


class TestPlayerToggle:
    """set_dlna_out_enabled: the "Enable DLNA Out" toggle (ADR 026 section 8)."""

    async def _casting_player(self, mock_client):
        player = _make_player(mock_client)
        _answer(mock_client, LIST_ONE)
        await player._refresh_dlna_renderers()
        player._on_state_changed.reset_mock()
        player._last_dlna_out_check = 123.0
        player._last_audio_output_check = 123.0
        mock_client._request = AsyncMock(return_value=PLAIN_OK)
        return player

    async def _off_player(self, mock_client):
        player = _make_player(mock_client)
        _route(mock_client, list_reply=FAILED, services_reply=SERVICES_OFF)
        await player._refresh_dlna_renderers()
        assert player.dlna_out_enabled is False
        player._on_state_changed.reset_mock()
        player._last_dlna_out_check = 123.0
        player._last_audio_output_check = 123.0
        mock_client._request = AsyncMock(return_value=PLAIN_OK)
        return player

    @pytest.mark.asyncio
    async def test_off_updates_locally_notifies_and_sends_one_request(self, mock_client):
        player = await self._casting_player(mock_client)
        await player.set_dlna_out_enabled(False)
        mock_client._request.assert_awaited_once_with(ENDPOINT_TOGGLE_OFF)
        assert player.dlna_out_enabled is False
        assert player.dlna_renderers == ()
        player._on_state_changed.assert_called_once()

    @pytest.mark.asyncio
    async def test_off_marks_the_output_status_due_and_opens_no_window(self, mock_client):
        """Turning it off ends casting, so audiocast is re-read on the next refresh."""
        player = await self._casting_player(mock_client)
        before = time.time()
        await player.set_dlna_out_enabled(False)
        assert player._last_audio_output_check == 0
        assert player._last_dlna_out_check >= before  # nothing to read while off
        assert player._dlna_out_settle_until == 0

    @pytest.mark.asyncio
    async def test_on_updates_locally_notifies_and_sends_one_request(self, mock_client):
        player = await self._off_player(mock_client)
        await player.set_dlna_out_enabled(True)
        mock_client._request.assert_awaited_once_with(ENDPOINT_TOGGLE_ON)
        assert player.dlna_out_enabled is True
        assert player.dlna_renderers == ()  # the speaker lists them again a few seconds later
        player._on_state_changed.assert_called_once()

    @pytest.mark.asyncio
    async def test_on_marks_both_reads_due_and_opens_the_settling_window(self, mock_client):
        player = await self._off_player(mock_client)
        before = time.time()
        await player.set_dlna_out_enabled(True)
        assert player._last_dlna_out_check == 0
        assert player._last_audio_output_check == 0
        window = PollingStrategy.DLNA_OUT_SETTLE_WINDOW
        assert before + window <= player._dlna_out_settle_until <= time.time() + window

    @pytest.mark.asyncio
    async def test_off_closes_an_open_window(self, mock_client):
        player = await self._off_player(mock_client)
        await player.set_dlna_out_enabled(True)
        await player.set_dlna_out_enabled(False)
        assert player._dlna_out_settle_until == 0

    @pytest.mark.asyncio
    async def test_on_when_already_on_keeps_the_list_and_does_not_notify(self, mock_client):
        player = await self._casting_player(mock_client)
        await player.set_dlna_out_enabled(True)
        assert _selected(player) == {FAKE_ID_RECEIVER: True}
        player._on_state_changed.assert_not_called()
        assert player._dlna_out_settle_until > time.time()

    @pytest.mark.asyncio
    async def test_on_before_the_first_read_keeps_renderers_unknown(self, mock_client):
        player = _make_player(mock_client)
        mock_client._request = AsyncMock(return_value=PLAIN_OK)
        await player.set_dlna_out_enabled(True)
        assert player.dlna_out_enabled is True
        assert player.dlna_renderers is None

    @pytest.mark.asyncio
    @pytest.mark.parametrize("enabled", [True, False])
    @pytest.mark.parametrize("reply", [FAILED, ApiResponse(parsed=None, raw="unknown command")])
    async def test_rejected_write_leaves_state_and_marks_it_due(self, mock_client, enabled, reply):
        player = await self._casting_player(mock_client)
        mock_client._request = AsyncMock(return_value=reply)
        with pytest.raises(WiiMRequestError):
            await player.set_dlna_out_enabled(enabled)
        assert player.dlna_out_enabled is True
        assert _selected(player) == {FAKE_ID_RECEIVER: True}
        player._on_state_changed.assert_not_called()
        assert player._last_dlna_out_check == 0
        assert player._dlna_out_settle_until == 0
        assert mock_client._request.await_count == 1

    @pytest.mark.asyncio
    @pytest.mark.parametrize("enabled", [True, False])
    async def test_unsupported_raises_and_sends_nothing(self, mock_client, enabled):
        player = _make_player(mock_client, supported=False)
        mock_client._request = AsyncMock()
        with pytest.raises(WiiMError, match="not supported"):
            await player.set_dlna_out_enabled(enabled)
        mock_client._request.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_inconclusive_probe_still_sends(self, mock_client):
        player = _make_player(mock_client, supported=None)
        mock_client._request = AsyncMock(return_value=PLAIN_OK)
        await player.set_dlna_out_enabled(True)
        mock_client._request.assert_awaited_once_with(ENDPOINT_TOGGLE_ON)

    @pytest.mark.asyncio
    async def test_non_bool_raises_value_error_and_sends_nothing(self, mock_client):
        player = await self._casting_player(mock_client)
        mock_client._request = AsyncMock()
        with pytest.raises(ValueError):
            await player.set_dlna_out_enabled("off")  # type: ignore[arg-type]
        mock_client._request.assert_not_awaited()
        assert player.dlna_out_enabled is True

    @pytest.mark.asyncio
    async def test_list_read_in_flight_during_the_write_is_dropped(self, mock_client):
        """A list that was read before "off" was accepted must not bring the renderers back."""
        player = await self._casting_player(mock_client)

        async def request(endpoint, **kwargs):
            if endpoint == ENDPOINT_LIST:
                await player.set_dlna_out_enabled(False)  # the write lands while the read is in flight
                return ApiResponse(parsed=LIST_ONE, raw=None)
            return PLAIN_OK

        mock_client._request = AsyncMock(side_effect=request)
        await player._refresh_dlna_renderers()
        assert player.dlna_out_enabled is False
        assert player.dlna_renderers == ()

    @pytest.mark.asyncio
    async def test_resume_after_on_is_read_from_the_speaker(self, mock_client):
        """The speaker lists the renderer again, still selected; pywiim only reads that."""
        player = await self._off_player(mock_client)
        await player.set_dlna_out_enabled(True)
        _route(mock_client, list_reply=LIST_EMPTY, services_reply=SERVICES_ON)
        await player._refresh_dlna_renderers()
        assert player.dlna_renderers == ()
        _route(mock_client, list_reply=LIST_ONE, services_reply=SERVICES_ON)
        await player._refresh_dlna_renderers()
        assert _selected(player) == {FAKE_ID_RECEIVER: True}


class TestPollingStrategy:
    def test_settling_window_is_30_seconds(self):
        assert PollingStrategy.DLNA_OUT_SETTLE_WINDOW == 30.0

    def test_every_60_seconds(self):
        strategy = PollingStrategy({})
        assert strategy.should_fetch_dlna_out(0, True, now=1000.0) is True
        assert strategy.should_fetch_dlna_out(1000.0 - 59, True, now=1000.0) is False
        assert strategy.should_fetch_dlna_out(1000.0 - 60, True, now=1000.0) is True

    def test_disabled_toggle_is_rechecked_every_5_minutes(self):
        strategy = PollingStrategy({})
        assert strategy.DLNA_OUT_DISABLED_INTERVAL == 300.0
        assert strategy.should_fetch_dlna_out(1000.0 - 60, True, enabled=False, now=1000.0) is False
        assert strategy.should_fetch_dlna_out(1000.0 - 299, True, enabled=False, now=1000.0) is False
        assert strategy.should_fetch_dlna_out(1000.0 - 300, True, enabled=False, now=1000.0) is True
        assert strategy.should_fetch_dlna_out(0, True, enabled=False, now=1000.0) is True

    @pytest.mark.parametrize("enabled", [True, None])
    def test_enabled_or_unknown_stays_on_60_seconds(self, enabled):
        strategy = PollingStrategy({})
        assert strategy.should_fetch_dlna_out(1000.0 - 60, True, enabled=enabled, now=1000.0) is True
        assert strategy.should_fetch_dlna_out(1000.0 - 59, True, enabled=enabled, now=1000.0) is False

    def test_unsupported_never_fetches(self):
        strategy = PollingStrategy({})
        assert strategy.should_fetch_dlna_out(0, False) is False
        assert strategy.should_fetch_dlna_out(None, True) is True  # type: ignore[arg-type]


class TestDiagnostics:
    @pytest.mark.asyncio
    async def test_diagnostics_include_renderers_with_masked_ids(self, mock_client):
        from pywiim.player.diagnostics import DiagnosticsCollector

        player = _make_player(mock_client)
        _answer(mock_client, LIST_TWO_SELECTED)
        await player._refresh_dlna_renderers()
        mock_client.get_device_info_model = AsyncMock(return_value=DeviceInfo.model_validate(STATUS_EX_WIIM))

        report = await DiagnosticsCollector(player).get_diagnostics()

        section = report["dlna_out"]
        assert section["supported"] is True
        assert [r["name"] for r in section["renderers"]] == ["Office PC", "Living Room"]
        assert all(r["id"] == "X" * len(FAKE_ID_PC) for r in section["renderers"])
        assert "audio_cast_active" in section
        assert section["enabled"] is True
        dumped = str(report)
        assert FAKE_ID_PC not in dumped and FAKE_ID_RECEIVER not in dumped
        assert "volume" not in str(section)

    @pytest.mark.asyncio
    async def test_diagnostics_omit_section_when_unsupported(self, mock_client):
        from pywiim.player.diagnostics import DiagnosticsCollector

        player = _make_player(mock_client, supported=False)
        mock_client.get_device_info_model = AsyncMock(return_value=DeviceInfo.model_validate(STATUS_EX_WIIM))
        report = await DiagnosticsCollector(player).get_diagnostics()
        assert "dlna_out" not in report

    @pytest.mark.asyncio
    async def test_diagnostics_omit_section_before_first_read(self, mock_client):
        from pywiim.player.diagnostics import DiagnosticsCollector

        player = _make_player(mock_client)
        mock_client.get_device_info_model = AsyncMock(return_value=DeviceInfo.model_validate(STATUS_EX_WIIM))
        report = await DiagnosticsCollector(player).get_diagnostics()
        assert "dlna_out" not in report

    @pytest.mark.asyncio
    async def test_diagnostics_show_the_toggle_off(self, mock_client):
        from pywiim.player.diagnostics import DiagnosticsCollector

        player = _make_player(mock_client)
        _route(mock_client, list_reply=FAILED, services_reply=SERVICES_OFF)
        await player._refresh_dlna_renderers()
        mock_client.get_device_info_model = AsyncMock(return_value=DeviceInfo.model_validate(STATUS_EX_WIIM))
        section = (await DiagnosticsCollector(player).get_diagnostics())["dlna_out"]
        assert (section["supported"], section["enabled"], section["renderers"]) == (True, False, [])
