"""Unit tests for the MCU tone controls over the UART passthrough (McuEqAPI).

Wire data mirrors what an Audio Pro C20 (firmware 1.56.634269, MCU 125) sends.
The client tests talk to a fake MCU on a local TCP socket.
"""

from __future__ import annotations

import asyncio
import socket

import pytest

from pywiim.api.base import BaseWiiMClient
from pywiim.api.mcu_eq import (
    MCU_EQ_QUERY,
    McuEqStatus,
    decode_mcu_frames,
    encode_mcu_frame,
    format_mcu_value,
    is_valid_mcu_eq_registers,
    parse_mcu_eq_frames,
    parse_mcu_value,
)
from pywiim.client import WiiMClient
from pywiim.exceptions import WiiMConnectionError, WiiMError, WiiMResponseError, WiiMTimeoutError

C20_REPLY = ["MCU+PAS+B00&", "MCU+PAS+T-2&", "MCU+PAS+V00&", "MCU+PAS+M01&", "MCU+PAS+S03&", "MCU+PAS+W02&"]


class TestFraming:
    def test_encode_matches_wire_format(self):
        frame = encode_mcu_frame("MCU+PAS+GET:EQ&")
        payload = b"MCU+PAS+GET:EQ&"
        assert frame[:4] == b"\x18\x96\x18\x20"
        assert int.from_bytes(frame[4:8], "little") == len(payload)
        assert int.from_bytes(frame[8:12], "little") == sum(payload)
        assert frame[12:20] == b"\x00" * 8
        assert frame[20:] == payload

    def test_decode_round_trip_of_several_frames(self):
        data = b"".join(encode_mcu_frame(p) for p in C20_REPLY)
        assert decode_mcu_frames(data) == C20_REPLY

    def test_decode_skips_noise_and_bad_checksum(self):
        bad = bytearray(encode_mcu_frame("MCU+PAS+B05&"))
        bad[8] ^= 0xFF  # corrupt the checksum
        data = b"junk" + bytes(bad) + encode_mcu_frame("MCU+PAS+T01&")
        assert decode_mcu_frames(data) == ["MCU+PAS+T01&"]

    def test_decode_ignores_truncated_frame(self):
        assert decode_mcu_frames(encode_mcu_frame("MCU+PAS+B05&")[:-3]) == []


class TestValues:
    @pytest.mark.parametrize(("value", "wire"), [(0, "00"), (5, "05"), (-2, "-2"), (-5, "-5")])
    def test_format(self, value, wire):
        assert format_mcu_value(value) == wire

    def test_format_rejects_two_digits(self):
        with pytest.raises(ValueError):
            format_mcu_value(10)

    @pytest.mark.parametrize(
        ("wire", "value"), [("00", 0), ("05", 5), ("+3", 3), ("-4", -4), ("x1", None), ("5", None)]
    )
    def test_parse(self, wire, value):
        assert parse_mcu_value(wire) == value


class TestParseRegisters:
    def test_c20_reply(self):
        assert parse_mcu_eq_frames(C20_REPLY) == {"B": 0, "T": -2, "V": 0, "M": 1, "S": 3, "W": 2}

    def test_last_repeat_wins_and_other_frames_are_ignored(self):
        frames = ["MCU+PAS+V01&", "AXX+PLY+001", "MCU+PAS+RAKOIT:LED:1&", "MCU+PAS+V02&"]
        assert parse_mcu_eq_frames(frames) == {"V": 2}

    def test_validity_needs_tone_registers(self):
        assert is_valid_mcu_eq_registers({"B": 0, "T": 0, "S": 0, "M": 0})
        assert not is_valid_mcu_eq_registers({"B": 0, "T": 0, "M": 0})
        assert not is_valid_mcu_eq_registers(None)

    def test_status_from_registers(self):
        status = McuEqStatus.from_registers(parse_mcu_eq_frames(C20_REPLY))
        assert (status.bass, status.treble, status.sub_level, status.night_mode) == (0, -2, 3, True)
        assert status.virtual_surround == 0
        assert status.raw["W"] == 2


class FakeMcu:
    """Answers GET:EQ with its registers and applies register writes, like the C20."""

    def __init__(self, *, apply_writes: bool = True, reply_keys: str = "BTVMSW") -> None:
        self.registers = {"B": 0, "T": 0, "V": 0, "M": 0, "S": 0, "W": 2}
        self.apply_writes = apply_writes
        self.reply_keys = reply_keys
        self.received: list[str] = []
        self.keep_open = False
        self.server: asyncio.base_events.Server | None = None

    async def start(self) -> int:
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        return self.server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        assert self.server is not None
        self.server.close()
        await self.server.wait_closed()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            data = await reader.read(4096)
            for payload in decode_mcu_frames(data):
                self.received.append(payload)
                if payload == MCU_EQ_QUERY:
                    for key in self.reply_keys:
                        writer.write(encode_mcu_frame(f"MCU+PAS+{key}{format_mcu_value(self.registers[key])}&"))
                    try:
                        await writer.drain()
                    except TimeoutError:  # a test that stalls the client's drain also patches this one
                        pass
                    if self.keep_open:
                        await asyncio.sleep(2)
                elif self.apply_writes:
                    parsed = parse_mcu_eq_frames([payload])
                    self.registers.update(parsed)
        finally:
            # Close while this test's loop is still open. On Windows, a writer left for
            # garbage collection raises "Event loop is closed" from StreamWriter.__del__.
            writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), timeout=0.5)
            except (OSError, TimeoutError, ConnectionError):
                pass


@pytest.fixture(autouse=True)
def _real_host_property(monkeypatch):
    # tests/unit/api/test_group.py assigns WiiMClient.host on the class and never restores it.
    monkeypatch.setattr(WiiMClient, "host", BaseWiiMClient.host)


@pytest.fixture
async def fake_mcu():
    mcu = FakeMcu()
    port = await mcu.start()
    client = WiiMClient("127.0.0.1", capabilities={"mcu_uart_port": port})
    yield mcu, client
    await client.close()
    await mcu.stop()


def _closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class TestMcuEqClient:
    @pytest.mark.asyncio
    async def test_reads_status(self, fake_mcu):
        mcu, client = fake_mcu
        mcu.registers.update({"B": 2, "M": 1})
        status = await client.get_mcu_eq_status()
        assert status is not None
        assert status.bass == 2
        assert status.night_mode is True
        assert mcu.received == [MCU_EQ_QUERY]

    @pytest.mark.asyncio
    async def test_set_night_mode_writes_and_reads_back(self, fake_mcu):
        mcu, client = fake_mcu
        registers = await client.set_night_mode(True)
        assert mcu.received == ["MCU+PAS+M01&", MCU_EQ_QUERY]
        assert registers["M"] == 1

    @pytest.mark.asyncio
    async def test_set_negative_levels(self, fake_mcu):
        mcu, client = fake_mcu
        await client.set_mcu_bass(-5)
        await client.set_mcu_treble(4)
        await client.set_mcu_sub_level(-1)
        assert [p for p in mcu.received if p != MCU_EQ_QUERY] == ["MCU+PAS+B-5&", "MCU+PAS+T04&", "MCU+PAS+S-1&"]
        assert (mcu.registers["B"], mcu.registers["T"], mcu.registers["S"]) == (-5, 4, -1)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("level", [-6, 6])
    async def test_out_of_range_is_rejected_before_sending(self, fake_mcu, level):
        mcu, client = fake_mcu
        with pytest.raises(ValueError):
            await client.set_mcu_bass(level)
        assert mcu.received == []

    @pytest.mark.asyncio
    async def test_unconfirmed_write_raises(self, fake_mcu):
        mcu, client = fake_mcu
        mcu.apply_writes = False
        with pytest.raises(WiiMResponseError):
            await client.set_mcu_treble(3)

    @pytest.mark.asyncio
    async def test_incomplete_reply_is_not_a_status(self, fake_mcu):
        mcu, client = fake_mcu
        mcu.reply_keys = "BT"
        assert await client.get_mcu_eq_status_raw() is None

    @pytest.mark.asyncio
    async def test_refused_port(self):
        client = WiiMClient("127.0.0.1", capabilities={"mcu_uart_port": _closed_port()})
        try:
            assert await client.get_mcu_eq_status_raw() is None
            with pytest.raises(WiiMConnectionError):
                await client.query_mcu_eq_registers()
            with pytest.raises(WiiMConnectionError):
                await client.set_night_mode(False)
        finally:
            await client.close()


class TestMcuEqReviewFixes:
    @pytest.mark.asyncio
    async def test_no_detected_port_sends_nothing(self):
        client = WiiMClient("127.0.0.1", capabilities={})
        try:
            assert await client.get_mcu_eq_status_raw() is None
            with pytest.raises(WiiMError):
                await client.set_night_mode(True)
        finally:
            await client.close()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("level", [2.7, -0.5, True, "3"])
    async def test_non_integer_level_is_rejected_before_sending(self, fake_mcu, level):
        mcu, client = fake_mcu
        with pytest.raises(ValueError):
            await client.set_mcu_bass(level)
        assert mcu.received == []

    @pytest.mark.asyncio
    async def test_integral_float_is_accepted(self, fake_mcu):
        mcu, client = fake_mcu
        await client.set_mcu_bass(2.0)
        assert mcu.received[0] == "MCU+PAS+B02&"

    @pytest.mark.asyncio
    async def test_reply_without_optional_registers_returns_quickly(self, fake_mcu):
        mcu, client = fake_mcu
        mcu.reply_keys = "BTSM"
        mcu.keep_open = True
        start = asyncio.get_running_loop().time()
        assert await client.get_mcu_eq_status_raw() == {"B": 0, "T": 0, "S": 0, "M": 0}
        assert asyncio.get_running_loop().time() - start < 1.0

    @pytest.mark.asyncio
    async def test_send_timeout_is_a_wiim_timeout(self, fake_mcu, monkeypatch):
        _mcu, client = fake_mcu

        async def stalled_drain(self):
            raise TimeoutError

        monkeypatch.setattr(asyncio.StreamWriter, "drain", stalled_drain)
        with pytest.raises(WiiMTimeoutError):
            await client.query_mcu_eq_registers()

    @pytest.mark.asyncio
    async def test_write_timeout_is_a_wiim_timeout(self, fake_mcu, monkeypatch):
        _mcu, client = fake_mcu

        async def stalled_drain(self):
            raise TimeoutError

        monkeypatch.setattr(asyncio.StreamWriter, "drain", stalled_drain)
        with pytest.raises(WiiMTimeoutError):
            await client.set_night_mode(True)

    @pytest.mark.asyncio
    async def test_rejected_probe_blocks_writes(self, fake_mcu):
        mcu, client = fake_mcu
        client._capabilities["supports_mcu_eq"] = False
        for setter, value in [
            (client.set_night_mode, True),
            (client.set_mcu_bass, 1),
            (client.set_mcu_treble, 1),
            (client.set_mcu_sub_level, 1),
        ]:
            with pytest.raises(WiiMError):
                await setter(value)
        assert mcu.received == []

    @pytest.mark.asyncio
    async def test_inconclusive_probe_still_writes(self, fake_mcu):
        mcu, client = fake_mcu
        client._capabilities["supports_mcu_eq"] = None
        await client.set_night_mode(True)
        assert mcu.received[0] == "MCU+PAS+M01&"
