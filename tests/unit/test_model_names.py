"""Unit tests for model name normalization helpers."""

from __future__ import annotations

from pywiim.model_names import (
    is_known_wiim_model,
    is_wiim_12v_trigger_model,
    is_wiim_display_model,
    is_wiim_ultra,
    model_from_device_id,
    to_friendly_model_name,
)


class TestIsKnownWiiMModel:
    """Test WiiM raw model identifier detection."""

    def test_known_alias_detected(self):
        """Known raw alias should be recognized."""
        assert is_known_wiim_model("Muzo_Mini") is True

    def test_generic_wiim_prefix_detected(self):
        """Unknown WiiM project variant should still be recognized."""
        assert is_known_wiim_model("WiiM_Pro_with_gc4a") is True

    def test_non_wiim_model_not_detected(self):
        """Non-WiiM project should not be recognized."""
        assert is_known_wiim_model("Audio Pro A10") is False


class TestIsWiiMUltra:
    """Test WiiM Ultra model detection (display/LCD config)."""

    def test_wiim_ultra_alias_detected(self):
        """Raw wiim_ultra should be recognized."""
        assert is_wiim_ultra("wiim_ultra") is True

    def test_wiim_ultra_prefix_detected(self):
        """Variant with ultra in name should be recognized."""
        assert is_wiim_ultra("WiiM_Ultra") is True

    def test_non_ultra_wiim_not_detected(self):
        """WiiM Pro/Mini/Amp are not Ultra."""
        assert is_wiim_ultra("wiim_pro") is False
        assert is_wiim_ultra("wiim_mini") is False
        assert is_wiim_ultra("WiiM Amp") is False

    def test_non_wiim_ultra_not_detected(self):
        """Non-WiiM model with 'ultra' in name is not WiiM Ultra."""
        assert is_wiim_ultra("Other Ultra Device") is False

    def test_none_returns_false(self):
        """None model should return False."""
        assert is_wiim_ultra(None) is False

    def test_sound_is_not_ultra(self):
        """Sound has a screen but is not an Ultra (loop-mode scheme stays Ultra-only)."""
        assert is_wiim_ultra("WiiM Sound") is False
        assert is_wiim_ultra("WiiM_Sound_Lite_V2") is False


class TestIsWiiMDisplayModel:
    """LCD config is Ultra-family plus WiiM Sound. Sound Lite has no screen."""

    def test_ultra_and_sound(self):
        assert is_wiim_display_model("wiim_ultra") is True
        assert is_wiim_display_model("WiiM Amp Ultra") is True
        assert is_wiim_display_model("WiiM Sound") is True
        assert is_wiim_display_model("WiiM_Sound") is True

    def test_sound_lite_and_others_false(self):
        assert is_wiim_display_model("WiiM Sound Lite") is False
        assert is_wiim_display_model("WiiM_Sound_Lite_V2") is False
        assert is_wiim_display_model("WiiM Pro") is False
        assert is_wiim_display_model(None) is False


class TestIsWiiM12VTriggerModel:
    """12V trigger is inferred from known hardware models only (no HTTP probe)."""

    def test_ultra_and_pro_variants(self):
        assert is_wiim_12v_trigger_model("wiim_ultra") is True
        assert is_wiim_12v_trigger_model("WiiM Pro") is True
        assert is_wiim_12v_trigger_model("wiim_pro_plus") is True
        assert is_wiim_12v_trigger_model("wiim_pro_with_gc4a") is True

    def test_mini_and_amp_not_trigger_models(self):
        assert is_wiim_12v_trigger_model("wiim_mini") is False
        assert is_wiim_12v_trigger_model("wiim_amp") is False
        assert is_wiim_12v_trigger_model("Muzo_Mini") is False

    def test_non_wiim_false(self):
        assert is_wiim_12v_trigger_model("Audio Pro C10 MkII") is False

    def test_none_false(self):
        assert is_wiim_12v_trigger_model(None) is False


class TestFriendlyModelName:
    """Test conversion from raw project model to friendly name."""

    def test_muzo_mini_maps_to_wiim_mini(self):
        """Muzo_Mini should map to branding name."""
        assert to_friendly_model_name("Muzo_Mini") == "WiiM Mini"

    def test_amp_variant_maps_to_wiim_amp(self):
        """WiiM amp project variant should map to WiiM Amp."""
        assert to_friendly_model_name("WiiM_Amp_4layer") == "WiiM Amp"

    def test_arylic_model_maps_to_branding_name(self):
        """Known Arylic model should map to friendly branding name."""
        assert to_friendly_model_name("Up2Stream") == "Arylic Up2Stream"

    def test_audio_pro_model_maps_to_branding_name(self):
        """Known Audio Pro model should map to friendly branding name."""
        assert to_friendly_model_name("A10") == "Audio Pro A10"
        assert to_friendly_model_name("C20") == "Audio Pro C20"
        assert to_friendly_model_name("C20 Speaker") == "Audio Pro C20"

    def test_edifier_model_maps_to_branding_name(self):
        """The Edifier MS50A reports its model in capitals (wiim#275)."""
        assert to_friendly_model_name("EDIFIER MS50A") == "Edifier MS50A"

    def test_unmapped_value_returns_original(self):
        """Unknown model should be returned unchanged."""
        assert to_friendly_model_name("Unknown_Device_ABC") == "Unknown_Device_ABC"

    def test_amp_ultra_and_ci_project_strings(self):
        """Amp Ultra is not collapsed into Ultra. CI modules get their product names."""
        assert to_friendly_model_name("WiiM_Amp_Ultra") == "WiiM Amp Ultra"
        assert to_friendly_model_name("WiiM_CI_MOD_A80") == "WiiM CI MOD A80"
        assert to_friendly_model_name("WiiM_CI_MOD_S") == "WiiM CI MOD S"

    def test_device_id_prefix_names_a_generic_project(self):
        """A generic project falls back to the uuid or UDN product prefix."""
        assert model_from_device_id("uuid:FF98FCDE-1A50-2011-3B0A-3918FF98FCDE") == "WiiM Pro Plus"
        assert to_friendly_model_name("WiiM", device_id="FF98F7F407C5B3572C4FB7E1") == "WiiM Ultra"
        assert to_friendly_model_name(None, device_id="FF98F9ED") == "WiiM Amp Ultra"

    def test_known_project_wins_over_device_id(self):
        """A project string that already names the model is not replaced."""
        assert to_friendly_model_name("WiiM_Pro_with_gc4a", device_id="FF98F7F4") == "WiiM Pro"

    def test_unknown_device_id_keeps_the_project_string(self):
        """An unrecognized prefix, including an Audio Pro uuid, leaves the project string."""
        assert model_from_device_id("FF98F08F07C5B3572C4FB7E1") is None
        assert (
            to_friendly_model_name(
                "LINK 2 Wireless multiroom HiFi player",
                device_id="FF98F08F07C5B3572C4FB7E1",
            )
            == "LINK 2 Wireless multiroom HiFi player"
        )
