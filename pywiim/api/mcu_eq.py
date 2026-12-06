"""MCU tone controls over the LinkPlay UART passthrough (TCP, usually port 8899).

Some speakers keep their tone settings on the speaker's own microcontroller (MCU)
rather than on the LinkPlay module, so the HTTP API has no command for them: on
an Audio Pro C20 (firmware ``audiopro_c20-user 1.56``) ``EQGetStat``,
``getEQ`` and similar all answer ``unknown command``. The vendor app reaches
these settings through the module's UART passthrough instead. ``getStatusEx``
reports the port as ``uart_pass_port``.

Wire format (one frame per message, in both directions)::

    18 96 18 20 | len (u32 LE) | checksum (u32 LE, sum of payload bytes) | 8 x 00 | payload

Payloads are ASCII. The registers are read with ``MCU+PAS+GET:EQ&``. The MCU
answers with one frame per register, ``MCU+PAS+<key><value>&``, where
``<value>`` is two characters (``00``..``09``, ``-1``..``-9``):

====  ==================  =====================================
Key   Setting             Notes
====  ==================  =====================================
B     Bass                -5..+5 in the vendor app
T     Treble              -5..+5 in the vendor app
S     Subwoofer level     -5..+5 in the vendor app
M     Night mode          ``00`` off, ``01`` on
V     Virtual surround    Read only here; the vendor app does not offer it
W     Unknown             Reported as-is in the raw dict
====  ==================  =====================================

A register is written with the same frame it is read back as, e.g.
``MCU+PAS+B-2&``. The MCU does not acknowledge writes and stores out-of-range
values without clamping, so setters validate the range and read the registers
back to confirm the change.

Protocol first documented by https://github.com/jonatanpolak/ha-audiopro
(MIT). Verified on an Audio Pro C20, firmware 1.56.634269, MCU 125.
"""

from __future__ import annotations

import asyncio
import logging
import struct
import time
from dataclasses import dataclass
from typing import Any

from ..exceptions import WiiMConnectionError, WiiMError, WiiMResponseError, WiiMTimeoutError
from .constants import MCU_EQ_LEVEL_MAX, MCU_EQ_LEVEL_MIN

_LOGGER = logging.getLogger(__name__)

MCU_FRAME_MAGIC = b"\x18\x96\x18\x20"
MCU_FRAME_HEADER_LENGTH = 20
MCU_FRAME_MAX_PAYLOAD = 4096
MCU_EQ_QUERY = "MCU+PAS+GET:EQ&"

# Registers the vendor app exposes; a reply without all of them is not an EQ status.
MCU_EQ_REQUIRED_KEYS = frozenset({"B", "T", "S", "M"})
MCU_EQ_KNOWN_KEYS = frozenset({"B", "T", "S", "M", "V", "W"})

# Delay between a write and the readback, so the MCU has applied the write.
_WRITE_SETTLE_SECONDS = 0.12
# How long to collect reply frames to a query before giving up on missing registers.
_QUERY_LISTEN_SECONDS = 1.5
# Once the required registers are in, how long to wait for the optional ones.
_QUERY_TRAILING_SECONDS = 0.15


def encode_mcu_frame(payload: str) -> bytes:
    """Wrap an ASCII payload in a passthrough frame."""
    data = payload.encode("ascii")
    header = MCU_FRAME_MAGIC + struct.pack("<II", len(data), sum(data) & 0xFFFFFFFF) + b"\x00" * 8
    return header + data


def decode_mcu_frames(data: bytes) -> list[str]:
    """Return the payloads of all checksum-valid frames in *data*, skipping noise."""
    frames: list[str] = []
    idx = 0
    while idx + MCU_FRAME_HEADER_LENGTH <= len(data):
        if data[idx : idx + 4] != MCU_FRAME_MAGIC:
            idx += 1
            continue
        length, checksum = struct.unpack_from("<II", data, idx + 4)
        start = idx + MCU_FRAME_HEADER_LENGTH
        end = start + length
        if length > MCU_FRAME_MAX_PAYLOAD or end > len(data):
            idx += 1
            continue
        payload = data[start:end]
        if sum(payload) & 0xFFFFFFFF != checksum:
            idx += 1
            continue
        frames.append(payload.decode("ascii", errors="replace"))
        idx = end
    return frames


def format_mcu_value(value: int) -> str:
    """Format -9..9 as the MCU's two-character value (``05``, ``-3``)."""
    if not -9 <= value <= 9:
        raise ValueError(f"MCU register value must be between -9 and 9, got {value}")
    return f"-{-value}" if value < 0 else f"0{value}"


def parse_mcu_value(raw: str) -> int | None:
    """Parse a two-character MCU value; None when it is not one."""
    if len(raw) != 2 or not raw[1].isdigit():
        return None
    if raw[0] == "-":
        return -int(raw[1])
    if raw[0] in "0+":
        return int(raw[1])
    return None


def parse_mcu_eq_frames(frames: list[str]) -> dict[str, int]:
    """Collect ``MCU+PAS+<key><value>&`` register frames into ``{key: value}``.

    Frames that are not single-letter registers are ignored. When a register
    appears more than once (the MCU sometimes repeats its state), the last wins.
    """
    registers: dict[str, int] = {}
    for frame in frames:
        text = frame.strip()
        if not (text.startswith("MCU+PAS+") and text.endswith("&")):
            continue
        inner = text[len("MCU+PAS+") : -1]
        if len(inner) != 3 or not inner[0].isalpha():
            continue
        value = parse_mcu_value(inner[1:])
        if value is not None:
            registers[inner[0]] = value
    return registers


def is_valid_mcu_eq_registers(registers: Any) -> bool:
    """True when *registers* holds every register the tone controls need."""
    return isinstance(registers, dict) and MCU_EQ_REQUIRED_KEYS <= registers.keys()


@dataclass
class McuEqStatus:
    """Tone settings read from the speaker MCU.

    Attributes:
        bass: Bass level (-5..+5).
        treble: Treble level (-5..+5).
        sub_level: Subwoofer output level (-5..+5).
        night_mode: Whether night mode (dynamic range compression) is on.
        virtual_surround: Virtual surround register, if reported (not settable here).
        raw: All registers as reported, keyed by their wire letter.
    """

    bass: int
    treble: int
    sub_level: int
    night_mode: bool
    virtual_surround: int | None
    raw: dict[str, int]

    @classmethod
    def from_registers(cls, registers: dict[str, int]) -> McuEqStatus:
        """Build from the ``{key: value}`` dict of :func:`parse_mcu_eq_frames`."""
        return cls(
            bass=registers["B"],
            treble=registers["T"],
            sub_level=registers["S"],
            night_mode=registers["M"] != 0,
            virtual_surround=registers.get("V"),
            raw=dict(registers),
        )


class McuEqAPI:
    """MCU tone controls (bass, treble, subwoofer level, night mode) over TCP passthrough.

    Available when ``capabilities["supports_mcu_eq"]`` is True. The port comes from
    ``capabilities["mcu_uart_port"]`` (``uart_pass_port`` in getStatusEx).

    It assumes the base client provides ``host``, ``timeout`` and ``_capabilities``.
    """

    _mcu_lock: asyncio.Lock | None = None

    def _mcu_port(self) -> int:
        # No default port: a device the capability probe never reached gets no passthrough traffic.
        port = self._capabilities.get("mcu_uart_port")  # type: ignore[attr-defined]
        if not port:
            raise WiiMError("MCU tone controls are not available: no passthrough port was detected")
        return int(port)

    def _get_mcu_lock(self) -> asyncio.Lock:
        # One exchange at a time: the MCU answers every open connection, so
        # overlapping queries would read each other's replies.
        if self._mcu_lock is None:
            self._mcu_lock = asyncio.Lock()
        return self._mcu_lock

    async def _mcu_open(self, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        host: str = self.host  # type: ignore[attr-defined]
        timeout: float = self.timeout  # type: ignore[attr-defined]
        try:
            return await asyncio.wait_for(asyncio.open_connection(host, port), timeout=timeout)
        except TimeoutError as err:
            raise WiiMTimeoutError(
                f"Timed out connecting to MCU passthrough {host}:{port}", endpoint=f"tcp:{port}", last_error=err
            ) from err
        except OSError as err:
            raise WiiMConnectionError(
                f"Cannot connect to MCU passthrough {host}:{port}: {err}", endpoint=f"tcp:{port}", last_error=err
            ) from err

    @staticmethod
    async def _mcu_close(writer: asyncio.StreamWriter) -> None:
        writer.close()
        try:
            await asyncio.wait_for(writer.wait_closed(), timeout=0.5)
        except (OSError, TimeoutError):
            pass

    async def _mcu_send(self, payload: str, port: int) -> None:
        """Send one frame on its own connection; writes get no reply."""
        _reader, writer = await self._mcu_open(port)
        try:
            writer.write(encode_mcu_frame(payload))
            await asyncio.wait_for(writer.drain(), timeout=self.timeout)  # type: ignore[attr-defined]
        except TimeoutError as err:
            raise WiiMTimeoutError(
                f"Timed out sending to MCU passthrough port {port}", endpoint=f"tcp:{port}", last_error=err
            ) from err
        except OSError as err:
            raise WiiMConnectionError(
                f"Failed to send to MCU passthrough port {port}: {err}", endpoint=f"tcp:{port}", last_error=err
            ) from err
        finally:
            await self._mcu_close(writer)

    async def _mcu_query_registers(self, port: int) -> dict[str, int]:
        """Send the EQ query and collect register frames until all are in or time runs out."""
        reader, writer = await self._mcu_open(port)
        buffer = bytearray()
        try:
            writer.write(encode_mcu_frame(MCU_EQ_QUERY))
            try:
                await asyncio.wait_for(writer.drain(), timeout=self.timeout)  # type: ignore[attr-defined]
            except TimeoutError as err:
                raise WiiMTimeoutError(
                    f"Timed out sending to MCU passthrough port {port}", endpoint=f"tcp:{port}", last_error=err
                ) from err
            deadline = time.monotonic() + _QUERY_LISTEN_SECONDS
            while (remaining := deadline - time.monotonic()) > 0:
                try:
                    chunk = await asyncio.wait_for(reader.read(4096), timeout=remaining)
                except TimeoutError:
                    break
                if not chunk:
                    break
                buffer.extend(chunk)
                registers = parse_mcu_eq_frames(decode_mcu_frames(bytes(buffer)))
                if MCU_EQ_KNOWN_KEYS <= registers.keys():
                    return registers
                if MCU_EQ_REQUIRED_KEYS <= registers.keys():
                    # A model without V or W would otherwise hold the lock for the whole window.
                    deadline = min(deadline, time.monotonic() + _QUERY_TRAILING_SECONDS)
        except OSError as err:
            raise WiiMConnectionError(
                f"MCU passthrough read failed on port {port}: {err}", endpoint=f"tcp:{port}", last_error=err
            ) from err
        finally:
            await self._mcu_close(writer)
        return parse_mcu_eq_frames(decode_mcu_frames(bytes(buffer)))

    async def query_mcu_eq_registers(self, port: int | None = None) -> dict[str, int]:
        """Read the MCU tone registers, raising on transport errors.

        Used by the capability probe, which needs to tell "refused" from "timed out".
        Most callers want :meth:`get_mcu_eq_status_raw`.

        Raises:
            WiiMConnectionError: The passthrough port refused or dropped the connection.
            WiiMTimeoutError: The connection timed out.
            WiiMError: No port given and none was detected.
        """
        async with self._get_mcu_lock():
            return await self._mcu_query_registers(port or self._mcu_port())

    async def get_mcu_eq_status_raw(self) -> dict[str, int] | None:
        """Read the MCU tone registers as ``{key: value}``, or None if unavailable."""
        try:
            registers = await self.query_mcu_eq_registers()
        except WiiMError as err:
            _LOGGER.debug("MCU EQ read failed for %s: %s", self.host, err)  # type: ignore[attr-defined]
            return None
        return registers if is_valid_mcu_eq_registers(registers) else None

    async def get_mcu_eq_status(self) -> McuEqStatus | None:
        """Read the MCU tone settings, or None if unavailable."""
        registers = await self.get_mcu_eq_status_raw()
        return McuEqStatus.from_registers(registers) if registers else None

    async def _set_mcu_register(self, key: str, value: int) -> dict[str, int]:
        """Write one register, read all back, and confirm the write took effect."""
        # The probe stores the port before it knows the outcome, so a rejected device still has one.
        # Only False blocks: None (inconclusive) and an unprobed client may still try.
        if self._capabilities.get("supports_mcu_eq") is False:  # type: ignore[attr-defined]
            raise WiiMError("MCU tone controls are not supported on this device (supports_mcu_eq=False)")
        payload = f"MCU+PAS+{key}{format_mcu_value(value)}&"
        port = self._mcu_port()
        async with self._get_mcu_lock():
            await self._mcu_send(payload, port)
            await asyncio.sleep(_WRITE_SETTLE_SECONDS)
            registers = await self._mcu_query_registers(port)
        if registers.get(key) != value:
            raise WiiMResponseError(
                f"Speaker did not confirm {payload}: register {key} reads {registers.get(key)!r}",
                endpoint=f"tcp:{port}",
            )
        return registers

    @staticmethod
    def _check_level(name: str, level: int) -> int:
        # Whole steps only: 2.7 must not be sent as 2 and reported as applied.
        if isinstance(level, bool) or not isinstance(level, (int, float)) or int(level) != level:
            raise ValueError(f"{name} must be a whole number, got {level!r}")
        if not MCU_EQ_LEVEL_MIN <= level <= MCU_EQ_LEVEL_MAX:
            raise ValueError(f"{name} must be between {MCU_EQ_LEVEL_MIN} and {MCU_EQ_LEVEL_MAX}, got {level}")
        return int(level)

    async def set_mcu_bass(self, level: int) -> dict[str, int]:
        """Set bass (-5..+5). Returns the registers read back after the write.

        Raises:
            ValueError: Level out of range.
            WiiMError: The write failed or the speaker did not confirm it.
        """
        return await self._set_mcu_register("B", self._check_level("Bass", level))

    async def set_mcu_treble(self, level: int) -> dict[str, int]:
        """Set treble (-5..+5). Returns the registers read back after the write."""
        return await self._set_mcu_register("T", self._check_level("Treble", level))

    async def set_mcu_sub_level(self, level: int) -> dict[str, int]:
        """Set subwoofer output level (-5..+5). Returns the registers read back after the write."""
        return await self._set_mcu_register("S", self._check_level("Subwoofer level", level))

    async def set_night_mode(self, enabled: bool) -> dict[str, int]:
        """Turn night mode on or off. Returns the registers read back after the write."""
        return await self._set_mcu_register("M", 1 if enabled else 0)
