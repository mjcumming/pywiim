# Quick Start Guide

Get started with `pywiim` in a few minutes. Use `Player` for state and controls. `WiiMClient` is the HTTP connection behind it.

## Installation

```bash
pip install pywiim
```

Python 3.11 or later is required.

## Your first script

Create `test_device.py`. Replace the address with the speaker's IP or hostname. Omit the port so the client can probe HTTPS first, then fall back.

```python
import asyncio

from pywiim import Player, WiiMClient


async def main():
    client = WiiMClient("192.168.1.100")
    player = Player(client)
    try:
        await player.refresh(full=True)
        print(f"Device: {player.name} ({player.model_name or player.model})")
        print(f"Firmware: {player.firmware}")
        print(f"State: {player.play_state}")
        print(f"Volume: {player.volume_level}")
        print(f"Source: {player.source}")

        await player.set_volume(0.5)
        await player.play()
    finally:
        await client.close()


if __name__ == "__main__":
    asyncio.run(main())
```

Run it:

```bash
python test_device.py
```

## Common tasks

These snippets assume `player` has already been refreshed, as in the script above.

### Volume and mute

```python
await player.set_volume(0.5)
await player.set_mute(True)
await player.set_mute(False)
```

### Playback

```python
await player.play()
await player.pause()
await player.stop()
await player.next_track()
await player.previous_track()
```

### Play a preset

```python
if player.client.capabilities.get("supports_presets"):
    await player.play_preset(1)
```

### Check capabilities

Optional features are gated on `player.client.capabilities`. A model name is not enough.

```python
caps = player.client.capabilities
if caps.get("supports_eq"):
    print(player.eq_preset)
if caps.get("supports_peq"):
    print(player.peq_enabled)
```

## Command-line tools

The same install provides four tools. Pass a host. Their `--port` option still defaults to 80: that port is tried first, and the client then continues through the HTTPS and HTTP probe list. Run `--help` on a tool for its current flags.

```bash
wiim-discover
wiim-diagnostics 192.168.1.100 --output report.json
wiim-monitor 192.168.1.100
wiim-verify 192.168.1.100
```

`wiim-monitor` prints live playback, volume, mute, the current input, and the speaker's group role. It applies UPnP events when the speaker sends them and uses HTTP polling otherwise. `--callback-host` overrides the address advertised for UPnP callbacks when auto-detection picks the wrong interface. `--upnp-verbose` prints the event payload. Press Ctrl+C to stop and print the poll and event counts.

`wiim-verify` changes playback, volume, and source, so it can interrupt listening. It attempts to restore volume, mute, and source. EQ checks are read-only. Multiroom checks read status and leave the group unchanged.

`wiim-discover` and `wiim-diagnostics` are documented in [DISCOVERY.md](DISCOVERY.md) and [DIAGNOSTICS.md](DIAGNOSTICS.md).

## Next steps

- [API reference](../integration/API_REFERENCE.md)
- [Examples](EXAMPLES.md)
- [Tested devices](TESTED_DEVICES.md)
- [Diagnostics](DIAGNOSTICS.md)
