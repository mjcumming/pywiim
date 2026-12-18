"""State management - refresh, UPnP integration, state synchronization.

# pragma: allow-long-file statemgr-cohesive
# This file exceeds the 600 LOC hard limit (643 lines) but is kept as a single
# cohesive unit because:
# 1. Single responsibility: Player state management, refresh, and UPnP integration
# 2. Well-organized: Clear sections for refresh logic, state synchronization, and UPnP handling
# 3. Tight coupling: All methods work together for state management
# 4. Maintainable: Clear structure, follows state management design pattern
# 5. Natural unit: Represents one concept (player state management)
# Splitting would add complexity without clear benefit.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING, Any, Literal, cast

import aiohttp

from ..api.constants import PEQ_PLUGIN_URI
from ..api.source_modes import MODE_MAP
from ..exceptions import WiiMError, WiiMTimeoutError
from ..metadata import is_valid_metadata_value
from ..models import parse_output_channel
from ..normalize import canonical_source_key
from ..polling import PollingStrategy
from ..state import PLAYING_STATES, normalize_play_state
from .debounce import PlayStateDebouncer
from .stream_enricher import StreamEnricher

if TYPE_CHECKING:
    from ..models import DeviceInfo, PlayerStatus
    from . import Player

_LOGGER = logging.getLogger(__name__)

# Failed MCU passthrough reads, while the connect-time probe was inconclusive, before supports_mcu_eq
# becomes False (ADR 027).
MCU_EQ_MAX_INCONCLUSIVE_READS = 3


def _eq_names_match(left: str | None, right: str | None) -> bool:
    """Return True when two EQ preset names are the same, ignoring case."""
    if left is None or right is None:
        return left is None and right is None
    return left.casefold() == right.casefold()


_PlayerPlayState = Literal["play", "pause", "stop", "idle", "buffering"]
_PLAYER_PLAY_STATES: frozenset[str] = frozenset({"play", "pause", "stop", "idle", "buffering"})


def _coerce_player_play_state(value: str | None) -> _PlayerPlayState | None:
    """Keep only values ``PlayerStatus.play_state`` accepts."""
    if value in _PLAYER_PLAY_STATES:
        return cast(_PlayerPlayState, value)
    return None


# UPnP retry cooldown - wait this many seconds between failed creation attempts
UPNP_RETRY_COOLDOWN = 60.0

# Saved EQ names change infrequently; retry an empty initial cache sooner.
EQ_PRESET_LIST_INTERVAL = 15 * 60.0
EQ_PRESET_INITIAL_RETRY_INTERVAL = 60.0

# Sources where play_url() filename fallback is the intended title.
# WiiM reports URL playback as custompushurl (display name "URL Stream").
_URL_PLAYBACK_SOURCES = frozenset({"wifi", "network", "ethernet", "usb", "udisk", "http", "custompushurl"})


def _is_url_playback_source(source: Any) -> bool:
    """Return True for URL/network playback sources (keep play_url filename)."""
    if source is None:
        return False
    key = str(source).strip().lower().replace("-", "_").replace(" ", "_")
    return key in _URL_PLAYBACK_SOURCES or key in {"wi_fi"}


# Standard sources that shouldn't be cleared when checking for multiroom/master names
STANDARD_SOURCES = {
    "spotify",
    "tidal",
    "amazon",
    "qobuz",
    "deezer",
    "wifi",
    "bluetooth",
    "linein",
    "coax",
    "optical",
    "usb",
    "airplay",
    "dlna",
    "unknown",
}


class StateManager:
    """Manages player state refresh and UPnP integration."""

    def __init__(self, player: Player) -> None:
        """Initialize state manager.

        Args:
            player: Parent Player instance.
        """
        self.player = player

        # Play state debouncing to smooth track changes
        self._play_state_debouncer = PlayStateDebouncer(player)

        # Stream enrichment for raw URL playback
        self._stream_enricher = StreamEnricher(player)

        # Track last EQ preset to detect changes (trigger full EQ info fetch)
        self._last_eq_preset: str | None = None
        # Last raw getPlayerStatus eq, before a preserved name replaces it.
        self._last_status_eq_preset: str | None = None

        # Track last source to detect source changes (for audio output fetching)
        self._last_source: str | None = None

        # Polling strategy for periodic fetching decisions
        self._polling_strategy: PollingStrategy | None = None

    def apply_diff(self, changes: dict[str, Any]) -> bool:
        """Apply state changes from UPnP events.

        Args:
            changes: Dictionary with state fields from UPnP event.

        Returns:
            True if state changed, False otherwise.
        """
        if not changes:
            return False

        # Track if state actually changed
        old_state = {
            "play_state": self.player.play_state,
            "volume": self.player.volume_level,
            "muted": self.player.is_muted,
            "title": self.player.media_title,
            "position": self.player.media_position,
        }
        old_play_state = old_state["play_state"]

        # Update from UPnP
        self.update_from_upnp(changes)

        # Check if state changed
        new_state = {
            "play_state": self.player.play_state,
            "volume": self.player.volume_level,
            "muted": self.player.is_muted,
            "title": self.player.media_title,
            "position": self.player.media_position,
        }
        new_play_state = new_state["play_state"]

        # Handle position timer based on play state changes
        if old_play_state != new_play_state:
            # Check if transitioning from playing to paused/stopped
            was_playing = old_play_state and any(s in str(old_play_state).lower() for s in PLAYING_STATES)
            is_playing = new_play_state and any(s in str(new_play_state).lower() for s in PLAYING_STATES)

            _LOGGER.info(
                "🎵 Play state changed: %s -> %s (was_playing=%s, is_playing=%s)",
                old_play_state,
                new_play_state,
                was_playing,
                is_playing,
            )

        return old_state != new_state

    def update_from_upnp(self, data: dict[str, Any]) -> None:
        """Update state from UPnP event data.

        Args:
            data: Dictionary with state fields from UPnP event.
        """
        # SLAVE RULE (strict):
        # In slave mode we NEVER accept slave-local playback/metadata (HTTP or UPnP).
        # Slaves only contribute their own volume/mute. All playback + media metadata
        # must come from the master via propagation; if master has no data, there is no data.
        #
        # This prevents transient/incorrect slave UPnP metadata (common during source switches)
        # from overwriting propagated master state.
        if self.player.is_slave:
            # Normalize mute key if needed
            if "muted" not in data and "mute" in data:
                data = dict(data)
                data["muted"] = data.get("mute")

            allowed_keys = {"volume", "muted"}
            filtered = {k: v for k, v in data.items() if k in allowed_keys}
            if not filtered:
                return
            data = filtered

        # Handle debounce for play state to smooth track changes
        # Devices often report STOPPED/PAUSED briefly between tracks
        if "play_state" in data:
            raw_state = data["play_state"]

            new_state = normalize_play_state(raw_state)
            current_state = self.player.play_state

            # Check if currently playing (or loading/transitioning)
            is_playing = current_state and any(s in str(current_state).lower() for s in PLAYING_STATES)

            # Check if new state is pause/stop or buffering
            # We debounce buffering too, to avoid UI flashes during track transitions
            is_interruption = new_state is not None and new_state in ("pause", "stop", "idle", "buffering")

            if is_playing and is_interruption and new_state is not None:
                # Transitioning Play -> Pause/Buffering: Debounce it
                # Don't apply play_state immediately, schedule it
                self._play_state_debouncer.schedule_state_change(new_state)

                # Make a copy without play_state to apply other changes immediately
                data_copy = data.copy()
                del data_copy["play_state"]
                self.player._state_synchronizer.update_from_upnp(data_copy)
                return

            elif new_state in ("play", "playing"):
                # Transitioning to Play: Cancel any pending state update and apply immediately
                self._play_state_debouncer.cancel_pending()
                _LOGGER.debug("Track change detected (Play -> Play), cancelled pending state update")

        self.player._state_synchronizer.update_from_upnp(data)

        # Update UPnP health tracker with UPnP event data
        if self.player._upnp_health_tracker:
            # Convert volume to int (0-100) if it's a float (0.0-1.0)
            volume = data.get("volume")
            if isinstance(volume, float) and 0.0 <= volume <= 1.0:
                volume = round(volume * 100)
            elif volume is not None:
                volume = int(volume)

            upnp_state = {
                "play_state": data.get("play_state"),
                "volume": volume,
                "muted": data.get("muted"),
                "title": data.get("title"),
                "artist": data.get("artist"),
                "album": data.get("album"),
            }
            self.player._upnp_health_tracker.on_upnp_event(upnp_state)

        # Get merged state and update cached models
        # CRITICAL: Always get fresh merged state after UPnP update to ensure
        # properties are updated before callbacks fire
        merged = self.player._state_synchronizer.get_merged_state()

        # Update cached status_model with merged state
        # IMPORTANT: Update ALL fields from merged state, not just changed ones.
        # This ensures properties (media_title, media_artist, etc.) are current
        # when callbacks fire, even if the UPnP event didn't include metadata.
        if self.player._status_model:
            # Update fields from merged state (always update, even if None)
            for field_name in ["play_state", "position", "duration", "source"]:
                if field_name in merged:
                    setattr(self.player._status_model, field_name, merged.get(field_name))

            # Update volume and mute
            if "volume" in merged:
                vol = merged.get("volume")
                if vol is not None:
                    if isinstance(vol, float) and 0.0 <= vol <= 1.0:
                        self.player._status_model.volume = round(vol * 100)
                    else:
                        self.player._status_model.volume = int(vol)
                # Note: We don't set to None here to preserve existing value if merged state has None

            if "muted" in merged:
                muted_val = merged.get("muted")
                if muted_val is not None:
                    self.player._status_model.mute = muted_val

            # Update metadata - ALWAYS update from merged state to ensure
            # properties reflect latest data when callbacks fire
            for field_name in ["title", "artist", "album"]:
                if field_name in merged:
                    # Always update, even if None (merged state is source of truth)
                    setattr(self.player._status_model, field_name, merged.get(field_name))

            if "image_url" in merged:
                image_url = merged.get("image_url")
                self.player._status_model.entity_picture = image_url
                self.player._status_model.cover_url = image_url

        # Detect track changes and fetch artwork immediately if missing.
        # Compute the edge synchronously here (single latch consumer for this UPnP-event
        # wave) and pass it into the deferred task, so a concurrent poll's
        # check_track_changed can't swallow the edge before the task runs.
        try:
            loop = asyncio.get_event_loop()
            upnp_track_changed = self.player._coverart_mgr.check_track_changed(merged)
            self.player._coverart_mgr.track_event_enrichment(
                loop.create_task(
                    self.player._coverart_mgr.enrich_metadata_on_track_change(merged, track_changed=upnp_track_changed)
                )
            )
        except RuntimeError:
            # No event loop (sync context) - will fetch on next poll
            _LOGGER.debug("No event loop available, metadata enrichment will be fetched on next poll")

        # If this is a master, propagate metadata to all linked slaves
        if self.player.is_master and self.player._group and self.player._group.slaves:
            self.player._group_ops.propagate_metadata_to_slaves()

    async def refresh(self, full: bool = False) -> None:
        """Refresh cached state from device.

        Args:
            full: If True, perform a full refresh including expensive endpoints (device info, EQ, BT).
                 If False (default), only fetch fast-changing status data (volume, playback).

        Note:
            On first refresh (when _last_refresh is None), automatically performs a full refresh
            to ensure all state is populated (device info, EQ presets, audio output, etc.).

        Slave Optimization:
            For slave devices in multi-room groups, we only fetch device status (getStatusEx),
            not player status. Playback state (track, position, etc.) comes from the master
            via propagation. This reduces API calls and avoids issues with devices that don't
            respond to player status requests when in slave mode.
        """
        # CRITICAL: On startup (first refresh), always do a full refresh
        # This ensures the player is "ready for use" with all properties populated
        if self.player._last_refresh is None:
            full = True

        try:
            # Start UPnP client creation in background (non-blocking)
            # This avoids blocking refresh() for 5+ seconds during UPnP init.
            # UPnP will be available for metadata/events once creation completes.
            # If it fails, we retry after UPNP_RETRY_COOLDOWN seconds.
            now = time.time()
            if not self.player._upnp_client:
                time_since_last_attempt = now - self.player._last_upnp_attempt
                if time_since_last_attempt >= UPNP_RETRY_COOLDOWN:
                    asyncio.create_task(self.player._ensure_upnp_client())

            # Core refresh - behavior depends on role (from previous cycle)
            # Slaves: getStatusEx (volume, mute, group) - playback comes from master
            # Masters/Solo: getPlayerStatusEx (full playback state)
            status = await self._refresh_core_status()

            # Detect the track-change edge ONCE per refresh. check_track_changed mutates
            # a single-shot latch (_last_track_signature); calling it from more than one
            # consumer in the same cycle lets the first caller swallow the edge and starves
            # the rest (this is what silently disabled the stale-artwork refresh). Compute
            # it here and thread the value through every consumer below.
            merged_for_track = self.player._state_synchronizer.get_merged_state()
            track_changed = self.player._coverart_mgr.check_track_changed(merged_for_track)

            # Device info - only on full refresh or first time (not needed every poll)
            if full or self.player._device_info is None:
                await self._refresh_device_info()
                # If the full refresh just established a new profile that prefers UPnP for source,
                # _refresh_core_status() ran before the profile was set and skipped
                # GetControlDeviceInfo. Re-seed the source now that the profile is known.
                await self._seed_source_after_profile()
                await self._seed_transport_after_profile()

            # Trigger-based fetching (skip for slaves - they get data from master)
            if not self.player.is_slave:
                await self._handle_triggers(status, track_changed)

            # Periodic data refresh (skip expensive endpoints for slaves)
            await self._refresh_periodic_data(full, status, track_changed)

            # Finalize (includes role detection for NEXT cycle)
            await self._finalize_refresh(track_changed)

        except Exception as err:
            self._handle_refresh_error(err)

    def _eq_preset_to_keep(self, polled: str | None) -> str | None:
        """Return the preset name that should replace a stale status poll.

        ``EQGetBand`` ``Name`` wins over ``getPlayerStatus`` ``eq``.
        """
        band = self.player._eq_band_preset
        if band:
            if not _eq_names_match(polled, band):
                # A new status value gets one EQGetBand check. A value that is
                # already known to be stale does not.
                seen = self._last_status_eq_preset
                if seen is not None and not _eq_names_match(polled, seen):
                    self.player._eq_band_reconcile = True
                return band
            return None

        return None

    def _remember_eq_band(self, eq_data: dict[str, Any] | None) -> bool:
        """Store a valid EQGetBand response; leave known state intact on failure."""
        if not isinstance(eq_data, dict):
            return False
        status = str(eq_data.get("EQStat", "")).strip().lower()
        if (
            status not in ("on", "off")
            or bool(eq_data.get("error"))
            or str(eq_data.get("status", "ok")).lower() != "ok"
            or not self._eq_source_matches(eq_data.get("source_name"))
        ):
            return False
        if status == "on" and eq_data.get("pluginURI") == PEQ_PLUGIN_URI:
            self.player._eq_enabled = False
            self.player._eq_band_preset = None
            self.player._eq_is_custom = False
            self.player._eq_custom_stored = False
            self.player._peq_enabled = True
            name = eq_data.get("Name")
            self.player._peq_preset = name if isinstance(name, str) and name else None
            return True
        self.player._eq_enabled = status == "on"
        name = eq_data.get("Name")
        if name is None:
            name = eq_data.get("name")
        if status == "off":
            self.player._eq_band_preset = None
            self.player._eq_is_custom = False
            # While off, an empty Name means an unsaved custom setting is stored;
            # a non-empty Name is that saved preset, switched off.
            self.player._eq_custom_stored = isinstance(name, str) and not name.strip()
            return True
        self.player._eq_custom_stored = False
        if isinstance(name, str):
            self.player._eq_is_custom = not bool(name.strip())
            self.player._eq_band_preset = name.strip() or "Custom"
            if self.player._status_model is not None:
                self.player._status_model.eq_preset = self.player._eq_band_preset
                self._last_eq_preset = self.player._eq_band_preset
            _LOGGER.debug("EQ preset from EQGetBand: %s", self.player._eq_band_preset)
        else:
            self.player._eq_band_preset = None
            self.player._eq_is_custom = None
        # WiiM's graphic and parametric processors are mutually exclusive.
        self.player._peq_enabled = False
        self.player._peq_preset = None
        return True

    def _eq_source_matches(self, reported: Any) -> bool:
        """Reject a known different input while allowing unrecognized source labels."""
        expected = self.player._eq_state_source
        if not expected or not isinstance(reported, str) or not reported:
            return True
        known = {
            "network",
            "line_in",
            "line_in_2",
            "aux",
            "rca",
            "bluetooth",
            "optical",
            "coaxial",
            "hdmi",
            "usb",
            "phono",
        }
        expected_key = canonical_source_key(expected)
        reported_key = canonical_source_key(reported)
        overrides = self.player.client.capabilities.get("source_command_overrides", {})
        if isinstance(overrides, dict):
            wire_name = overrides.get(expected_key)
            if isinstance(wire_name, str) and canonical_source_key(wire_name) == reported_key:
                return True
        return expected_key not in known or reported_key not in known or expected_key == reported_key

    def _set_eq_source(self, source: str | None) -> bool:
        """Invalidate EQ state when the current input changes."""
        if source == self.player._eq_state_source:
            return False
        self.player._eq_state_source = source
        self.player._eq_presets = None
        self.player._last_eq_presets_check = 0
        self._invalidate_eq_state()
        return True

    def _invalidate_eq_state(self) -> None:
        """Discard state made uncertain by a source or EQ command."""
        self.player._eq_state_revision += 1
        self.player._eq_enabled = None
        self.player._eq_band_preset = None
        self.player._eq_is_custom = None
        self.player._eq_custom_stored = False
        self.player._peq_enabled = None
        self.player._peq_preset = None
        self.player._last_eq_status_check = 0
        self.player._last_peq_state_check = 0
        self.player._eq_band_reconcile = True
        self._last_eq_preset = None
        self._last_status_eq_preset = None

    async def _refresh_core_status(self) -> PlayerStatus:
        """Fetch core player status and update state synchronizer.

        For slaves in multi-room groups, we poll the capability-configured status
        endpoint for volume/mute/group only. Playback state (track, position, etc.)
        comes from the master via propagation. Volume and mute are written to the
        state synchronizer so ``Player.volume_level`` / ``is_muted`` reflect device
        changes (physical buttons, app) on the next poll.

        Returns:
            PlayerStatus model from device.
        """
        # SLAVE OPTIMIZATION: Use capability-configured status endpoint for slaves
        # Slaves get playback state from master via propagation. We only need:
        # - Volume/mute (can be independent per-slave)
        # - Group membership (to detect if we leave the group)
        #
        # Note: HCN_BWD03 slaves in multiroom mode don't respond to getPlayerStatus
        # (timeout). Fall back to getStatusEx which works for these devices.

        if self.player.is_slave:
            try:
                status_dict = await self.player.client.get_player_status()
            except (TimeoutError, WiiMTimeoutError, aiohttp.ServerTimeoutError):
                # HCN_BWD03 slaves in multiroom mode timeout on getPlayerStatus
                # Fall back to getStatusEx which works for these devices
                device_type = self.player.client._capabilities.get("device_type", "")
                if device_type == "HCN_BWD03":
                    _LOGGER.debug(
                        "HCN_BWD03 slave %s: getPlayerStatus timed out in multiroom mode, falling back to getStatusEx",
                        self.player.host,
                    )
                    status_dict = await self.player.client.get_status()
                else:
                    # Re-raise timeout for other devices
                    raise

            # Get existing status model to preserve playback fields from master propagation
            status = self.player._status_model
            if status is None:
                from ..models import PlayerStatus

                status = PlayerStatus.model_construct()  # Empty status, fields populated below

            # Update volume/mute/group from device status (these are slave-specific)
            observed_volume = False
            observed_mute = False
            if "volume" in status_dict:
                vol = status_dict.get("volume")
                if vol is not None:
                    status.volume = int(vol) if not isinstance(vol, int) else vol
                    observed_volume = True
            if "mute" in status_dict:
                mute_val = status_dict.get("mute")
                if mute_val is not None:
                    status.mute = mute_val
                    observed_mute = True
            if "group" in status_dict:
                status.group = status_dict.get("group")
            if "ch" in status_dict:
                status.output_channel = parse_output_channel(status_dict["ch"])

            # Try UPnP for more accurate volume (slaves can have independent volume)
            # Skip if UPnP is marked unhealthy to avoid stressing the device's UPnP server
            # during mode/source transitions. See: https://github.com/mjcumming/wiim/issues/157
            if (
                self.player._upnp_client
                and self.player._upnp_client.rendering_control
                and self.player.upnp_is_healthy is not False
            ):
                try:
                    volume_from_upnp = await self.player._upnp_client.get_volume()
                    mute_from_upnp = await self.player._upnp_client.get_mute()
                    if volume_from_upnp is not None:
                        status.volume = volume_from_upnp
                        observed_volume = True
                    if mute_from_upnp is not None:
                        status.mute = mute_from_upnp
                        observed_mute = True
                except Exception as err:
                    _LOGGER.debug("UPnP GetVolume failed for slave %s: %s", self.player.host, err)

            self.player._status_model = status

            # volume_level / is_muted read the synchronizer first. Physical-button
            # and app changes on a slave only arrive via this poll (HA does not
            # subscribe to UPnP events), so we must push slave-local volume/mute
            # without playback/metadata (those stay master-propagated).
            # Only stamp fields observed this cycle so a missing reading cannot
            # refresh a stale cache timestamp over a newer UPnP event.
            # See: https://github.com/mjcumming/wiim/issues/269
            http_update: dict[str, Any] = {}
            if observed_volume and status.volume is not None:
                http_update["volume"] = status.volume
            if observed_mute and status.mute is not None:
                http_update["muted"] = status.mute
            if http_update:
                self.player._state_synchronizer.update_from_http(http_update)

            self.player._last_refresh = time.time()
            self.player._available = True
            return status

        # MASTERS/SOLO: Full player status polling (getPlayerStatusEx)
        status = await self.player.client.get_player_status_model()

        # Try UPnP GetVolume first if available, fallback to HTTP
        # Skip if UPnP is marked unhealthy to avoid stressing the device's UPnP server
        # during mode/source transitions. See: https://github.com/mjcumming/wiim/issues/157
        upnp_volume: int | None = None
        upnp_mute: bool | None = None
        upnp_source: str | None = None

        if (
            self.player._upnp_client
            and self.player._upnp_client.rendering_control
            and self.player.upnp_is_healthy is not False
        ):
            try:
                upnp_volume = await self.player._upnp_client.get_volume()
                upnp_mute = await self.player._upnp_client.get_mute()
                _LOGGER.debug(
                    "Got volume from UPnP for %s: volume=%s, mute=%s",
                    self.player.client.host,
                    upnp_volume,
                    upnp_mute,
                )
            except Exception as err:
                _LOGGER.debug(
                    "UPnP GetVolume failed for %s: %s (falling back to HTTP)",
                    self.player.client.host,
                    err,
                )

            # Poll source via GetControlDeviceInfo for devices that prefer UPnP for source
            # (e.g. Audio Pro MkII: HTTP getStatusEx returns mode=0 when idle, masking actual input).
            # Skip when HTTP already returned a valid streaming source to avoid an unnecessary round-trip.
            http_source = status.source if status else None
            if (
                self.player._profile is not None
                and self.player._profile.state_sources.source == "upnp"
                and http_source in (None, "idle")
            ):
                try:
                    info = await self.player._upnp_client.get_control_device_info()
                    play_mode = info.get("PlayMode")
                    if play_mode is not None:
                        mapped = MODE_MAP.get(str(play_mode))
                        if mapped and mapped != "idle":
                            upnp_source = mapped
                            _LOGGER.debug(
                                "Got source from UPnP GetControlDeviceInfo for %s: PlayMode=%s -> %s",
                                self.player.client.host,
                                play_mode,
                                upnp_source,
                            )
                except Exception as err:
                    _LOGGER.debug(
                        "UPnP GetControlDeviceInfo failed for %s: %s",
                        self.player.client.host,
                        err,
                    )

        # Audio Pro MkII getStatusEx has no status/play_state. Home Assistant
        # polls; it does not subscribe to UPnP events, so read AVTransport here
        # the same way volume is read above. See wiim #274.
        if status is not None and status.play_state is None:
            upnp_play_state = await self._poll_upnp_transport_state()
            if upnp_play_state is not None:
                status.play_state = upnp_play_state

        # Update StateSynchronizer with HTTP data
        status_dict = status.model_dump(exclude_none=False) if status else {}
        if "entity_picture" in status_dict:
            status_dict["image_url"] = status_dict.pop("entity_picture")
        for field_name in ["title", "artist", "album", "image_url"]:
            if field_name not in status_dict:
                status_dict[field_name] = None

        # Override volume/mute/source with UPnP values if available (UPnP preferred)
        if upnp_volume is not None:
            status_dict["volume"] = upnp_volume
        if upnp_mute is not None:
            status_dict["muted"] = upnp_mute
        if upnp_source is not None:
            status_dict["source"] = upnp_source

        # A missing HTTP status field dumps as play_state=None. Writing that
        # None clears the synchronizer on every poll (MkII never sends it).
        if status_dict.get("play_state") is None:
            status_dict.pop("play_state", None)

        self.player._state_synchronizer.update_from_http(status_dict)

        # Update UPnP health tracker with HTTP poll data
        if self.player._upnp_health_tracker:
            # Convert volume to int (0-100) if it's a float (0.0-1.0)
            volume = status_dict.get("volume")
            if isinstance(volume, float) and 0.0 <= volume <= 1.0:
                volume = round(volume * 100)
            elif volume is not None:
                volume = int(volume)

            poll_state = {
                "play_state": status_dict.get("play_state"),
                "volume": volume,
                "muted": status_dict.get("muted"),
                "title": status_dict.get("title"),
                "artist": status_dict.get("artist"),
                "album": status_dict.get("album"),
            }
            self.player._upnp_health_tracker.on_poll_update(poll_state)

        # Preserve optimistic source if new status doesn't have one (e.g., when mode=0 is ignored)
        # This prevents optimistic sources set by set_source() from being cleared when device reports mode=0
        # See: https://github.com/mjcumming/wiim/issues/138
        if status and not status.source and self.player._status_model and self.player._status_model.source:
            # Preserve existing source - device may have reported mode=0 which correctly doesn't set source="idle"
            # but we should keep the optimistic source that was set by set_source()
            status.source = self.player._status_model.source

        # Preserve optimistic source if it was recently set
        # Device status endpoint may return stale source data after a switch
        source_preservation_window = 5.0  # seconds to preserve optimistic source
        if (
            status
            and self.player._status_model
            and self.player._status_model.source
            and self.player._last_source_set_time > 0
            and (time.time() - self.player._last_source_set_time) < source_preservation_window
        ):
            # Recently set source via set_source() - preserve the optimistic value
            status.source = self.player._status_model.source

        # getPlayerStatus eq stays at flat after EQLoad on current firmware (wiim #165).
        # Keep a verified EQGetBand name instead of the stale status value.
        if status is not None:
            self._set_eq_source(status.source)
        polled_eq_preset = status.eq_preset if status else None
        kept_eq_preset = self._eq_preset_to_keep(polled_eq_preset) if status else None
        if status is not None and kept_eq_preset is not None:
            status.eq_preset = kept_eq_preset
        self._last_status_eq_preset = polled_eq_preset

        # Preserve optimistic loop_mode (shuffle/repeat) if it was recently set
        # Device status endpoint may return stale loop_mode data after a change.
        loop_mode_preservation_window = 60.0  # seconds to preserve optimistic loop_mode
        if (
            status
            and self.player._status_model
            and self.player._status_model.loop_mode is not None
            and self.player._last_loop_mode_set_time > 0
            and (time.time() - self.player._last_loop_mode_set_time) < loop_mode_preservation_window
        ):
            # Recently set loop_mode via set_shuffle()/set_repeat() - preserve the optimistic value
            status.loop_mode = self.player._status_model.loop_mode

        self.player._status_model = status

        # Update state synchronizer with preserved optimistic values
        # This ensures the synchronizer (which properties read from) has the correct optimistic state
        # even if the HTTP poll returned stale data
        optimistic_updates = {}
        if (
            status
            and self.player._status_model
            and self.player._status_model.source
            and self.player._last_source_set_time > 0
            and (time.time() - self.player._last_source_set_time) < source_preservation_window
        ):
            # Update synchronizer with preserved optimistic source
            optimistic_updates["source"] = self.player._status_model.source

        if kept_eq_preset is not None and not _eq_names_match(polled_eq_preset, kept_eq_preset):
            # Update synchronizer with the EQGetBand or optimistic preset
            optimistic_updates["eq_preset"] = kept_eq_preset

        if optimistic_updates:
            # Update state synchronizer with preserved optimistic values
            # Use source="optimistic" to distinguish from HTTP polling data
            self.player._state_synchronizer.update_from_http(optimistic_updates, source="optimistic")

        # Enrich metadata if playing a stream
        await self._stream_enricher.enrich_if_needed(status)

        self.player._last_refresh = time.time()
        self.player._available = True

        return status

    async def _refresh_device_info(self) -> None:
        """Fetch device info and update profile."""
        device_info = await self.player.client.get_device_info_model()
        self.player._device_info = device_info
        # Update device profile when device_info changes
        self.player._update_profile_from_device_info()

    async def _seed_source_after_profile(self) -> None:
        """Seed source via GetControlDeviceInfo after profile is established on full refresh.

        _refresh_core_status() runs before device info is fetched, so on the initial full
        refresh the profile isn't set yet and GetControlDeviceInfo is skipped. This method
        re-runs the source poll once the profile is known, so the source is correct
        immediately after startup rather than waiting for the first incremental refresh.
        """
        if (
            self.player._profile is None
            or self.player._profile.state_sources.source != "upnp"
            or not self.player._upnp_client
            or not self.player._upnp_client.rendering_control
            or self.player.source not in (None, "idle")
        ):
            return

        try:
            info = await self.player._upnp_client.get_control_device_info()
            play_mode = info.get("PlayMode")
            if play_mode is not None:
                mapped = MODE_MAP.get(str(play_mode))
                if mapped and mapped != "idle":
                    self.player._state_synchronizer.update_from_http({"source": mapped})
                    _LOGGER.debug(
                        "Seeded source from GetControlDeviceInfo after profile set for %s: PlayMode=%s -> %s",
                        self.player.client.host,
                        play_mode,
                        mapped,
                    )
        except Exception as err:
            _LOGGER.debug(
                "GetControlDeviceInfo source seed failed for %s: %s",
                self.player.client.host,
                err,
            )

    async def _poll_upnp_transport_state(self) -> _PlayerPlayState | None:
        """Return normalized play state from AVTransport.GetTransportInfo.

        Used when the device profile says play state comes from UPnP and the
        HTTP status payload did not include one. WiiM devices that already
        report ``status`` over HTTP do not reach this call.
        """
        profile = self.player._profile
        upnp = self.player._upnp_client
        if (
            profile is None
            or profile.state_sources.play_state != "upnp"
            or upnp is None
            or not upnp.av_transport
            or self.player.upnp_is_healthy is False
        ):
            return None

        try:
            transport = await upnp.get_transport_info()
        except Exception as err:
            _LOGGER.debug(
                "UPnP GetTransportInfo failed for %s: %s",
                self.player.client.host,
                err,
            )
            return None

        if not isinstance(transport, dict):
            return None
        raw_state = transport.get("CurrentTransportState")
        if not raw_state:
            return None
        normalized = _coerce_player_play_state(normalize_play_state(str(raw_state)))
        _LOGGER.debug(
            "Got play_state from UPnP GetTransportInfo for %s: %s -> %s",
            self.player.client.host,
            raw_state,
            normalized,
        )
        return normalized

    async def _seed_transport_after_profile(self) -> None:
        """Seed play state via GetTransportInfo once the profile is known.

        The first full refresh fetches status before device info, so the MkII
        profile is not set yet and ``_refresh_core_status`` skips the transport
        poll. This fills that gap on startup.
        """
        if self.player.is_slave:
            return
        status = self.player._status_model
        if status is None or status.play_state is not None:
            return

        upnp_play_state = await self._poll_upnp_transport_state()
        if upnp_play_state is None:
            return

        status.play_state = upnp_play_state
        self.player._state_synchronizer.update_from_http({"play_state": upnp_play_state})
        _LOGGER.debug(
            "Seeded play_state from GetTransportInfo after profile set for %s: %s",
            self.player.client.host,
            upnp_play_state,
        )

    async def _handle_triggers(self, status: PlayerStatus, track_changed: bool) -> None:
        """Handle trigger-based fetching (track change, source change, EQ change).

        Args:
            status: Current player status.
            track_changed: Whether the track changed this refresh cycle (computed once
                by :meth:`refresh` and shared across all consumers).
        """
        # Initialize polling strategy if needed (uses device capabilities)
        if self._polling_strategy is None:
            self._polling_strategy = PollingStrategy(self.player.client.capabilities)

        # Detect EQ preset change (trigger full EQ info fetch)
        current_eq_preset = status.eq_preset if status else None
        eq_preset_changed = self._last_eq_preset is not None and not _eq_names_match(
            current_eq_preset, self._last_eq_preset
        )
        # Initialize on first run (don't trigger fetch on first detection)
        if self._last_eq_preset is None:
            self._last_eq_preset = current_eq_preset
        elif eq_preset_changed:
            self._last_eq_preset = current_eq_preset
            # Ask the periodic EQGetBand read to confirm this poll. One fetch per cycle.
            if self.player.client.capabilities.get("supports_eq", False):
                self.player._eq_band_reconcile = True

        # Detect source change (trigger audio output fetch)
        current_source = status.source if status else None
        source_changed = self._last_source is not None and current_source != self._last_source
        # Initialize on first run
        if self._last_source is None:
            self._last_source = current_source
        elif source_changed:
            self._last_source = current_source
            # Filename fallback is for URL/network playback. Keep it when
            # switching *to* wifi/network (play_url just changed the source).
            # Clear it for physical inputs and other sources (#263).
            if not _is_url_playback_source(current_source):
                self.player._last_played_url = None
            if status:
                status.title = None
                status.artist = None
                status.album = None
                status.duration = None

        # Check if we need to enrich metadata (title/artist are Unknown - common with Bluetooth AVRCP)
        status_title = status.title if status else None
        status_artist = status.artist if status else None
        needs_metadata_enrichment = (not is_valid_metadata_value(status_title)) or (
            not is_valid_metadata_value(status_artist)
        )

        if track_changed or needs_metadata_enrichment:
            # Track changed OR metadata needs enrichment (Bluetooth AVRCP case)
            try:
                metadata = await self.player.client.get_meta_info()
                self.player._metadata = metadata if metadata else None
                # Track last successful/attempted getMetaInfo fetch so periodic refresh
                # doesn't immediately re-fetch in the same refresh cycle.
                self.player._last_metadata_check = time.time()

                # Apply title/artist/album from getMetaInfo when status values are "Unknown"
                # This is critical for Bluetooth AVRCP sources where getPlayerStatusEx returns "Unknown"
                # but getMetaInfo has the actual track info
                if metadata and "metaData" in metadata:
                    meta_data = metadata["metaData"]
                    update: dict[str, Any] = {}

                    # Extract and apply title if status has invalid value
                    meta_title = meta_data.get("title")
                    if (
                        meta_title
                        and is_valid_metadata_value(meta_title)
                        and (not is_valid_metadata_value(status_title))
                    ):
                        update["title"] = meta_title
                        update["Title"] = meta_title
                        if status:
                            status.title = meta_title

                    # Extract and apply artist if status has invalid value
                    meta_artist = meta_data.get("artist")
                    if (
                        meta_artist
                        and is_valid_metadata_value(meta_artist)
                        and (not is_valid_metadata_value(status_artist))
                    ):
                        update["artist"] = meta_artist
                        update["Artist"] = meta_artist
                        if status:
                            status.artist = meta_artist

                    # Extract and apply album if status has invalid value
                    status_album = status.album if status else None
                    meta_album = meta_data.get("album")
                    if (
                        meta_album
                        and is_valid_metadata_value(meta_album)
                        and (not is_valid_metadata_value(status_album))
                    ):
                        update["album"] = meta_album
                        update["Album"] = meta_album
                        if status:
                            status.album = meta_album

                    if update:
                        _LOGGER.debug("Applied metadata from getMetaInfo: %s", update)
                        # Update state synchronizer
                        self.player._state_synchronizer.update_from_http(update, timestamp=time.time())
            except Exception as err:
                _LOGGER.debug("Failed to fetch metadata for %s: %s", self.player.host, err)
                self.player._metadata = None

    async def _refresh_periodic_data(self, full: bool, status: PlayerStatus, track_changed: bool) -> None:
        """Refresh periodic data (audio output, EQ presets, presets, BT history).

        Args:
            full: Whether this is a full refresh.
            status: Current player status.
            track_changed: Whether the track changed this refresh cycle (computed once
                by :meth:`refresh` and shared across all consumers).
        """
        now = time.time()

        # Detect source change
        current_source = status.source if status else None
        source_changed = self._last_source is not None and current_source != self._last_source
        eq_source_changed = self._set_eq_source(current_source)

        # getMetaInfo (Audio Quality Metadata) - Fetch on startup, full refresh, track change,
        # or periodically while playing (every 60s).
        #
        # Rationale:
        # - Bitrate/sample rate/bit depth live ONLY in getMetaInfo, not in getPlayerStatusEx.
        # - Track-change detection can miss first track (signature not yet established) and
        #   some radio sources where title/artist are stable.
        # - Periodic refresh while playing ensures integrations see these fields reliably.
        is_playing = bool(status and status.play_state and status.play_state in PLAYING_STATES)
        # Skip entirely on devices that don't implement getMetaInfo (e.g. some Arylic models
        # that return "unknown command"); otherwise we'd call it every poll for nothing.
        # See https://github.com/mjcumming/wiim/issues/248
        should_fetch_metainfo = self.player.supports_metadata and (
            full
            or self.player._metadata is None
            or (
                is_playing
                and self._polling_strategy
                and self._polling_strategy.should_fetch_configuration(self.player._last_metadata_check, now=now)
            )
        )
        if should_fetch_metainfo and hasattr(self.player.client, "get_meta_info"):
            try:
                meta_info = await self.player.client.get_meta_info()
                self.player._metadata = meta_info if meta_info else None
            except Exception as err:
                _LOGGER.debug("Failed to fetch getMetaInfo metadata for %s: %s", self.player.host, err)
                self.player._metadata = None
            finally:
                self.player._last_metadata_check = now

        # Audio Output Status - Fetch on first refresh, full refresh, source change, or periodically (every 60s)
        # CRITICAL: Fetch on startup (when None) so audio_output_mode property works immediately
        # Source changes may indicate output mode changes (e.g., Bluetooth -> WiFi)
        # Periodic fetch ensures output mode stays current even without activity
        audio_output_supported = self.player.client.capabilities.get("supports_audio_output", False)
        should_fetch_audio_output = (
            full
            or self.player._audio_output_status is None
            or source_changed
            or (
                self._polling_strategy
                and self._polling_strategy.should_fetch_audio_output(
                    self.player._last_audio_output_check,
                    source_changed,
                    audio_output_supported,
                    now=now,
                )
            )
            # DLNA Out was just turned on (ADR 026): audiocast follows when casting resumes
            or now < self.player._dlna_out_settle_until
        )
        if should_fetch_audio_output and audio_output_supported:
            audio_cast_before = self.player.is_audio_cast_active
            try:
                # Use player-level method which automatically updates the cache
                audio_output_status = await self.player.get_audio_output_status()
                if audio_output_status is None:
                    # API call failed - clear cached state to avoid showing stale information
                    self.player._audio_output_status = None
                self.player._last_audio_output_check = now
                # DLNA Out (ADR 026): audiocast flipped, so the renderer list is stale; read it in
                # this refresh (below) instead of waiting for the 60 second tier.
                if audio_output_status is not None and self.player.is_audio_cast_active != audio_cast_before:
                    self.player._last_dlna_out_check = 0
            except Exception as err:
                _LOGGER.debug("Failed to fetch audio output status for %s: %s", self.player.host, err)
                # Clear cached state on exception to avoid showing stale information
                self.player._audio_output_status = None

        # Output catalog. A plugged-in USB DAC changes this list, so it refreshes
        # on the configuration tier rather than on every playback poll.
        should_fetch_sound_card_modes = audio_output_supported and (
            full
            or self.player._sound_card_output_modes is None
            or (
                self._polling_strategy
                and self._polling_strategy.should_fetch_configuration(
                    self.player._last_sound_card_output_check, now=now
                )
            )
        )
        if should_fetch_sound_card_modes and hasattr(self.player.client, "get_sound_card_mode_support_list"):
            try:
                rows = await self.player.client.get_sound_card_mode_support_list()
                self.player._sound_card_output_modes = rows if isinstance(rows, list) else []
            except Exception as err:
                _LOGGER.debug("Failed to fetch sound card output modes for %s: %s", self.player.host, err)
                self.player._sound_card_output_modes = []
            finally:
                self.player._last_sound_card_output_check = now

        # Saved lists change infrequently and are independent of track changes.
        # A new input invalidates the graphic list and needs an immediate read.
        eq_supported = self.player.client.capabilities.get("supports_eq", False)
        last_eq_list_check = self.player._last_eq_presets_check or 0
        eq_list_interval = (
            EQ_PRESET_INITIAL_RETRY_INTERVAL if self.player._eq_presets is None else EQ_PRESET_LIST_INTERVAL
        )
        should_fetch_eq_presets = full or not last_eq_list_check or now - last_eq_list_check >= eq_list_interval
        if should_fetch_eq_presets and eq_supported:
            source = self.player._eq_state_source
            revision = self.player._eq_state_revision
            try:
                eq_presets = await self.player.client.get_eq_presets()
                if source == self.player._eq_state_source and revision == self.player._eq_state_revision:
                    self.player._eq_presets = eq_presets
                    self.player._last_eq_presets_check = now
            except Exception as err:
                _LOGGER.debug("Failed to fetch EQ presets for %s: %s", self.player.host, err)
                if source == self.player._eq_state_source and revision == self.player._eq_state_revision:
                    self.player._last_eq_presets_check = now

        # EQGetBand - enabled flag and preset name. Active state retains its own
        # shorter cadence and can change without the saved preset list changing.
        should_fetch_eq_status = (
            full
            or track_changed
            or eq_source_changed
            or self.player._eq_enabled is None
            or self.player._eq_band_reconcile
            or (
                self._polling_strategy
                and self._polling_strategy.should_fetch_eq_info(
                    self.player._last_eq_status_check, eq_supported, now=now
                )
            )
        )
        if not eq_supported:
            self.player._eq_band_reconcile = False
        elif should_fetch_eq_status:
            source = self.player._eq_state_source
            revision = self.player._eq_state_revision
            try:
                eq_data = await self.player.client.get_eq()
                if (
                    source == self.player._eq_state_source
                    and revision == self.player._eq_state_revision
                    and self._remember_eq_band(eq_data)
                ):
                    self.player._last_eq_status_check = now
            except Exception as err:
                _LOGGER.debug("Failed to fetch EQ status for %s: %s", self.player.host, err)
                # Don't clear enabled/name - keep previous values if fetch fails
            finally:
                if source == self.player._eq_state_source and revision == self.player._eq_state_revision:
                    self.player._eq_band_reconcile = False

        # Channel balance (WiiM HTTP getChannelBalance only; no UPnP event path)
        cb_supported = self.player.client.capabilities.get("supports_channel_balance", False)
        should_fetch_channel_balance = full or (
            self._polling_strategy
            and self._polling_strategy.should_fetch_eq_info(
                self.player._last_channel_balance_check, cb_supported, now=now
            )
        )
        if should_fetch_channel_balance and cb_supported:
            try:
                await self.player.get_channel_balance()
            except Exception as err:
                _LOGGER.debug("Failed to fetch channel balance for %s: %s", self.player.host, err)
            finally:
                self.player._last_channel_balance_check = now

        # Preset Stations (playback presets) - Fetch on full refresh, track change, or periodically (every 60s)
        # Track changes may indicate preset changes (user switched to different preset/station)
        # Periodic fetch ensures preset names stay current even without activity (fixes issue #118)
        presets_supported = self.player.client.capabilities.get("supports_presets", False)
        should_fetch_presets = (
            full
            or track_changed
            or (
                self._polling_strategy
                and self._polling_strategy.should_fetch_presets(
                    self.player._last_presets_check, presets_supported, now=now
                )
            )
        )
        if should_fetch_presets and presets_supported:
            try:
                presets = await self.player.client.get_presets()
                self.player._presets = presets if presets else []
                self.player._last_presets_check = now
            except Exception as err:
                _LOGGER.debug("Failed to fetch presets for %s: %s", self.player.host, err)
                self.player._presets = []

        # Bluetooth History (paired devices) - Fetch on full refresh, track change, or periodically (every 60s)
        # Track changes may indicate BT device changes (user connected/disconnected device)
        # Periodic fetch ensures BT device list stays current even without activity
        should_fetch_bt = (
            full
            or track_changed
            or (
                self._polling_strategy
                and self._polling_strategy.should_fetch_configuration(self.player._last_bt_history_check, now=now)
            )
        )
        if should_fetch_bt:
            try:
                bluetooth_history = await self.player.client.get_bluetooth_history()
                self.player._bluetooth_history = bluetooth_history if bluetooth_history else []
                self.player._last_bt_history_check = now
            except Exception as err:
                _LOGGER.debug("Failed to fetch Bluetooth history for %s: %s", self.player.host, err)
                self.player._bluetooth_history = []

        # Subwoofer status — supports_subwoofer is set in capabilities detection (getSubLPF probe).
        # Here we only refresh the cached dict when support is True or still unknown (None).
        subwoofer_supported = self.player.client.capabilities.get("supports_subwoofer")
        should_fetch_subwoofer = full or (
            self._polling_strategy
            and self._polling_strategy.should_fetch_subwoofer(
                self.player._last_subwoofer_check, subwoofer_supported, now=now
            )
        )
        if should_fetch_subwoofer and subwoofer_supported is not False:
            try:
                subwoofer_status = await self.player.client.get_subwoofer_status_raw()
                if subwoofer_status is not None:
                    self.player._subwoofer_status = subwoofer_status
                    self.player._last_subwoofer_check = now
                    if subwoofer_supported is None:
                        self.player.client._capabilities["supports_subwoofer"] = True
            except Exception as err:
                _LOGGER.debug("Failed to fetch subwoofer status for %s: %s", self.player.host, err)

        # MCU tone registers (bass/treble/sub level/night mode) — supports_mcu_eq from the connect-time
        # passthrough probe. Configuration tier, so changes made in the vendor app show up within ~60s.
        # A missing key means "not probed" (e.g. capabilities cached by an older version): don't touch the port.
        mcu_eq_supported = self.player.client.capabilities.get("supports_mcu_eq", False)
        should_fetch_mcu_eq = mcu_eq_supported is not False and (
            full
            or (
                self._polling_strategy
                and self._polling_strategy.should_fetch_configuration(self.player._last_mcu_eq_check, now=now)
            )
        )
        if should_fetch_mcu_eq:
            mcu_eq_status = None
            try:
                mcu_eq_status = await self.player.get_mcu_eq_status()
            except Exception as err:
                _LOGGER.debug("Failed to fetch MCU EQ status for %s: %s", self.player.host, err)
            self.player._last_mcu_eq_check = now
            if mcu_eq_supported is None:
                # Inconclusive probe: a good read settles it; repeated failures (e.g. a firewall dropping
                # the port, which costs a connect timeout each time) settle it the other way.
                if mcu_eq_status is not None:
                    self.player.client._capabilities["supports_mcu_eq"] = True
                    self.player._mcu_eq_failed_reads = 0
                else:
                    self.player._mcu_eq_failed_reads += 1
                    if self.player._mcu_eq_failed_reads >= MCU_EQ_MAX_INCONCLUSIVE_READS:
                        self.player.client._capabilities["supports_mcu_eq"] = False
                        _LOGGER.debug(
                            "MCU EQ passthrough on %s did not answer %d reads; treating as unsupported",
                            self.player.host,
                            MCU_EQ_MAX_INCONCLUSIVE_READS,
                        )

        # 12V trigger — supports_trigger_out from static model (ADR 016/019); configuration-tier read.
        trigger_out_supported = bool(self.player.client.capabilities.get("supports_trigger_out", False))
        should_fetch_trigger_out = full or (
            self._polling_strategy
            and self._polling_strategy.should_fetch_trigger_out(
                self.player._last_trigger_out_check, trigger_out_supported, now=now
            )
        )
        if should_fetch_trigger_out and trigger_out_supported:
            try:
                trigger_on = await self.player.get_trigger_out_status()
                if trigger_on is not None:
                    self.player._last_trigger_out_check = now
            except Exception as err:
                _LOGGER.debug("Failed to fetch 12V trigger status for %s: %s", self.player.host, err)

        # WiiM Voice Remote (ADR 025). supports_ble_remote is probed at connect. True or None
        # (inconclusive) polls getblehidstatus; False never does. Every 60s while a remote is
        # paired, every 5 minutes otherwise. getStatusEx is not polled for this (ADR 024).
        ble_remote_supported = self.player.client.capabilities.get("supports_ble_remote", False)
        if ble_remote_supported is not False:
            strategy = self._polling_strategy
            identity = self.player._ble_remote_identity
            paired = bool(identity and identity.paired)
            if full or (
                strategy
                and strategy.should_fetch_ble_remote(
                    self.player._last_ble_remote_identity_check,
                    True,
                    paired=paired,
                    now=now,
                )
            ):
                try:
                    await self.player._refresh_ble_remote_identity()
                    identity = self.player._ble_remote_identity
                    if identity is not None and identity.paired:
                        await self.player.get_remote_volume_step()
                except Exception as err:
                    _LOGGER.debug("Failed to fetch BLE remote status for %s: %s", self.player.host, err)
                finally:
                    self.player._last_ble_remote_identity_check = now

        # DLNA Out (ADR 026). supports_dlna_out is probed at connect (WiiM-class devices only). True or
        # None (inconclusive) polls audio_cast:get_speaker_list every 60s while the app toggle is on or
        # unknown; while it is known to be off only the toggle is re-read, every 5 minutes. False never
        # polls. A write that was rejected, or an audiocast change, sets the check time to 0, which
        # makes the state due here. After set_dlna_out_enabled(True) it is due on every refresh for
        # DLNA_OUT_SETTLE_WINDOW seconds.
        if self.player.client.capabilities.get("supports_dlna_out", False) is not False:
            strategy = self._polling_strategy
            revision = self.player._dlna_out_revision
            if (
                full
                # The toggle was just turned on: the list fills over the next seconds
                or now < self.player._dlna_out_settle_until
                or (
                    strategy
                    and strategy.should_fetch_dlna_out(
                        self.player._last_dlna_out_check, True, enabled=self.player._dlna_out_enabled, now=now
                    )
                )
            ):
                try:
                    await self.player._refresh_dlna_renderers()
                except Exception as err:
                    _LOGGER.debug("Failed to fetch DLNA Out renderers for %s: %s", self.player.host, err)
                finally:
                    # A write during the read already marked the list due; keep that mark.
                    if self.player._dlna_out_revision == revision:
                        self.player._last_dlna_out_check = now

        # Status LED — supports_led_switch from device class (ADR 005); read via LED_SWITCH_GET when available
        led_supported = bool(self.player.client.capabilities.get("supports_led_switch", False))
        should_fetch_led = full or (
            self._polling_strategy
            and self._polling_strategy.should_fetch_led_indicator(
                self.player._last_led_indicator_check, led_supported, now=now
            )
        )
        if should_fetch_led and led_supported:
            try:
                await self.player.get_led_indicator()
                self.player._last_led_indicator_check = now
            except Exception as err:
                _LOGGER.debug("Failed to fetch LED indicator status for %s: %s", self.player.host, err)

        # LCD — supports_display_config is model-based (ADR 005). Read-only GET, same 60s tier as the LED.
        display_supported = bool(self.player.client.capabilities.get("supports_display_config", False))
        should_fetch_display = full or (
            self._polling_strategy
            and self._polling_strategy.should_fetch_led_indicator(
                self.player._last_display_check, display_supported, now=now
            )
        )
        if should_fetch_display and display_supported:
            try:
                await self.player.get_display_config()
                self.player._last_display_check = now
            except Exception as err:
                _LOGGER.debug("Failed to fetch display status for %s: %s", self.player.host, err)

        # DAC digital filter. Names are fetched once; the current index uses the 60s tier.
        filter_supported = bool(self.player.client.capabilities.get("supports_digital_filter", False))
        should_fetch_filter = full or (
            self._polling_strategy
            and self._polling_strategy.should_fetch_led_indicator(
                self.player._last_digital_filter_check, filter_supported, now=now
            )
        )
        if should_fetch_filter and filter_supported:
            try:
                if not self.player._digital_filters:
                    types = await self.player.client.get_digital_filter_types()
                    if types:
                        self.player._digital_filters = types
                index = await self.player.client.get_digital_filter_index()
                if index is not None:
                    self.player._digital_filter_index = index
                self.player._last_digital_filter_check = now
            except Exception as err:
                _LOGGER.debug("Failed to fetch DAC digital filter for %s: %s", self.player.host, err)

        # Idle time before standby. Same 60s tier as other configuration reads.
        standby_supported = bool(self.player.client.capabilities.get("supports_standby_timeout", False))
        should_fetch_standby = full or (
            self._polling_strategy
            and self._polling_strategy.should_fetch_led_indicator(
                self.player._last_standby_timeout_check, standby_supported, now=now
            )
        )
        if should_fetch_standby and standby_supported:
            try:
                seconds = await self.player.client.get_standby_timeout()
                if seconds is not None:
                    self.player._standby_timeout = seconds
                self.player._last_standby_timeout_check = now
            except Exception as err:
                _LOGGER.debug("Failed to fetch standby timeout for %s: %s", self.player.host, err)

        # PEQ names are cached independently of the current input's active state.
        peq_supported = bool(self.player.client.capabilities.get("supports_peq", False))
        last_peq_list_check = self.player._last_peq_presets_check or 0
        peq_list_interval = (
            EQ_PRESET_INITIAL_RETRY_INTERVAL if self.player._peq_presets is None else EQ_PRESET_LIST_INTERVAL
        )
        if peq_supported and (full or not last_peq_list_check or now - last_peq_list_check >= peq_list_interval):
            try:
                await self.player._refresh_peq_presets()
            except Exception as err:
                _LOGGER.debug("Failed to fetch PEQ presets for %s: %s", self.player.host, err)

        should_fetch_peq = (
            full
            or eq_source_changed
            or self.player._peq_enabled is None
            or (
                self._polling_strategy
                and self._polling_strategy.should_fetch_led_indicator(
                    self.player._last_peq_state_check, peq_supported, now=now
                )
            )
        )
        if should_fetch_peq and peq_supported:
            try:
                await self.player.refresh_peq_preset()
                self.player._last_peq_state_check = now
            except Exception as err:
                _LOGGER.debug("Failed to fetch PEQ state for %s: %s", self.player.host, err)
        # RoomFit profiles and state remain on their existing configuration tier.
        should_fetch_room = full or (
            self._polling_strategy
            and self._polling_strategy.should_fetch_led_indicator(
                self.player._last_room_correction_check, peq_supported, now=now
            )
        )
        if should_fetch_room and peq_supported:
            try:
                settings = await self.player.client.get_room_correction()
                profiles = await self.player.client.get_room_correction_profiles()
                self.player._room_correction_enabled = bool(settings.enabled)
                self.player._room_correction_name = str(settings.name or "")
                self.player._room_correction_profiles = list(profiles)
                self.player._last_room_correction_check = now
            except Exception as err:
                _LOGGER.debug("Failed to fetch RoomFit for %s: %s", self.player.host, err)

    async def _finalize_refresh(self, track_changed: bool) -> None:
        """Finalize refresh: sync group state, enrich metadata, propagate, notify.

        Args:
            track_changed: Whether the track changed this refresh cycle (computed once
                by :meth:`refresh`). Passed explicitly because check_track_changed has
                already consumed the latch earlier in this cycle.
        """
        # Synchronize group state from device state
        from .groupops import GroupOperations

        await GroupOperations(self.player)._synchronize_group_state()

        # Role detection must run first: a device that has just left a group
        # needs its independent solo mode, not the previous group channel.
        mode_support = self.player.client.capabilities.get("supports_output_channel_mode")
        if self.player.is_solo and mode_support is not False:
            try:
                if mode_support is None:
                    mode_support, mode = await self.player.client._probe_channel_mode()
                    self.player.client.capabilities["supports_output_channel_mode"] = mode_support
                    if mode_support:
                        self.player.client.capabilities["supports_output_channel"] = True
                else:
                    mode = await self.player.client.get_channel_mode()
                if mode_support:
                    self.player._output_channel_mode = mode
            except WiiMError as err:
                _LOGGER.debug("Failed to read standalone channel mode for %s: %s", self.player.host, err)

        # HTTP polling path: enrich artwork/metadata on track change (refreshes a valid
        # but stale previous-track URL) or when artwork/metadata is missing.
        merged = self.player._state_synchronizer.get_merged_state()
        await self.player._coverart_mgr.enrich_metadata_on_track_change(merged, track_changed=track_changed)

        # If this is a master, propagate enriched metadata to all linked slaves.
        if self.player.is_master and self.player._group and self.player._group.slaves:
            self.player._group_ops.propagate_metadata_to_slaves()

        # Notify callback
        if self.player._on_state_changed:
            try:
                self.player._on_state_changed()
            except Exception as err:
                _LOGGER.debug("Error calling on_state_changed callback for %s: %s", self.player.host, err)

    def _handle_refresh_error(self, err: Exception) -> None:
        """Handle refresh errors.

        Args:
            err: Exception that occurred during refresh.
        """
        device_context = f"host={self.player.host}"
        if self.player._device_info:
            device_context += f", model={self.player._device_info.model}, firmware={self.player._device_info.firmware}"
        _LOGGER.warning("Failed to refresh state for %s: %s", device_context, err)
        self.player._available = False
        raise

    async def get_device_info(self) -> DeviceInfo:
        """Get device information (always queries device)."""
        return await self.player.client.get_device_info_model()

    async def get_status(self) -> PlayerStatus:
        """Get current player status (always queries device)."""
        return await self.player.client.get_player_status_model()

    async def get_play_state(self) -> str:
        """Get current playback state by querying device."""
        status = await self.get_status()
        return status.play_state or "stop"
