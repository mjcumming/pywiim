"""Player facade for MCU tone controls: capability gate, cache, setters."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from pywiim.exceptions import WiiMConnectionError, WiiMError
from pywiim.player import Player

REGISTERS = {"B": 1, "T": -2, "V": 0, "M": 0, "S": 3, "W": 2}


@pytest.fixture
def player(mock_client):
    p = Player(mock_client)
    p._on_state_changed = MagicMock()
    p.client._capabilities["supports_mcu_eq"] = True
    return p


class TestMcuEqPlayer:
    def test_supports_mcu_eq_follows_capabilities(self, player):
        assert player.supports_mcu_eq is True
        for value in (False, None):
            player.client._capabilities["supports_mcu_eq"] = value
            assert player.supports_mcu_eq is False

    def test_properties_are_none_before_first_read(self, player):
        assert player.mcu_eq_status is None
        assert player.mcu_bass is None
        assert player.night_mode is None

    @pytest.mark.asyncio
    async def test_get_status_fills_cache(self, player):
        player.client.get_mcu_eq_status_raw = AsyncMock(return_value=dict(REGISTERS))
        status = await player.get_mcu_eq_status()
        assert status is not None and status.treble == -2
        assert (player.mcu_bass, player.mcu_treble, player.mcu_sub_level, player.night_mode) == (1, -2, 3, False)

    @pytest.mark.asyncio
    async def test_setter_stores_readback_and_notifies(self, player):
        player._mcu_eq_status = dict(REGISTERS)
        player.client.set_night_mode = AsyncMock(return_value={**REGISTERS, "M": 1})
        await player.set_night_mode(True)
        player.client.set_night_mode.assert_awaited_once_with(True)
        assert player.night_mode is True
        player._on_state_changed.assert_called_once()

    @pytest.mark.asyncio
    async def test_partial_readback_merges_into_cache(self, player):
        player._mcu_eq_status = dict(REGISTERS)
        player.client.set_mcu_bass = AsyncMock(return_value={"B": -4})
        await player.set_mcu_bass(-4)
        assert player.mcu_bass == -4
        assert player.mcu_treble == -2
        assert player.mcu_eq_status is not None

    @pytest.mark.asyncio
    async def test_partial_cache_has_no_status(self, player):
        player.client.set_mcu_treble = AsyncMock(return_value={"T": 2})
        await player.set_mcu_treble(2)
        assert player.mcu_treble == 2
        assert player.mcu_eq_status is None

    @pytest.mark.asyncio
    @pytest.mark.parametrize("supported", [False, None])
    async def test_setters_refuse_without_capability(self, player, supported):
        player.client._capabilities["supports_mcu_eq"] = supported
        player.client.set_night_mode = AsyncMock()
        with pytest.raises(WiiMError):
            await player.set_night_mode(True)
        player.client.set_night_mode.assert_not_called()

    @pytest.mark.asyncio
    async def test_get_status_skips_device_without_capability(self, player):
        player.client._capabilities["supports_mcu_eq"] = False
        player.client.get_mcu_eq_status_raw = AsyncMock()
        assert await player.get_mcu_eq_status() is None
        player.client.get_mcu_eq_status_raw.assert_not_called()

    @pytest.mark.asyncio
    async def test_failed_write_forces_a_reread(self, player):
        player._mcu_eq_status = dict(REGISTERS)
        player._last_mcu_eq_check = 12345.0
        player.client.set_mcu_bass = AsyncMock(side_effect=WiiMConnectionError("readback reset"))
        with pytest.raises(WiiMConnectionError):
            await player.set_mcu_bass(2)
        assert player._last_mcu_eq_check == 0
        assert player.mcu_bass == 1
        player._on_state_changed.assert_not_called()
