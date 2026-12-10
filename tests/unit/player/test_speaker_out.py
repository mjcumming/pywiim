"""WiiM Sound / Sound Lite speaker output (wiim #270).

Sound Lite and Amp Ultra report hardware=7 for Speaker Out. A WiiM Amp on
firmware 5.0 reports the speakers as AUX with devName "Speaker Out" and
hardware=2. Bluetooth Out is source=1, not a different sound-card row.
"""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from pywiim.models import DeviceInfo, SoundCardModeSupport
from pywiim.player import Player


def _row(mode: str, dev_name: str | None = None) -> SoundCardModeSupport:
    payload: dict[str, object] = {"index": 1, "mode": mode}
    if dev_name is not None:
        payload["soundCard"] = {"devName": dev_name}
    return SoundCardModeSupport.model_validate(payload)


def _sound_lite(mock_client) -> Player:
    player = Player(mock_client)
    player._device_info = DeviceInfo(uuid="test", model="WiiM_Sound_Lite_V2")
    mock_client._capabilities["supports_audio_output"] = True
    return player


class TestSoundLiteOutputModes:
    """Catalog and current-mode mapping for WiiM Sound Lite."""

    def test_available_output_modes_is_speaker_out(self, mock_client):
        """Sound Lite must not inherit the generic Line/Optical/Coax list."""
        player = _sound_lite(mock_client)

        assert player.available_output_modes == ["Speaker Out"]
        assert "Line Out" not in player.available_output_modes
        assert "Optical Out" not in player.available_output_modes
        assert "Coax Out" not in player.available_output_modes
        assert "HDMI Out" not in player.available_output_modes
        assert "Bluetooth Out" not in player.available_output_modes

    def test_available_output_modes_wiim_sound(self, mock_client):
        """WiiM Sound is the same speaker product class."""
        player = Player(mock_client)
        player._device_info = DeviceInfo(uuid="test", model="WiiM Sound")
        mock_client._capabilities["supports_audio_output"] = True

        assert player.available_output_modes == ["Speaker Out"]

    def test_speaker_out_hardware_7_source_0(self, mock_client):
        """hardware=7 source=0 is Speaker Out, not HDMI Out."""
        player = _sound_lite(mock_client)
        player._audio_output_status = {"hardware": "7", "source": "0"}

        assert player.audio_output_mode == "Speaker Out"

    def test_bluetooth_out_same_hardware_source_1(self, mock_client):
        """Bluetooth Out is source=1 on the same hardware=7 path."""
        player = _sound_lite(mock_client)
        player._audio_output_status = {"hardware": "7", "source": "1"}

        assert player.audio_output_mode == "Bluetooth Out"

    def test_amp_ultra_mode_7_is_speaker_out(self, mock_client):
        """Amp Ultra hardware=7 is the speakers. HDMI output has no captured row."""
        player = Player(mock_client)
        player._device_info = DeviceInfo(uuid="test", model="WiiM Amp Ultra")
        mock_client._capabilities["supports_audio_output"] = True
        player._audio_output_status = {"hardware": "7", "source": "0"}

        assert player.audio_output_mode == "Speaker Out"
        assert player.available_output_modes == ["Speaker Out"]

    @pytest.mark.asyncio
    async def test_select_speaker_out_sets_mode_7(self, mock_client):
        """Selecting Speaker Out disconnects BT then writes hardware mode 7."""
        player = _sound_lite(mock_client)
        player._audio_output_status = {"hardware": "7", "source": "1"}
        player.disconnect_bluetooth_device = AsyncMock()
        mock_client.set_audio_output_hardware_mode = AsyncMock()
        player.refresh = AsyncMock()

        await player.audio.select_output("Speaker Out")

        player.disconnect_bluetooth_device.assert_awaited_once()
        mock_client.set_audio_output_hardware_mode.assert_awaited_once_with(7)


class TestSoundCardOutputProbe:
    """getSoundCardModeSupportList replaces the model catalog when it has rows."""

    def test_pro_rows_are_the_option_list(self, mock_client):
        player = Player(mock_client)
        player._device_info = DeviceInfo(uuid="test", model="WiiM_Pro_with_gc4a")
        mock_client._capabilities["supports_audio_output"] = True
        player._sound_card_output_modes = [
            _row("AUDIO_OUTPUT_SPDIF_MODE"),
            _row("AUDIO_OUTPUT_AUX_MODE"),
            _row("AUDIO_OUTPUT_COAX_MODE"),
        ]

        assert player.available_output_modes == ["Optical Out", "Line Out", "Coax Out"]

    def test_speaker_row_on_a_pro_model_is_speaker_out(self, mock_client):
        """The device list wins over the Pro jack catalog."""
        player = Player(mock_client)
        player._device_info = DeviceInfo(uuid="test", model="WiiM Pro")
        mock_client._capabilities["supports_audio_output"] = True
        player._sound_card_output_modes = [_row("AUDIO_OUTPUT_SPEAKER_MODE")]
        player._audio_output_status = {"hardware": "7", "source": "0"}

        assert player.available_output_modes == ["Speaker Out"]
        assert player.audio_output_mode == "Speaker Out"

    def test_amp_without_a_probe_is_speaker_out(self, mock_client):
        player = Player(mock_client)
        player._device_info = DeviceInfo(uuid="test", model="WiiM_Amp_4layer")
        mock_client._capabilities["supports_audio_output"] = True
        player._audio_output_status = {"hardware": "7", "source": "0"}

        assert player.available_output_modes == ["Speaker Out"]
        assert player.audio_output_mode == "Speaker Out"

    def test_amp_ultra_without_a_probe_is_speaker_out(self, mock_client):
        player = Player(mock_client)
        player._device_info = DeviceInfo(uuid="test", model="WiiM Amp Ultra")
        mock_client._capabilities["supports_audio_output"] = True
        player._audio_output_status = {"hardware": "7", "source": "0"}

        assert player.audio_output_mode == "Speaker Out"
        assert player.available_output_modes == ["Speaker Out"]

    def test_amp_firmware_5_speaker_row_keeps_mode_2(self, mock_client):
        """WiiM_AMP Linkplay.5.0 reports AUX, devName Speaker Out, hardware 2."""
        player = Player(mock_client)
        player._device_info = DeviceInfo(uuid="test", model="WiiM Amp")
        mock_client._capabilities["supports_audio_output"] = True
        player._sound_card_output_modes = [_row("AUDIO_OUTPUT_AUX_MODE", "Speaker Out")]
        player._audio_output_status = {"hardware": "2", "source": "0"}

        assert player.available_output_modes == ["Speaker Out"]
        assert player.audio_output_mode == "Speaker Out"

    @pytest.mark.asyncio
    async def test_select_amp_firmware_5_speaker_sends_mode_2(self, mock_client):
        player = Player(mock_client)
        player._device_info = DeviceInfo(uuid="test", model="WiiM Amp")
        mock_client._capabilities["supports_audio_output"] = True
        player._sound_card_output_modes = [_row("AUDIO_OUTPUT_AUX_MODE", "Speaker Out")]
        player._audio_output_status = {"hardware": "2", "source": "0"}
        mock_client.set_audio_output_hardware_mode = AsyncMock()
        player.refresh = AsyncMock()

        await player.audio.select_output("Speaker Out")

        mock_client.set_audio_output_hardware_mode.assert_awaited_once_with(2)

    def test_amp_without_a_list_follows_the_current_mode(self, mock_client):
        """No list and hardware 2 must not offer a Speaker Out option that sends 7."""
        player = Player(mock_client)
        player._device_info = DeviceInfo(uuid="test", model="WiiM Amp")
        mock_client._capabilities["supports_audio_output"] = True
        player._audio_output_status = {"hardware": "2", "source": "0"}

        assert player.available_output_modes == ["Line Out"]
        assert player.audio_output_mode == "Line Out"

    def test_usb_dac_product_string_stays_usb_out(self, mock_client):
        player = Player(mock_client)
        player._device_info = DeviceInfo(uuid="test", model="WiiM Ultra")
        mock_client._capabilities["supports_audio_output"] = True
        player._sound_card_output_modes = [_row("AUDIO_OUTPUT_UAC_MODE", "Topping D70 at usb")]

        assert "USB Out" in player.available_output_modes
        assert "Topping D70 at usb" not in player.available_output_modes

    def test_coax_out_dev_name_uses_the_canonical_label(self, mock_client):
        player = Player(mock_client)
        player._device_info = DeviceInfo(uuid="test", model="WiiM Pro")
        mock_client._capabilities["supports_audio_output"] = True
        player._sound_card_output_modes = [_row("AUDIO_OUTPUT_COAX_MODE", "COAX Out")]

        assert player.available_output_modes == ["Coax Out"]

    def test_h50_lists_only_the_current_jack(self, mock_client):
        """The H50 answers the status read and not the mode list."""
        player = Player(mock_client)
        player._device_info = DeviceInfo(uuid="test", model="ARYLIC_H50")
        mock_client._capabilities["supports_audio_output"] = True
        player._sound_card_output_modes = []
        player._audio_output_status = {"hardware": "2", "source": "0"}

        assert player.available_output_modes == ["Line Out"]
        assert player.audio_output_mode == "Line Out"

    def test_unresolved_mode_7_without_a_catalog(self, mock_client):
        player = Player(mock_client)
        player._device_info = DeviceInfo(uuid="test", model="Some Speaker")
        mock_client._capabilities["supports_audio_output"] = True
        player._sound_card_output_modes = []
        player._audio_output_status = {"hardware": "7", "source": "0"}

        assert player.available_output_modes == []
        assert player.audio_output_mode is None
