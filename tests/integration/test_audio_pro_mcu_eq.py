"""Integration tests for MCU tone controls (night mode, bass, treble, sub level) on Audio Pro.

The write test changes night mode and bass, then restores the values it started with.

Run with:
    WIIM_TEST_DEVICE=<ip> WIIM_TEST_PORT=4443 pytest tests/integration/test_audio_pro_mcu_eq.py -v -m integration -s
"""

from __future__ import annotations

import os

import pytest

AUDIO_PRO_IP = os.getenv("WIIM_TEST_DEVICE", "")
AUDIO_PRO_PORT = int(os.getenv("WIIM_TEST_PORT", "4443"))

if not AUDIO_PRO_IP:
    pytest.skip("Set WIIM_TEST_DEVICE to an Audio Pro device IP to run these tests", allow_module_level=True)


@pytest.fixture
async def mcu_player():
    """Player for a device whose capability probe found the MCU tone registers."""
    from pywiim.client import WiiMClient
    from pywiim.player import Player

    client = WiiMClient(AUDIO_PRO_IP, port=AUDIO_PRO_PORT)
    try:
        await client.refresh_capabilities()
        player = Player(client)
        if not player.supports_mcu_eq:
            pytest.skip(f"supports_mcu_eq is {client.capabilities.get('supports_mcu_eq')!r} on this device")
        yield player
    finally:
        await client.close()


@pytest.mark.integration
@pytest.mark.asyncio
class TestAudioProMcuEq:
    async def test_read_status(self, mcu_player):
        status = await mcu_player.get_mcu_eq_status()
        print(f"\n  {status}")
        assert status is not None
        assert -5 <= status.bass <= 5 and -5 <= status.treble <= 5 and -5 <= status.sub_level <= 5

    async def test_write_and_restore(self, mcu_player):
        start = await mcu_player.get_mcu_eq_status()
        assert start is not None
        new_bass = -3 if start.bass != -3 else 2
        try:
            await mcu_player.set_night_mode(not start.night_mode)
            await mcu_player.set_mcu_bass(new_bass)
            assert mcu_player.night_mode is (not start.night_mode)
            assert mcu_player.mcu_bass == new_bass
        finally:
            await mcu_player.set_night_mode(start.night_mode)
            await mcu_player.set_mcu_bass(start.bass)
        end = await mcu_player.get_mcu_eq_status()
        assert end is not None and end.raw == start.raw
