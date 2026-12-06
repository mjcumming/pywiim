"""WiiM Voice Remote (Bluetooth LE) API.

Read-only status plus the remote's volume step setting. Verified on a WiiM Pro Plus
(firmware Linkplay.4.8.833841) with a WiiM Voice Remote; the charging state uses responses from a
WiiM Sound Lite (firmware Linkplay.5.2.829446) with a WiiM Remote 2 LE. Other models and firmware
are not tested.

Sources (see ADR 025):
- ``getStatusEx`` ``BleRemoteControl`` is ``"1"`` whenever the speaker supports a remote, paired or
  not. That flag is read from the device info already fetched at connect. The regular poll does
  not call ``getStatusEx`` again for the remote (ADR 024).
- ``getblehidstatus`` is the remote read: connected, battery, RSSI, name, MAC, firmware, and
  ``powerstatus``. On a WiiM Remote 2 LE, 1 means charging, 0 means off the charger, and 17 means
  on the charger with a full battery. Battery can lag after a battery change. While the remote is
  not connected, battery, RSSI and charging are reported as None.
- Charging is reported only for the remotes in ``RECHARGEABLE_REMOTE_NAMES``. A remote on
  replaceable batteries also sends ``powerstatus`` (always 0), so the name decides.
- ``get_remote_volume_step`` / ``set_remote_volume_step:N`` (N = 1-5) read and write the setting.

This module never builds the commands that pair, remove or update the remote. The BLE MAC is
kept out of ``repr`` and masked in diagnostics.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from ..exceptions import WiiMError
from .constants import (
    API_ENDPOINT_BLE_REMOTE_STATUS,
    API_ENDPOINT_REMOTE_VOLUME_STEP_GET,
    API_ENDPOINT_REMOTE_VOLUME_STEP_SET,
)

_LOGGER = logging.getLogger(__name__)

REMOTE_VOLUME_STEP_MIN = 1
REMOTE_VOLUME_STEP_MAX = 5
REMOTE_VOLUME_STEP_DEFAULT = 1

# Labels as shown in the WiiM Home app (English). Integrations may translate them.
REMOTE_VOLUME_STEPS: Mapping[int, str] = MappingProxyType(
    {
        1: "Fine Adjustment",
        2: "Small Step",
        3: "Medium Step",
        4: "Large Step",
        5: "Quick Adjustment",
    }
)

# Names, as the speaker reports them, of the remotes that have a rechargeable battery. Only these
# report a charging state. A remote that is not listed gets none, also when it is rechargeable:
# add its name here once a real response is known (ADR 025).
RECHARGEABLE_REMOTE_NAMES: frozenset[str] = frozenset({"WiiM Remote 2 LE"})

# Remote 2 LE powerstatus. 1 is charging (LED flashing). 0 is off the charger. 17 is on the
# charger and full (LED solid, "Charging completed"); it stays at 17 until unplugged. Any other
# integer leaves charging unknown and is kept on power_status for diagnostics.
_CHARGING = 1
_NOT_CHARGING = frozenset({0, 17})

_UNPAIRED_MAC = "00:00:00:00:00:00"


def mask_mac(mac: str | None) -> str | None:
    """Return *mac* with every octet masked, or None when there is no MAC."""
    if not mac:
        return None
    return ":".join("XX" for _ in mac.split(":"))


@dataclass(frozen=True)
class BleRemoteIdentity:
    """What ``getblehidstatus`` says about the remote (slow-changing).

    Attributes:
        status: Raw status string (``connected``, ``notconnect``, ``scanning``; others pass through).
        paired: True when a remote is stored (non-empty name and a non-zero MAC).
        name: Remote name, or None when not paired.
        mac: Remote BLE MAC, or None when not paired. Hidden from ``repr``.
        firmware: Remote firmware string such as ``"0054"``, or None.
        battery: Battery percent from this response. It can lag after a battery change.
        rssi: Signal strength in dBm from this response, including a stale value while disconnected.
        power_status: ``powerstatus`` from this response when it is an integer, else None.
    """

    status: str
    paired: bool
    name: str | None
    mac: str | None = field(repr=False)
    firmware: str | None
    battery: int | None
    rssi: int | None
    power_status: int | None = None


@dataclass(frozen=True)
class BleRemoteState:
    """Typed state of the WiiM Voice Remote.

    Attributes:
        paired: True/False from ``getblehidstatus``; None until that has been read.
        connected: Whether the remote is currently connected.
        name: Remote name, None when not paired or not read yet. It is the product name the
            speaker reports (``"WiiM Voice Remote"``, ``"WiiM Remote 2 LE"``) and cannot be
            changed in the WiiM Home app, so it also tells the remote's model.
        mac: Remote BLE MAC, None when not paired or not read yet. Hidden from ``repr``;
            masked by :meth:`diagnostics_dict`.
        firmware: Remote firmware string (for example ``"0054"``), None when unknown.
        battery: Battery level in percent from ``getblehidstatus``; None while not connected.
            The value can lag after a battery change.
        rssi: Signal strength in dBm from ``getblehidstatus``; None while not connected.
        supports_charging: True when the remote's name is in ``RECHARGEABLE_REMOTE_NAMES``.
            False for a remote on replaceable batteries and for a name that is not listed.
        charging: Whether the remote is charging. True for ``powerstatus`` 1, False for 0 and 17.
            None unless ``supports_charging`` is True, the remote is connected and ``powerstatus``
            is one of those values.
        power_status: ``powerstatus`` as reported while connected, whatever the remote, including
            a value ``charging`` does not understand. None when it is not an integer or the remote
            is not connected. For diagnostics: use ``charging``.
    """

    paired: bool | None
    connected: bool
    name: str | None
    mac: str | None = field(repr=False)
    firmware: str | None
    battery: int | None
    rssi: int | None
    supports_charging: bool = False
    charging: bool | None = None
    power_status: int | None = None

    def diagnostics_dict(self) -> dict[str, Any]:
        """Dictionary safe for diagnostics: the BLE MAC is masked."""
        return {
            "paired": self.paired,
            "connected": self.connected,
            "name": self.name,
            "mac": mask_mac(self.mac),
            "firmware": self.firmware,
            "battery": self.battery,
            "rssi": self.rssi,
            "supports_charging": self.supports_charging,
            "charging": self.charging,
            "power_status": self.power_status,
        }


def parse_ble_remote_identity(parsed: Any) -> BleRemoteIdentity | None:
    """Parse a ``getblehidstatus`` body; None when it is not a valid status object.

    The real response includes ``"error":0``, so only a non-zero ``error`` marks an error wrapper.
    """
    if not isinstance(parsed, dict):
        return None
    status = parsed.get("status")
    if not isinstance(status, str) or "name" not in parsed or "mac" not in parsed:
        return None
    error = parsed.get("error", 0)
    if error not in (0, "0", None):
        return None
    name = parsed.get("name")
    mac = parsed.get("mac")
    name = name.strip() if isinstance(name, str) else ""
    mac = mac.strip() if isinstance(mac, str) else ""
    paired = bool(name) and bool(mac) and mac != _UNPAIRED_MAC
    firmware = parsed.get("ver")
    firmware = firmware.strip() if isinstance(firmware, str) else ""
    return BleRemoteIdentity(
        status=status,
        paired=paired,
        name=name or None if paired else None,
        mac=mac if paired else None,
        firmware=firmware or None if paired else None,
        battery=_int_or_none(parsed.get("battery"), 0, 100),
        rssi=_int_or_none(parsed.get("rssi")),
        power_status=_int_or_none(parsed.get("powerstatus")),
    )


def _int_or_none(value: Any, low: int | None = None, high: int | None = None) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = int(str(value).strip())
    except ValueError:
        return None
    if (low is not None and number < low) or (high is not None and number > high):
        return None
    return number


def _charging(supports_charging: bool, power_status: int | None) -> bool | None:
    """True for powerstatus 1, False for 0 and 17, None when charging is not known."""
    if not supports_charging:
        return None
    if power_status == _CHARGING:
        return True
    if power_status in _NOT_CHARGING:
        return False
    return None


def build_ble_remote_state(identity: BleRemoteIdentity | None) -> BleRemoteState | None:
    """Build remote state from one ``getblehidstatus`` read.

    Battery, RSSI and charging are None unless ``status`` is ``connected``. The battery value can
    lag after a battery change. Charging is reported only for a remote whose name is in
    ``RECHARGEABLE_REMOTE_NAMES``: True for ``powerstatus`` 1, False for 0 and 17, None for any
    other value. Returns None when the identity has not been read.
    """
    if identity is None:
        return None
    connected = identity.status == "connected"
    power_status = identity.power_status if connected else None
    supports_charging = identity.name in RECHARGEABLE_REMOTE_NAMES
    return BleRemoteState(
        paired=identity.paired,
        connected=connected,
        name=identity.name,
        mac=identity.mac,
        firmware=identity.firmware,
        battery=identity.battery if connected else None,
        rssi=identity.rssi if connected else None,
        supports_charging=supports_charging,
        charging=_charging(supports_charging, power_status),
        power_status=power_status,
    )


class BleRemoteAPI:
    """WiiM Voice Remote mixin for the client. Read-only except the volume step."""

    async def get_ble_remote_identity(self) -> BleRemoteIdentity | None:
        """Read ``getblehidstatus``.

        Returns:
            The parsed identity, or None when the command is unsupported, the body is not a valid
            status object, or the request failed.
        """
        try:
            response = await self._request(API_ENDPOINT_BLE_REMOTE_STATUS)  # type: ignore[attr-defined]
        except WiiMError as err:
            _LOGGER.debug("getblehidstatus failed: %s", err)
            return None
        return parse_ble_remote_identity(response.parsed)

    async def get_remote_volume_step(self) -> int | None:
        """Read the remote's volume step (1-5), or None when unreadable."""
        try:
            response = await self._request(API_ENDPOINT_REMOTE_VOLUME_STEP_GET)  # type: ignore[attr-defined]
        except WiiMError as err:
            _LOGGER.debug("get_remote_volume_step failed: %s", err)
            return None
        if not isinstance(response.parsed, dict):
            return None
        return _int_or_none(response.parsed.get("remote_volume_step"), REMOTE_VOLUME_STEP_MIN, REMOTE_VOLUME_STEP_MAX)

    async def set_remote_volume_step(self, step: int) -> int:
        """Set the remote's volume step and verify it by reading it back.

        Args:
            step: 1 (Fine Adjustment) to 5 (Quick Adjustment); see ``REMOTE_VOLUME_STEPS``.

        Returns:
            The value the device reports after the write (equal to ``step``).

        Raises:
            ValueError: If ``step`` is not an int from 1 to 5 (nothing is sent).
            WiiMError: If the device rejects the write, or the read-back is missing or differs.
        """
        if (
            isinstance(step, bool)
            or not isinstance(step, int)
            or not (REMOTE_VOLUME_STEP_MIN <= step <= REMOTE_VOLUME_STEP_MAX)
        ):
            raise ValueError(
                f"Remote volume step must be an integer between {REMOTE_VOLUME_STEP_MIN} "
                f"and {REMOTE_VOLUME_STEP_MAX}, got {step!r}"
            )
        response = await self._request(f"{API_ENDPOINT_REMOTE_VOLUME_STEP_SET}{step}")  # type: ignore[attr-defined]
        parsed = response.parsed
        if isinstance(parsed, dict) and str(parsed.get("status", "OK")).strip().upper() != "OK":
            raise WiiMError(f"Device rejected remote volume step {step}: {parsed.get('status')!r}")
        actual = await self.get_remote_volume_step()
        if actual is None:
            raise WiiMError(f"Remote volume step {step} was sent but could not be read back")
        if actual != step:
            raise WiiMError(f"Remote volume step set to {step} but the device reports {actual}")
        return actual
