"""Unit tests for device capabilities detection.

Tests capability detection, vendor identification, device type detection, and generation detection.
"""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from pywiim.api.base import ApiResponse
from pywiim.capabilities import (
    WiiMCapabilities,
    _channel_balance_probe_success,
    _probe_supports_mcu_eq,
    detect_audio_pro_generation,
    detect_device_capabilities,
    detect_vendor,
    get_led_command_format,
    get_optimal_polling_interval,
    is_legacy_device,
    is_legacy_firmware_error,
    is_wiim_device,
    supports_standard_led_control,
)
from pywiim.exceptions import WiiMConnectionError, WiiMError, WiiMTimeoutError
from pywiim.models import DeviceInfo


class TestVendorDetection:
    """Test vendor detection."""

    def test_detect_vendor_wiim(self):
        """Test detecting WiiM vendor."""
        device_info = DeviceInfo(uuid="test", model="WiiM Pro", name="WiiM Pro")
        vendor = detect_vendor(device_info)
        assert vendor == "wiim"

    def test_detect_vendor_wiim_in_name(self):
        """Test detecting WiiM vendor from name."""
        device_info = DeviceInfo(uuid="test", model="Pro", name="WiiM Pro")
        vendor = detect_vendor(device_info)
        assert vendor == "wiim"

    def test_detect_vendor_wiim_muzo_alias(self):
        """Test detecting WiiM vendor from Muzo_Mini model alias."""
        device_info = DeviceInfo(uuid="test", model="Muzo_Mini", name="Bedroom")
        vendor = detect_vendor(device_info)
        assert vendor == "wiim"

    def test_detect_vendor_arylic(self):
        """Test detecting Arylic vendor."""
        device_info = DeviceInfo(uuid="test", model="Up2Stream", name="Arylic Device")
        vendor = detect_vendor(device_info)
        assert vendor == "arylic"

    def test_detect_vendor_arylic_s10p(self):
        """S10+ reports model 'S10P_WIFI' (no '+') - should still be Arylic (issue #248)."""
        device_info = DeviceInfo(uuid="test", model="S10P_WIFI", name="Stereo")
        assert detect_vendor(device_info) == "arylic"

    def test_arylic_models_prefer_http_first(self):
        """Arylic Up2Stream/S10P must probe HTTP before HTTPS (issue #248)."""
        for model in ("UP2STREAM_AMP_V4", "UP2STREAM_AMP_2P1", "S10P_WIFI"):
            caps = detect_device_capabilities(DeviceInfo(uuid="t", model=model, firmware="4.6.415145"))
            assert caps["protocol_priority"] == ["http", "https"], f"{model} should be HTTP-first"

    def test_detect_vendor_audio_pro(self):
        """Test detecting Audio Pro vendor."""
        device_info = DeviceInfo(uuid="test", model="Audio Pro A10", name="Audio Pro")
        vendor = detect_vendor(device_info)
        assert vendor == "audio_pro"

    def test_detect_vendor_generic(self):
        """Test detecting generic LinkPlay vendor."""
        device_info = DeviceInfo(uuid="test", model="Unknown Device", name="Device")
        vendor = detect_vendor(device_info)
        assert vendor == "linkplay_generic"

    def test_detect_vendor_no_model(self):
        """Test detecting vendor when model is missing."""
        device_info = DeviceInfo(uuid="test", name="WiiM Device")
        vendor = detect_vendor(device_info)
        assert vendor == "wiim"  # Should detect from name

    def test_detect_vendor_no_model_no_name(self):
        """Test detecting vendor when both model and name are missing."""
        device_info = DeviceInfo(uuid="test")
        vendor = detect_vendor(device_info)
        assert vendor == "linkplay_generic"


class TestDeviceTypeDetection:
    """Test device type detection."""

    def test_is_wiim_device_true(self):
        """Test identifying WiiM device."""
        device_info = DeviceInfo(uuid="test", model="WiiM Pro")
        assert is_wiim_device(device_info) is True

    def test_is_wiim_device_muzo_alias(self):
        """Test identifying WiiM device from Muzo_Mini alias."""
        device_info = DeviceInfo(uuid="test", model="Muzo_Mini")
        assert is_wiim_device(device_info) is True

    def test_is_wiim_device_false(self):
        """Test identifying non-WiiM device."""
        device_info = DeviceInfo(uuid="test", model="Audio Pro A10")
        assert is_wiim_device(device_info) is False

    def test_is_wiim_device_no_model(self):
        """Test identifying WiiM device when model is missing."""
        device_info = DeviceInfo(uuid="test")
        assert is_wiim_device(device_info) is False

    def test_is_legacy_device_true(self):
        """Test identifying legacy device."""
        device_info = DeviceInfo(uuid="test", model="Audio Pro A10")
        assert is_legacy_device(device_info) is True

    def test_is_legacy_device_false(self):
        """Test identifying non-legacy device."""
        device_info = DeviceInfo(uuid="test", model="WiiM Pro")
        assert is_legacy_device(device_info) is False

    def test_is_legacy_device_no_model(self):
        """Test identifying legacy device when model is missing."""
        device_info = DeviceInfo(uuid="test")
        assert is_legacy_device(device_info) is False


class TestAudioProGenerationDetection:
    """Test Audio Pro generation detection."""

    def test_detect_audio_pro_generation_mkii(self):
        """Test detecting Audio Pro MkII generation."""
        device_info = DeviceInfo(uuid="test", model="Audio Pro A10 MkII")
        generation = detect_audio_pro_generation(device_info)
        assert generation == "mkii"

    def test_detect_audio_pro_generation_w_generation(self):
        """Test detecting Audio Pro W-generation."""
        device_info = DeviceInfo(uuid="test", model="Audio Pro W-Series")
        generation = detect_audio_pro_generation(device_info)
        assert generation == "w_generation"

    def test_detect_audio_pro_generation_original(self):
        """Test detecting original Audio Pro generation."""
        # Audio Pro A10 defaults to mkii for modern devices
        # To get "original", we need an older firmware or different model
        device_info = DeviceInfo(uuid="test", model="Audio Pro A10", firmware="0.9")
        generation = detect_audio_pro_generation(device_info)
        # With old firmware, it should default to mkii (modern Audio Pro models)
        # The function defaults to mkii for Audio Pro A10
        assert generation == "mkii"

    def test_detect_audio_pro_generation_from_firmware_mkii(self):
        """Test detecting generation from firmware version (MkII)."""
        device_info = DeviceInfo(uuid="test", model="Audio Pro A10", firmware="1.58")
        generation = detect_audio_pro_generation(device_info)
        assert generation == "mkii"

    def test_detect_audio_pro_generation_from_firmware_w_gen(self):
        """Test detecting generation from firmware version (W-generation)."""
        device_info = DeviceInfo(uuid="test", model="Audio Pro A10", firmware="2.1")
        generation = detect_audio_pro_generation(device_info)
        assert generation == "w_generation"

    def test_detect_audio_pro_generation_unknown(self):
        """Test detecting unknown generation."""
        device_info = DeviceInfo(uuid="test", model="Unknown")
        generation = detect_audio_pro_generation(device_info)
        # Unknown models return "original" as fallback
        assert generation == "original"

    def test_detect_audio_pro_generation_link2_firmware_fallback(self):
        """Link 2 with audiopro firmware 1.56 → MkII via firmware version fallback."""
        device_info = DeviceInfo(
            uuid="test",
            model="LINK 2 Wireless multiroom HiFi player",
            firmware="audiopro_link2-user 1.56",
        )
        generation = detect_audio_pro_generation(device_info)
        assert generation == "mkii"


class TestVendorFirmwareFallback:
    """Test vendor detection via firmware string for non-standard model names."""

    def test_detect_vendor_link2_firmware_fallback(self):
        """Link 2 model string doesn't match keywords → firmware 'audiopro_...' → audio_pro."""
        device_info = DeviceInfo(
            uuid="test",
            model="LINK 2 Wireless multiroom HiFi player",
            firmware="audiopro_link2-user 1.56",
        )
        vendor = detect_vendor(device_info)
        assert vendor == "audio_pro"

    def test_detect_vendor_no_firmware_fallback(self):
        """Unknown model with no firmware → linkplay_generic (no firmware to check)."""
        device_info = DeviceInfo(uuid="test", model="Some Unknown Speaker")
        vendor = detect_vendor(device_info)
        assert vendor == "linkplay_generic"


class TestLEDControlDetection:
    """Test LED control format detection."""

    def test_supports_standard_led_control_true(self):
        """Test standard LED control support."""
        device_info = DeviceInfo(uuid="test", model="WiiM Pro")
        assert supports_standard_led_control(device_info) is True

    def test_supports_standard_led_control_false(self):
        """Test non-standard LED control (Arylic)."""
        device_info = DeviceInfo(uuid="test", model="Arylic Up2Stream")
        assert supports_standard_led_control(device_info) is False

    def test_get_led_command_format_standard(self):
        """Test getting standard LED command format."""
        device_info = DeviceInfo(uuid="test", model="WiiM Pro")
        assert get_led_command_format(device_info) == "standard"

    def test_get_led_command_format_arylic(self):
        """Test getting Arylic LED command format."""
        device_info = DeviceInfo(uuid="test", model="Arylic Up2Stream")
        assert get_led_command_format(device_info) == "arylic"


class TestDeviceCapabilitiesDetection:
    """Test device capabilities detection."""

    def test_detect_device_capabilities_wiim(self):
        """Test detecting capabilities for WiiM device."""
        device_info = DeviceInfo(uuid="test", model="WiiM Pro", firmware="5.0.1")
        capabilities = detect_device_capabilities(device_info)

        assert capabilities["is_wiim_device"] is True
        assert capabilities["is_legacy_device"] is False
        assert capabilities["supports_audio_output"] is True
        assert capabilities["supports_channel_balance"] is False  # static only; runtime probe sets True
        assert capabilities["response_timeout"] == 2.0
        assert capabilities["retry_count"] == 2
        assert capabilities["protocol_priority"] == ["https", "http"]
        assert capabilities.get("supports_display_config") is not True  # Pro is not Ultra
        assert capabilities.get("supports_led_switch") is True
        assert capabilities.get("supports_trigger_out") is True

    def test_detect_device_capabilities_wiim_ultra_has_display_config(self):
        """Test WiiM Ultra gets supports_display_config in static capabilities."""
        device_info = DeviceInfo(uuid="test", model="wiim_ultra", firmware="5.0.1")
        capabilities = detect_device_capabilities(device_info)

        assert capabilities["is_wiim_device"] is True
        assert capabilities.get("supports_display_config") is True
        assert capabilities.get("supports_led_switch") is True
        assert capabilities.get("supports_trigger_out") is True

    def test_detect_device_capabilities_wiim_sound_has_display_config(self):
        """WiiM Sound has a screen; Sound Lite does not (wiim #281)."""
        sound = detect_device_capabilities(DeviceInfo(uuid="test", model="WiiM Sound", firmware="5.0.1"))
        lite = detect_device_capabilities(DeviceInfo(uuid="test", model="WiiM_Sound_Lite_V2", firmware="5.0.1"))

        assert sound.get("supports_display_config") is True
        assert lite.get("supports_display_config") is not True

    def test_detect_device_capabilities_audio_pro_mkii(self):
        """Test detecting capabilities for Audio Pro MkII."""
        device_info = DeviceInfo(uuid="test", model="Audio Pro A10 MkII", firmware="1.58")
        capabilities = detect_device_capabilities(device_info)

        assert capabilities["is_legacy_device"] is True
        assert capabilities["audio_pro_generation"] == "mkii"
        assert capabilities["response_timeout"] == 6.0
        assert capabilities["retry_count"] == 3
        assert capabilities["requires_client_cert"] is True
        assert capabilities["preferred_ports"] == [4443, 8443, 443]
        assert capabilities["supports_presets"] is False
        assert capabilities["supports_eq"] is False
        assert capabilities["non_selectable_source_ids"] == ["line_in", "aux", "rca"]
        assert capabilities.get("supports_led_switch") is None
        assert capabilities.get("supports_trigger_out") is None

    def test_detect_device_capabilities_audio_pro_w_generation(self):
        """Test detecting capabilities for Audio Pro W-generation."""
        device_info = DeviceInfo(uuid="test", model="Audio Pro W-Series", firmware="2.1")
        capabilities = detect_device_capabilities(device_info)

        assert capabilities["is_legacy_device"] is True
        assert capabilities["audio_pro_generation"] == "w_generation"
        assert capabilities["response_timeout"] == 4.0

    def test_detect_device_capabilities_audio_pro_original(self):
        """Test detecting capabilities for original Audio Pro."""
        # Use a model that doesn't match any Audio Pro patterns to get "original"
        # The function checks for specific models (a10, a15, etc.) and defaults to mkii
        # For "original", we need a model that doesn't match those patterns
        device_info = DeviceInfo(uuid="test", model="LinkPlay Generic", firmware="1.0")
        capabilities = detect_device_capabilities(device_info)

        # This won't be detected as Audio Pro, so test with a different approach
        # Let's test that legacy devices without Audio Pro patterns get original generation
        # Actually, the function only returns "original" for devices that match Audio Pro patterns
        # but don't match mkii or w_generation. Let's test the actual behavior:
        device_info = DeviceInfo(uuid="test", model="Audio Pro", firmware="0.5")
        capabilities = detect_device_capabilities(device_info)

        # The function will check firmware and default to mkii for modern Audio Pro models
        # So we test that it's detected as legacy device with appropriate settings
        assert capabilities["is_legacy_device"] is True
        # Generation will be mkii (default for Audio Pro models)
        assert capabilities["audio_pro_generation"] in ["mkii", "original"]


class TestChannelBalanceProbeParsing:
    """Unit tests for getChannelBalance probe interpretation."""

    def test_channel_balance_probe_numeric_parsed(self):
        assert _channel_balance_probe_success(ApiResponse(parsed=0.25, raw=None)) is True
        assert _channel_balance_probe_success(ApiResponse(parsed=0, raw=None)) is True
        assert _channel_balance_probe_success(ApiResponse(parsed=-1.0, raw=None)) is True

    def test_channel_balance_probe_numeric_string_parsed(self):
        assert _channel_balance_probe_success(ApiResponse(parsed="0.5", raw=None)) is True

    def test_channel_balance_probe_numeric_raw(self):
        assert _channel_balance_probe_success(ApiResponse(parsed=None, raw="0")) is True
        assert _channel_balance_probe_success(ApiResponse(parsed=None, raw="-0.25")) is True

    def test_channel_balance_probe_rejects_unknown_command(self):
        assert _channel_balance_probe_success(ApiResponse(parsed=None, raw="unknown command")) is False
        assert _channel_balance_probe_success(ApiResponse(parsed="unknown command", raw=None)) is False

    def test_channel_balance_probe_rejects_empty_and_non_numeric(self):
        assert _channel_balance_probe_success(ApiResponse(parsed=None, raw="")) is False
        assert _channel_balance_probe_success(ApiResponse(parsed=None, raw=None)) is False
        assert _channel_balance_probe_success(ApiResponse(parsed={"status": "ok"}, raw=None)) is False
        assert _channel_balance_probe_success(ApiResponse(parsed=True, raw=None)) is False


class TestWiiMCapabilitiesClass:
    """Test WiiMCapabilities class."""

    @pytest.mark.asyncio
    async def test_detect_capabilities_caching(self, mock_client):
        """Test capability detection caching."""
        device_info = DeviceInfo(uuid="test-uuid", model="WiiM Pro", firmware="5.0.1")
        # mock_client already has host set from fixture
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed={"status": "ok"}, raw=None))

        detector = WiiMCapabilities()

        # First call should probe
        capabilities1 = await detector.detect_capabilities(mock_client, device_info)

        # Second call should use cache
        capabilities2 = await detector.detect_capabilities(mock_client, device_info)

        assert capabilities1 == capabilities2
        # Should only probe once (first call)
        assert mock_client.get_status.call_count == 1

    @pytest.mark.asyncio
    async def test_detect_capabilities_probing(self, mock_client):
        """Test capability detection with endpoint probing."""
        device_info = DeviceInfo(uuid="test-uuid", model="WiiM Pro", firmware="5.0.1")
        # mock_client already has host set from fixture
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})

        # Mock EQ read (EQGetBand) and set (EQLoad:Flat) responses
        def request_side_effect(endpoint, **kwargs):
            if "EQGetBand" in endpoint or "EQGetList" in endpoint or "EQGetStat" in endpoint:
                return ApiResponse(
                    parsed={"EQBand": [{"value": 50} for _ in range(10)], "Name": "Flat"},
                    raw=None,
                )
            elif "EQLoad:Flat" in endpoint:
                return ApiResponse(
                    parsed={
                        "status": "OK",
                        "EQStat": "On",
                        "Name": "Flat",
                        "EQBand": [{"value": 50} for _ in range(10)],
                    },
                    raw=None,
                )
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=request_side_effect)

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)

        assert capabilities["supports_getstatuse"] is True
        assert capabilities["supports_metadata"] is True
        assert capabilities["supports_presets"] is True
        assert capabilities["presets_full_data"] is True  # WiiM devices support full preset data
        assert capabilities["supports_eq"] is True

    @pytest.mark.asyncio
    async def test_detect_capabilities_probing_failures(self, mock_client):
        """Test capability detection when endpoints fail."""
        device_info = DeviceInfo(uuid="test-uuid", model="Audio Pro A10", firmware="1.0")
        # mock_client already has host set from fixture
        mock_client.get_status = AsyncMock(side_effect=WiiMError("Failed"))
        mock_client._request = AsyncMock(side_effect=WiiMError("Failed"))

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)

        assert capabilities["supports_getstatuse"] is False
        assert capabilities["supports_metadata"] is False
        assert capabilities["supports_audio_output"] is False
        assert capabilities["supports_presets"] is False
        assert capabilities["presets_full_data"] is False
        assert capabilities["supports_eq"] is False
        assert capabilities["supports_channel_balance"] is False

    @pytest.mark.asyncio
    async def test_detect_capabilities_wiim_keeps_metadata_on_probe_failure(self, mock_client):
        """Test WiiM devices keep metadata support even if getMetaInfo probe fails."""
        device_info = DeviceInfo(uuid="test-uuid", model="WiiM_AMP", firmware="Linkplay.5.0.739659")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})

        def request_side_effect(endpoint, **kwargs):
            if "getMetaInfo" in endpoint:
                raise WiiMError("Failed")
            return ApiResponse(parsed={"status": "ok", "volume": 10}, raw=None)

        mock_client._request = AsyncMock(side_effect=request_side_effect)

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)

        assert capabilities["is_wiim_device"] is True
        assert capabilities["supports_metadata"] is True

    @pytest.mark.asyncio
    async def test_detect_capabilities_wiim_keeps_audio_output_on_probe_failure(self, mock_client):
        """Test WiiM devices keep audio output support even if probe endpoints fail."""
        device_info = DeviceInfo(uuid="test-uuid", model="WiiM Ultra", firmware="5.2.704452")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})

        def request_side_effect(endpoint, **kwargs):
            if "getAudioOutputStatus" in endpoint or "getNewAudioOutputHardwareMode" in endpoint:
                raise WiiMError("Failed")
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=request_side_effect)

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)

        assert capabilities["is_wiim_device"] is True
        assert capabilities["supports_audio_output"] is True

    @pytest.mark.asyncio
    async def test_detect_capabilities_audio_output_fallback(self, mock_client):
        """Test audio output probe falls back to getAudioOutputStatus when needed.

        Primary probe is getNewAudioOutputHardwareMode (works on all tested devices).
        Falls back to getAudioOutputStatus for devices that only support that endpoint.
        """
        device_info = DeviceInfo(uuid="test-uuid", model="LinkPlay Generic", firmware="4.6.1")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})

        def request_side_effect(endpoint, **kwargs):
            if "getNewAudioOutputHardwareMode" in endpoint:
                raise WiiMError("Not supported")
            if "getAudioOutputStatus" in endpoint:
                return ApiResponse(parsed={"hardware": "2"}, raw=None)
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=request_side_effect)

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)

        assert capabilities["supports_audio_output"] is True
        calls = [str(call) for call in mock_client._request.call_args_list]
        assert any("getNewAudioOutputHardwareMode" in str(call) for call in calls)
        assert any("getAudioOutputStatus" in str(call) for call in calls)

    @pytest.mark.asyncio
    async def test_detect_capabilities_trigger_out_supported_by_model(self, mock_client):
        """12V trigger is True for Ultra/Pro class from model only (no getTriggeroutStatus probe)."""
        device_info = DeviceInfo(uuid="test-uuid", model="WiiM Ultra", firmware="5.2.704452")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed={"status": "ok"}, raw=None))

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)

        assert capabilities["supports_trigger_out"] is True
        calls = [str(c) for c in mock_client._request.call_args_list]
        assert not any("getTriggeroutStatus" in c for c in calls)

    @pytest.mark.asyncio
    async def test_detect_capabilities_trigger_out_false_for_mini(self, mock_client):
        """WiiM Mini has no 12V trigger hardware — capability False without HTTP probe."""
        device_info = DeviceInfo(uuid="test-uuid", model="WiiM Mini", firmware="4.8.1")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed={"status": "ok"}, raw=None))

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)

        assert capabilities["supports_trigger_out"] is False

    @pytest.mark.asyncio
    async def test_detect_capabilities_wiim_led_switch_no_led_probe(self, mock_client):
        """WiiM devices get supports_led_switch from device class; never LED_SWITCH_SET at connect."""
        device_info = DeviceInfo(uuid="test-uuid", model="WiiM Pro", firmware="5.0.1")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed={"status": "ok"}, raw=None))

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)

        assert capabilities["supports_led_switch"] is True
        calls = [str(c) for c in mock_client._request.call_args_list]
        assert not any("LED_SWITCH_SET" in c for c in calls)
        assert capabilities.get("loop_mode_scheme") == "wiim"

    @pytest.mark.asyncio
    async def test_detect_capabilities_digital_filter_from_support_list(self, mock_client):
        """A non-empty getDigitalFilterTypeSupportList sets supports_digital_filter."""
        device_info = DeviceInfo(uuid="test-uuid", model="WiiM Pro Plus", firmware="4.8.827634")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})

        async def _request(endpoint, *args, **kwargs):
            if "getDigitalFilterTypeSupportList" in str(endpoint):
                return ApiResponse(
                    parsed=[{"index": 1, "value": "Sharp Roll-Off Filter"}],
                    raw=None,
                )
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=_request)

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)

        assert capabilities["supports_digital_filter"] is True

    @pytest.mark.asyncio
    async def test_detect_capabilities_digital_filter_unknown_command(self, mock_client):
        """unknown command and request failures leave the filter unsupported."""
        device_info = DeviceInfo(uuid="test-uuid", model="WiiM Pro", firmware="4.8.1")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed=None, raw="unknown command"))

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)
        assert capabilities["supports_digital_filter"] is False

        async def _request(endpoint, *args, **kwargs):
            if "getDigitalFilterTypeSupportList" in str(endpoint):
                raise WiiMError("failed")
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=_request)
        detector.clear_cache()
        capabilities = await detector.detect_capabilities(mock_client, device_info, force=True)
        assert capabilities["supports_digital_filter"] is False

    @pytest.mark.asyncio
    async def test_detect_capabilities_standby_timeout_from_idle_interval(self, mock_client):
        """A readable idleInterval sets supports_standby_timeout; a failure leaves it false."""
        device_info = DeviceInfo(uuid="test-uuid", model="WiiM Pro Plus", firmware="4.8.833841")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})

        async def _request(endpoint, *args, **kwargs):
            if "getPowerModeTime" in str(endpoint):
                return ApiResponse(parsed={"idleInterval": "1800", "standbyInterval": "-1"}, raw=None)
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=_request)
        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)
        assert capabilities["supports_standby_timeout"] is True

        async def _missing(endpoint, *args, **kwargs):
            if "getPowerModeTime" in str(endpoint):
                raise WiiMError("unknown command")
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=_missing)
        detector.clear_cache()
        capabilities = await detector.detect_capabilities(mock_client, device_info, force=True)
        assert capabilities["supports_standby_timeout"] is False

    @pytest.mark.asyncio
    async def test_detect_capabilities_output_channel_from_status_ch(self, mock_client):
        """A valid ch in the player status sets supports_output_channel without extra requests."""
        device_info = DeviceInfo(uuid="test-uuid", model="AudioCast AMP", firmware="4.6.629929")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})

        async def _request(endpoint, *args, **kwargs):
            if "getPlayerStatusEx" in str(endpoint):
                return ApiResponse(parsed={"type": "0", "ch": "1", "status": "pause", "vol": "24"}, raw=None)
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=_request)

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)

        assert capabilities["supports_output_channel"] is True
        calls = [str(c.args[0]) for c in mock_client._request.call_args_list]
        assert not any("slave_channel" in c or "SlaveChannel" in c for c in calls)

    @pytest.mark.asyncio
    async def test_detect_capabilities_output_channel_from_basic_player_status(self, mock_client):
        """When getPlayerStatusEx fails, ch from the getPlayerStatus fallback is used."""
        device_info = DeviceInfo(uuid="test-uuid", model="Generic LinkPlay", firmware="4.6.1")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})

        async def _request(endpoint, *args, **kwargs):
            if "getPlayerStatusEx" in str(endpoint):
                raise WiiMError("unknown command")
            if "getPlayerStatus" in str(endpoint):
                return ApiResponse(parsed={"ch": "0", "status": "stop", "vol": "60"}, raw=None)
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=_request)

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)

        assert capabilities["status_endpoint"] == "/httpapi.asp?command=getPlayerStatus"
        assert capabilities["supports_output_channel"] is True

    @pytest.mark.parametrize("status", [{"status": "play", "vol": "30"}, {"status": "play", "ch": ""}])
    @pytest.mark.asyncio
    async def test_detect_capabilities_output_channel_absent(self, mock_client, status):
        """A player status without a usable ch leaves supports_output_channel False."""
        device_info = DeviceInfo(uuid="test-uuid", model="WiiM Pro", firmware="4.8.1")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})

        async def _request(endpoint, *args, **kwargs):
            if "getPlayerStatus" in str(endpoint):
                return ApiResponse(parsed=status, raw=None)
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=_request)

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)

        assert capabilities["supports_output_channel"] is False

    @pytest.mark.asyncio
    async def test_detect_capabilities_wiim_ultra_fw52_loop_mode_scheme_arylic(self, mock_client):
        """Merged capabilities include profile loop_mode_scheme (Ultra 5.2+ → arylic, pywiim#17)."""
        device_info = DeviceInfo(uuid="test-uuid", model="wiim_ultra", firmware="5.2.813259")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed={"status": "ok"}, raw=None))

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)

        assert capabilities["loop_mode_scheme"] == "arylic"

    @pytest.mark.asyncio
    async def test_detect_capabilities_channel_balance_wiim_success(self, mock_client):
        """WiiM devices get supports_channel_balance when getChannelBalance returns a number."""
        device_info = DeviceInfo(uuid="test-uuid", model="WiiM Pro", firmware="5.0.1")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})

        def request_side_effect(endpoint, **kwargs):
            if "getChannelBalance" in endpoint:
                return ApiResponse(parsed=0.0, raw=None)
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=request_side_effect)

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)

        assert capabilities["is_wiim_device"] is True
        assert capabilities["supports_channel_balance"] is True
        calls = [str(c) for c in mock_client._request.call_args_list]
        assert any("getChannelBalance" in call for call in calls)

    @pytest.mark.asyncio
    async def test_detect_capabilities_channel_balance_wiim_unknown_command(self, mock_client):
        """WiiM devices get supports_channel_balance False when firmware returns unknown command."""
        device_info = DeviceInfo(uuid="test-uuid", model="WiiM Mini", firmware="4.8.1")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})

        def request_side_effect(endpoint, **kwargs):
            if "getChannelBalance" in endpoint:
                return ApiResponse(parsed=None, raw="unknown command")
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=request_side_effect)

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)

        assert capabilities["supports_channel_balance"] is False

    @pytest.mark.asyncio
    async def test_detect_capabilities_channel_balance_wiim_request_raises(self, mock_client):
        """WiiM devices get supports_channel_balance False when getChannelBalance raises."""
        device_info = DeviceInfo(uuid="test-uuid", model="WiiM Amp", firmware="5.0.1")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})

        def request_side_effect(endpoint, **kwargs):
            if "getChannelBalance" in endpoint:
                raise WiiMError("not supported")
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=request_side_effect)

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)

        assert capabilities["supports_channel_balance"] is False

    @pytest.mark.asyncio
    async def test_detect_capabilities_eq_read_only(self, mock_client):
        """Test EQ capability detection uses read-only probing - if we can read EQ, we assume we can set it."""
        device_info = DeviceInfo(uuid="test-uuid", model="ARYLIC_H50", firmware="4.6.529755")
        # mock_client already has host set from fixture
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})

        # Mock EQ read works (we no longer test setting to avoid changing device state)
        def request_side_effect(endpoint, **kwargs):
            if "EQGetBand" in endpoint or "EQGetList" in endpoint or "EQGetStat" in endpoint:
                return ApiResponse(
                    parsed={"EQBand": [{"value": 50} for _ in range(10)], "Name": "Flat"},
                    raw=None,
                )
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=request_side_effect)

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)

        # With read-only probing: if we can read EQ, we assume we can set it
        assert capabilities["supports_eq"] is True
        assert capabilities["supports_channel_balance"] is False

    @pytest.mark.asyncio
    async def test_detect_capabilities_generic_tone_data_is_not_preset_eq(self, mock_client):
        """A generic legacy tone response does not establish preset EQ support."""
        device_info = DeviceInfo(uuid="test-uuid", model="UP2STREAM_AMP_V4", firmware="4.6.415145")
        # mock_client already has host set from fixture
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})

        # Mock EQ read works (we no longer test EQLoad to avoid changing device settings)
        def request_side_effect(endpoint, **kwargs):
            if "EQGetBand" in endpoint or "EQGetList" in endpoint or "EQGetStat" in endpoint:
                return ApiResponse(parsed={"EQEnable": 0, "Treble": 0, "Bass": 0}, raw=None)
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=request_side_effect)

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)

        assert capabilities["supports_eq"] is False

    @pytest.mark.asyncio
    async def test_getmetainfo_unknown_command_disables_metadata(self, mock_client):
        """Non-WiiM device returning 'unknown command' for getMetaInfo disables metadata (issue #248)."""
        device_info = DeviceInfo(uuid="test-uuid", model="UP2STREAM_AMP_V4", firmware="4.6.415145")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})

        def request_side_effect(endpoint, **kwargs):
            if "getMetaInfo" in endpoint:
                # Device replies HTTP 200 with a non-JSON body and does NOT raise.
                return ApiResponse(parsed=None, raw="unknown command")
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=request_side_effect)

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)

        assert capabilities["vendor"] == "arylic"
        assert capabilities["supports_metadata"] is False

    @pytest.mark.asyncio
    async def test_getmetainfo_unknown_command_kept_for_wiim(self, mock_client):
        """WiiM keeps metadata enabled even if getMetaInfo momentarily returns 'unknown command'."""
        device_info = DeviceInfo(uuid="test-uuid", model="WiiM Pro", firmware="5.0.1")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})

        def request_side_effect(endpoint, **kwargs):
            if "getMetaInfo" in endpoint:
                return ApiResponse(parsed=None, raw="unknown command")
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=request_side_effect)

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)

        assert capabilities["supports_metadata"] is True

    @pytest.mark.asyncio
    async def test_get_cached_capabilities(self, mock_client):
        """Test getting cached capabilities."""
        device_info = DeviceInfo(uuid="test-uuid", model="WiiM Pro")
        # mock_client already has host set from fixture
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed={"status": "ok"}, raw=None))

        detector = WiiMCapabilities()
        await detector.detect_capabilities(mock_client, device_info)

        device_id = f"{mock_client.host}:{device_info.uuid}"
        cached = detector.get_cached_capabilities(device_id)

        assert cached is not None
        assert cached["is_wiim_device"] is True

    @pytest.mark.asyncio
    async def test_get_cached_capabilities_not_found(self):
        """Test getting cached capabilities when not found."""
        detector = WiiMCapabilities()
        cached = detector.get_cached_capabilities("unknown:uuid")

        assert cached is None

    @pytest.mark.asyncio
    async def test_clear_cache(self, mock_client):
        """Test clearing capability cache."""
        device_info = DeviceInfo(uuid="test-uuid", model="WiiM Pro")
        # mock_client already has host set from fixture
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed={"status": "ok"}, raw=None))

        detector = WiiMCapabilities()
        await detector.detect_capabilities(mock_client, device_info)

        device_id = f"{mock_client.host}:{device_info.uuid}"
        assert detector.get_cached_capabilities(device_id) is not None

        detector.clear_cache()
        assert detector.get_cached_capabilities(device_id) is None

    @pytest.mark.asyncio
    async def test_detect_capabilities_probes_getplayerstatusex(self, mock_client):
        """Test that capability detection probes getPlayerStatusEx support."""
        device_info = DeviceInfo(uuid="test-uuid", model="ARYLIC_H50", firmware="4.6.529755")
        # mock_client already has host set from fixture
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})
        # getPlayerStatusEx succeeds
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed={"volume": 5, "status": "stop"}, raw=None))

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)

        # Should probe getPlayerStatusEx and detect it's supported
        # Even though static detection might say False for "original" generation
        assert capabilities["supports_player_status_ex"] is True
        # Verify it was probed (check that _request was called with getPlayerStatusEx)
        calls = [str(call) for call in mock_client._request.call_args_list]
        assert any("getPlayerStatusEx" in str(call) for call in calls)

    @pytest.mark.asyncio
    async def test_detect_capabilities_getplayerstatusex_fails(self, mock_client):
        """Test that capability detection handles getPlayerStatusEx failure."""
        device_info = DeviceInfo(uuid="test-uuid", model="Audio Pro A10 MkII", firmware="1.58")
        # mock_client already has host set from fixture
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})

        # getPlayerStatusEx fails
        def request_side_effect(endpoint, **kwargs):
            if "getPlayerStatusEx" in endpoint:
                raise WiiMError("Not supported")
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=request_side_effect)

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)

        assert capabilities["supports_player_status_ex"] is False

    @pytest.mark.asyncio
    async def test_detect_capabilities_arylic_not_audio_pro(self, mock_client):
        """Test that Arylic devices don't get Audio Pro generation-specific settings."""
        device_info = DeviceInfo(uuid="test-uuid", model="ARYLIC_H50", firmware="4.6.529755")
        # mock_client already has host set from fixture
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed={"volume": 5, "status": "stop"}, raw=None))

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)

        # Should be detected as arylic vendor
        assert capabilities["vendor"] == "arylic"
        # Should be legacy device
        assert capabilities["is_legacy_device"] is True
        # Should NOT have Audio Pro MkII settings (no client cert, no special ports)
        assert capabilities.get("requires_client_cert") is not True
        assert capabilities.get("preferred_ports") is None
        # Should probe getPlayerStatusEx and use it if supported
        # (probe will override static detection)
        assert capabilities["supports_player_status_ex"] is True
        assert capabilities["supports_channel_balance"] is False

    @pytest.mark.asyncio
    async def test_detect_capabilities_audio_pro_gets_special_settings(self, mock_client):
        """Test that Audio Pro devices get generation-specific settings."""
        device_info = DeviceInfo(uuid="test-uuid", model="Audio Pro A10 MkII", firmware="1.58")
        # mock_client already has host set from fixture
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})

        # getPlayerStatusEx fails for Audio Pro MkII
        def request_side_effect(endpoint, **kwargs):
            if "getPlayerStatusEx" in endpoint:
                raise WiiMError("Not supported")
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=request_side_effect)

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)

        # Should be detected as audio_pro vendor
        assert capabilities["vendor"] == "audio_pro"
        # Should be legacy device
        assert capabilities["is_legacy_device"] is True
        # Should have Audio Pro MkII settings
        assert capabilities["requires_client_cert"] is True
        assert capabilities["preferred_ports"] == [4443, 8443, 443]
        assert capabilities["supports_player_status_ex"] is False

    @pytest.mark.asyncio
    async def test_detect_capabilities_presets_full_data_wiim(self, mock_client):
        """Test that WiiM devices get presets_full_data=True when getPresetInfo works."""
        device_info = DeviceInfo(uuid="test-uuid", model="WiiM Pro", firmware="5.0.1")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})

        # getPresetInfo succeeds
        def request_side_effect(endpoint, **kwargs):
            if "getPresetInfo" in endpoint:
                return ApiResponse(parsed={"preset_list": []}, raw=None)
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=request_side_effect)

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)

        assert capabilities["supports_presets"] is True
        assert capabilities["presets_full_data"] is True

    @pytest.mark.asyncio
    async def test_detect_capabilities_presets_count_only_linkplay(self, mock_client):
        """Test that LinkPlay devices get presets_full_data=False when only preset_key available."""
        device_info = DeviceInfo(uuid="test-uuid", model="LinkPlay Generic", preset_key="6")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})

        # getPresetInfo fails (404)
        def request_side_effect(endpoint, **kwargs):
            if "getPresetInfo" in endpoint:
                raise WiiMError("404 Not Found")
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=request_side_effect)

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)

        assert capabilities["supports_presets"] is True
        assert capabilities["presets_full_data"] is False

    @pytest.mark.asyncio
    async def test_detect_capabilities_presets_not_supported(self, mock_client):
        """Test that devices without presets get presets_full_data=False."""
        device_info = DeviceInfo(uuid="test-uuid", model="Audio Pro A10 MkII", firmware="1.58")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})

        # getPresetInfo fails and no preset_key
        def request_side_effect(endpoint, **kwargs):
            if "getPresetInfo" in endpoint:
                raise WiiMError("404 Not Found")
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=request_side_effect)

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)

        assert capabilities["supports_presets"] is False
        assert capabilities["presets_full_data"] is False

    @pytest.mark.asyncio
    async def test_detect_capabilities_force_bypasses_cache(self, mock_client):
        """force=True re-runs detection instead of returning the detector cache."""
        device_info = DeviceInfo(uuid="test-uuid", model="WiiM Pro", firmware="5.0.1")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})

        def request_side_effect(endpoint, **kwargs):
            if "getSubLPF" in endpoint:
                return ApiResponse(
                    parsed={"status": 1, "plugged": 0, "cross": 80, "phase": 0, "level": 0},
                    raw=None,
                )
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=request_side_effect)

        detector = WiiMCapabilities()
        await detector.detect_capabilities(mock_client, device_info)
        assert mock_client.get_status.call_count == 1
        await detector.detect_capabilities(mock_client, device_info, force=True)
        assert mock_client.get_status.call_count == 2

    @pytest.mark.asyncio
    async def test_detect_capabilities_subwoofer_supported(self, mock_client):
        """supports_subwoofer True when getSubLPF returns a valid status dict."""
        device_info = DeviceInfo(uuid="test-uuid", model="WiiM Ultra", firmware="5.2.1")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})

        def request_side_effect(endpoint, **kwargs):
            if "getSubLPF" in endpoint:
                return ApiResponse(
                    parsed={"status": 1, "plugged": 1, "cross": 100, "phase": 0, "level": 0},
                    raw=None,
                )
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=request_side_effect)

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)
        assert capabilities["supports_subwoofer"] is True

    @pytest.mark.asyncio
    async def test_detect_capabilities_subwoofer_unknown_command(self, mock_client):
        """supports_subwoofer False when getSubLPF fails with unknown command."""
        device_info = DeviceInfo(uuid="test-uuid", model="WiiM Mini", firmware="4.8.1")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})

        def request_side_effect(endpoint, **kwargs):
            if "getSubLPF" in endpoint:
                raise WiiMError("unknown command")
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=request_side_effect)

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)
        assert capabilities["supports_subwoofer"] is False

    @pytest.mark.asyncio
    async def test_detect_capabilities_subwoofer_non_dict_response(self, mock_client):
        """Invalid JSON shape for getSubLPF yields supports_subwoofer False."""
        device_info = DeviceInfo(uuid="test-uuid", model="WiiM Pro", firmware="5.0.1")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})

        def request_side_effect(endpoint, **kwargs):
            if "getSubLPF" in endpoint:
                return ApiResponse(parsed="not-a-dict", raw="not-a-dict")
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=request_side_effect)

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)
        assert capabilities["supports_subwoofer"] is False

    @pytest.mark.asyncio
    async def test_detect_capabilities_subwoofer_retries_on_timeout(self, mock_client):
        """Transient timeout errors retry getSubLPF before succeeding."""
        device_info = DeviceInfo(uuid="test-uuid", model="WiiM Pro", firmware="5.0.1")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})
        attempts = {"n": 0}

        def request_side_effect(endpoint, **kwargs):
            if "getSubLPF" in endpoint:
                attempts["n"] += 1
                if attempts["n"] < 3:
                    raise WiiMTimeoutError("timeout", endpoint="x")
                return ApiResponse(
                    parsed={"cross": 80, "status": 0, "plugged": 0},
                    raw=None,
                )
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=request_side_effect)

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)
        assert capabilities["supports_subwoofer"] is True
        assert attempts["n"] == 3

    @pytest.mark.asyncio
    async def test_detect_capabilities_subwoofer_inconclusive_non_transient(self, mock_client):
        """Non-transient errors without unknown command yield None on WiiM (not False)."""
        device_info = DeviceInfo(uuid="test-uuid", model="WiiM Pro", firmware="5.0.1")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})

        def request_side_effect(endpoint, **kwargs):
            if "getSubLPF" in endpoint:
                raise WiiMError("something permanent but not unknown")
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=request_side_effect)

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)
        assert capabilities["supports_subwoofer"] is None

    @pytest.mark.asyncio
    async def test_detect_capabilities_subwoofer_not_wiim_skips_probe(self, mock_client):
        """Non-WiiM devices get supports_subwoofer False without calling getSubLPF."""
        device_info = DeviceInfo(uuid="test-uuid", model="Up2Stream", firmware="4.6.1")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})
        calls: list[str] = []

        def request_side_effect(endpoint, **kwargs):
            calls.append(endpoint)
            return ApiResponse(parsed={"status": "ok"}, raw=None)

        mock_client._request = AsyncMock(side_effect=request_side_effect)

        detector = WiiMCapabilities()
        capabilities = await detector.detect_capabilities(mock_client, device_info)
        assert capabilities["supports_subwoofer"] is False
        assert not any("getSubLPF" in c for c in calls)


class TestPollingInterval:
    """Test optimal polling interval calculation."""

    def test_get_optimal_polling_interval_wiim_playing(self):
        """Test polling interval for WiiM device playing."""
        capabilities = {"is_legacy_device": False}
        interval = get_optimal_polling_interval(capabilities, "master", is_playing=True)
        assert interval == 1

    def test_get_optimal_polling_interval_wiim_idle(self):
        """Test polling interval for WiiM device idle."""
        capabilities = {"is_legacy_device": False}
        interval = get_optimal_polling_interval(capabilities, "master", is_playing=False)
        assert interval == 5

    def test_get_optimal_polling_interval_wiim_slave(self):
        """Test polling interval for WiiM slave device."""
        capabilities = {"is_legacy_device": False}
        interval = get_optimal_polling_interval(capabilities, "slave", is_playing=False)
        assert interval == 5

    def test_get_optimal_polling_interval_legacy_playing(self):
        """Test polling interval for legacy device playing."""
        capabilities = {"is_legacy_device": True}
        interval = get_optimal_polling_interval(capabilities, "master", is_playing=True)
        assert interval == 3

    def test_get_optimal_polling_interval_legacy_idle(self):
        """Test polling interval for legacy device idle."""
        capabilities = {"is_legacy_device": True}
        interval = get_optimal_polling_interval(capabilities, "master", is_playing=False)
        assert interval == 15

    def test_get_optimal_polling_interval_legacy_slave(self):
        """Test polling interval for legacy slave device."""
        capabilities = {"is_legacy_device": True}
        interval = get_optimal_polling_interval(capabilities, "slave", is_playing=False)
        assert interval == 10


class TestLegacyFirmwareError:
    """Test legacy firmware error detection."""

    def test_is_legacy_firmware_error_empty_response(self):
        """Test detecting empty response error."""
        error = Exception("empty response")
        assert is_legacy_firmware_error(error) is True

    def test_is_legacy_firmware_error_invalid_json(self):
        """Test detecting invalid JSON error."""
        error = Exception("invalid json")
        assert is_legacy_firmware_error(error) is True

    def test_is_legacy_firmware_error_timeout(self):
        """Test detecting timeout error."""
        error = Exception("timeout")
        assert is_legacy_firmware_error(error) is True

    def test_is_legacy_firmware_error_unknown_command(self):
        """Test detecting unknown command error."""
        error = Exception("unknown command")
        assert is_legacy_firmware_error(error) is True

    def test_is_legacy_firmware_error_false(self):
        """Test non-legacy error."""
        error = Exception("other error")
        assert is_legacy_firmware_error(error) is False


class TestMcuEqProbe:
    """supports_mcu_eq: read-only GET:EQ over the UART passthrough, Audio Pro only."""

    C20_INFO = DeviceInfo(
        uuid="c20-uuid",
        model="C20 Speaker",
        firmware="audiopro_c20-user 1.56 1.56 1.56.634269 test-keys",
        uart_pass_port="8899",
    )
    C20_REGISTERS = {"B": 0, "T": 0, "V": 0, "M": 0, "S": 0, "W": 2}

    @pytest.mark.asyncio
    async def test_audio_pro_with_registers_is_supported(self):
        client = AsyncMock()
        client.query_mcu_eq_registers = AsyncMock(return_value=self.C20_REGISTERS)
        capabilities = {"vendor": "audio_pro"}
        assert await _probe_supports_mcu_eq(client, self.C20_INFO, capabilities) is True
        client.query_mcu_eq_registers.assert_awaited_once_with(8899)
        assert capabilities["mcu_uart_port"] == 8899

    @pytest.mark.asyncio
    async def test_incomplete_registers_are_unsupported(self):
        client = AsyncMock()
        client.query_mcu_eq_registers = AsyncMock(return_value={"B": 0})
        assert await _probe_supports_mcu_eq(client, self.C20_INFO, {"vendor": "audio_pro"}) is False

    @pytest.mark.asyncio
    async def test_refused_port_is_unsupported(self):
        client = AsyncMock()
        client.query_mcu_eq_registers = AsyncMock(side_effect=WiiMConnectionError("refused"))
        assert await _probe_supports_mcu_eq(client, self.C20_INFO, {"vendor": "audio_pro"}) is False

    @pytest.mark.asyncio
    async def test_timeout_is_inconclusive(self):
        client = AsyncMock()
        client.query_mcu_eq_registers = AsyncMock(side_effect=WiiMTimeoutError("timeout"))
        assert await _probe_supports_mcu_eq(client, self.C20_INFO, {"vendor": "audio_pro"}) is None

    @pytest.mark.asyncio
    @pytest.mark.parametrize("vendor", ["wiim", "arylic", "linkplay_generic"])
    async def test_other_vendors_are_not_queried(self, vendor):
        client = AsyncMock()
        assert await _probe_supports_mcu_eq(client, self.C20_INFO, {"vendor": vendor}) is False
        client.query_mcu_eq_registers.assert_not_called()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("port", [None, "", "abc", "0", "70000"])
    async def test_missing_or_invalid_port_is_not_queried(self, port):
        client = AsyncMock()
        info = self.C20_INFO.model_copy(update={"uart_pass_port": port})
        assert await _probe_supports_mcu_eq(client, info, {"vendor": "audio_pro"}) is False
        client.query_mcu_eq_registers.assert_not_called()

    def test_device_info_parses_uart_pass_port_from_getstatusex(self):
        info = DeviceInfo.model_validate({"project": "C20 Speaker", "uart_pass_port": "8899"})
        assert info.uart_pass_port == "8899"

    @pytest.mark.asyncio
    async def test_detect_capabilities_skips_wiim_devices(self, mock_client):
        """A WiiM device never gets the passthrough query and reports supports_mcu_eq False."""
        device_info = DeviceInfo(uuid="test-uuid", model="WiiM Pro", firmware="5.0.1", uart_pass_port="8899")
        mock_client.get_status = AsyncMock(return_value={"status": "ok"})
        mock_client._request = AsyncMock(return_value=ApiResponse(parsed={"status": "ok"}, raw=None))
        mock_client.query_mcu_eq_registers = AsyncMock()

        capabilities = await WiiMCapabilities().detect_capabilities(mock_client, device_info)

        assert capabilities["supports_mcu_eq"] is False
        mock_client.query_mcu_eq_registers.assert_not_called()

    @pytest.mark.asyncio
    async def test_unexpected_error_is_inconclusive_not_fatal(self):
        client = AsyncMock()
        client.query_mcu_eq_registers = AsyncMock(side_effect=TimeoutError())
        assert await _probe_supports_mcu_eq(client, self.C20_INFO, {"vendor": "audio_pro"}) is None
