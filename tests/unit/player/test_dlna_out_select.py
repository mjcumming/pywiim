"""DLNA Out in the output list (ADR 026): the current output while the speaker casts.

The speaker keeps reporting its hardware output while it casts and sets ``audiocast`` to 1. The
WiiM Home app shows "DLNA Out" as the active output in that case, the same way it shows
"Bluetooth Out" from ``source``.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, PropertyMock

import pytest

from pywiim.player import Player

LINE_OUT = {"hardware": "2", "source": "0", "audiocast": "0"}
CASTING = {"hardware": "2", "source": "0", "audiocast": "1"}
BLUETOOTH = {"hardware": "2", "source": "1", "audiocast": "0"}
BOTH = {"hardware": "2", "source": "1", "audiocast": "1"}

# Made-up Bluetooth sink; the address is not a real one.
BT_HISTORY = [{"name": "Kitchen Speaker", "ad": "00:00:00:00:00:01", "ct": 0, "role": "Audio Sink"}]
HARDWARE = ["Line Out", "Optical Out", "Coax Out"]


def _player(mock_client, status, *, bt_history=None):
    type(mock_client).capabilities = PropertyMock(
        return_value={"supports_audio_output": True, "supports_dlna_out": True}
    )
    player = Player(mock_client)
    player._audio_output_status = status
    player._bluetooth_history = bt_history or []
    return player


class TestCurrentOutput:
    @pytest.mark.parametrize("audiocast", ["1", 1])
    def test_casting_is_dlna_out(self, mock_client, audiocast):
        player = _player(mock_client, {"hardware": "2", "source": "0", "audiocast": audiocast})
        assert player.audio_output_mode == "DLNA Out"

    @pytest.mark.parametrize(
        "status",
        [LINE_OUT, {"hardware": "2", "source": "0", "audiocast": 0}, {"hardware": "2", "source": "0"}],
    )
    def test_not_casting_is_the_hardware_output(self, mock_client, status):
        assert _player(mock_client, status).audio_output_mode == "Line Out"

    def test_no_status_is_none(self, mock_client):
        assert _player(mock_client, None).audio_output_mode is None

    def test_bluetooth_keeps_precedence_when_both_flags_are_set(self, mock_client):
        """Never seen on a WiiM Pro Plus (the speaker clears one flag when the other is set); a safeguard."""
        assert _player(mock_client, BOTH).audio_output_mode == "Bluetooth Out"

    def test_bluetooth_alone_is_unchanged(self, mock_client):
        assert _player(mock_client, BLUETOOTH).audio_output_mode == "Bluetooth Out"

    def test_mode_number_stays_the_hardware_mode(self, mock_client):
        """DLNA Out has no hardware mode number."""
        assert _player(mock_client, CASTING).audio_output_mode_int == 2


class TestOutputList:
    def test_listed_last_while_casting(self, mock_client):
        player = _player(mock_client, CASTING, bt_history=BT_HISTORY)
        assert player.available_outputs == [*HARDWARE, "BT: Kitchen Speaker", "DLNA Out"]

    def test_not_listed_while_not_casting(self, mock_client):
        player = _player(mock_client, LINE_OUT, bt_history=BT_HISTORY)
        assert player.available_outputs == [*HARDWARE, "BT: Kitchen Speaker"]

    def test_not_listed_before_the_first_status_read(self, mock_client):
        assert _player(mock_client, None).available_outputs == HARDWARE

    def test_not_listed_while_dlna_out_is_turned_off(self, mock_client):
        """Turning DLNA Out off ends casting: the speaker then reports audiocast 0."""
        player = _player(mock_client, LINE_OUT)
        player._dlna_out_enabled = False
        player._dlna_renderers = ()
        assert "DLNA Out" not in player.available_outputs
        assert player.audio_output_mode == "Line Out"

    def test_the_current_output_is_always_in_the_list(self, mock_client):
        for status in (LINE_OUT, CASTING):
            player = _player(mock_client, status)
            assert player.audio_output_mode in player.available_outputs

    def test_hardware_modes_never_include_it(self, mock_client):
        assert _player(mock_client, CASTING).available_output_modes == HARDWARE


class TestSelectOutput:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("name", ["DLNA Out", "dlna out"])
    async def test_selecting_it_while_casting_sends_nothing(self, mock_client, name):
        player = _player(mock_client, CASTING)
        mock_client._request = AsyncMock()
        await player.select_output(name)
        mock_client._request.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_selecting_it_while_not_casting_is_an_error_and_sends_nothing(self, mock_client):
        player = _player(mock_client, LINE_OUT)
        mock_client._request = AsyncMock()
        with pytest.raises(ValueError, match="DLNA renderer"):
            await player.select_output("DLNA Out")
        mock_client._request.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_selecting_a_hardware_output_while_casting_sets_only_that_mode(self, mock_client):
        """The speaker ends casting by itself when a hardware output is set."""
        player = _player(mock_client, CASTING)
        player._audio_config.set_audio_output_mode = AsyncMock()
        player.disconnect_bluetooth_device = AsyncMock()
        await player.select_output("Line Out")
        player._audio_config.set_audio_output_mode.assert_awaited_once_with("Line Out")
        player.disconnect_bluetooth_device.assert_not_awaited()
