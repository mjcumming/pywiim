"""Player-level tests for DLNA Out: cached renderers, refresh helper, enable/disable, diagnostics."""

from __future__ import annotations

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
    FAKE_ID_PC,
    FAKE_ID_RECEIVER,
    FAKE_ID_TV,
    LIST_EMPTY,
    LIST_NONE_SELECTED,
    LIST_ONE,
    LIST_TWO_SELECTED,
    OK_REPLY,
    STATUS_EX_WIIM,
)


def _make_player(mock_client, *, supported=True):
    type(mock_client).capabilities = PropertyMock(return_value={"supports_dlna_out": supported})
    player = Player(mock_client)
    player._on_state_changed = MagicMock()
    return player


def _answer(mock_client, body):
    mock_client._request = AsyncMock(return_value=ApiResponse(parsed=body, raw=None))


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


class TestPollingStrategy:
    def test_every_60_seconds(self):
        strategy = PollingStrategy({})
        assert strategy.should_fetch_dlna_out(0, True, now=1000.0) is True
        assert strategy.should_fetch_dlna_out(1000.0 - 59, True, now=1000.0) is False
        assert strategy.should_fetch_dlna_out(1000.0 - 60, True, now=1000.0) is True

    def test_no_separate_idle_interval(self):
        assert not hasattr(PollingStrategy, "DLNA_OUT_IDLE_INTERVAL")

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
