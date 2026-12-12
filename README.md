# pywiim

pywiim is the Python implementation for WiiM, LinkPlay, and related devices. It has the broadest coverage of those speakers: playback, groups, sources, EQ, outputs, and the differences between models. The [WiiM Home Assistant integration](https://github.com/mjcumming/wiim) and the [Music Assistant](https://www.music-assistant.io/) add-on both run on it. A script of your own calls the same library.

Group two rooms, switch the input, set the EQ, and read back what the speaker is actually doing.

If you use the integration, please [star this repository](https://github.com/mjcumming/pywiim).

[![CI](https://github.com/mjcumming/pywiim/actions/workflows/ci.yml/badge.svg)](https://github.com/mjcumming/pywiim/actions/workflows/ci.yml) [![Security](https://github.com/mjcumming/pywiim/actions/workflows/security.yml/badge.svg)](https://github.com/mjcumming/pywiim/actions/workflows/security.yml) [![codecov](https://codecov.io/gh/mjcumming/pywiim/branch/main/graph/badge.svg)](https://codecov.io/gh/mjcumming/pywiim) [![PyPI version](https://img.shields.io/pypi/v/pywiim)](https://pypi.org/project/pywiim/) [![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/) [![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

[![Code style: black](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black) [![Type checking: mypy](https://img.shields.io/badge/type%20checking-mypy-blue.svg)](https://mypy.readthedocs.io/) [![Linting: ruff](https://img.shields.io/badge/linting-ruff-yellow.svg)](https://github.com/astral-sh/ruff)

## Overview

Give it an address. pywiim finds the speaker, asks what that model can do, and hands you a `Player`. Playback, volume, sources, groups, and EQ go through the player, which keeps the last state it heard. UPnP can drive that player too: a stream with its metadata, the next item, and the queue. Events from the speaker update the track and the volume on their own.

`WiiMClient` is the connection underneath, there when you need the HTTP calls themselves. A Mini, an Ultra, and an Audio Pro each report their own features, so check `client.capabilities` before you call something optional.

## Devices

WiiM, Audio Pro, Arylic, and other LinkPlay speakers differ by model and firmware. A feature below is available only when that speaker's capabilities say so.

[Tested devices](docs/user/TESTED_DEVICES.md) records hardware this library and the Home Assistant integration have been run against, including the model string and firmware from that record. The same page lists models the code recognizes with no test record yet, including WiiM Mini, Amp, Amp Pro, and Amp Ultra. [Device profiles](docs/design/DEVICE_PROFILES.md) describe how WiiM, Arylic, and the Audio Pro generations differ.

## Features

Each line links to the [API reference](docs/integration/API_REFERENCE.md). Gate the call on the matching `supports_*` capability.

- **Playback and queues** — Play, pause, seek, volume, mute, URL playback, and supported queues, including UPnP `set_av_transport_uri`. [Player](docs/integration/API_REFERENCE.md#player)
- **Sources** — Model-specific inputs. `player.source` is the stable id; `player.source_catalog` is the structured list. [Available sources](docs/integration/API_REFERENCE.md#available-sources)
- **Audio outputs** — Hardware modes, paired Bluetooth sinks, and DLNA Out while the speaker is casting. [Output selection](docs/integration/API_REFERENCE.md#output-selection-hardware--bluetooth)
- **Multiroom** — Create, join, and leave groups. Role comes from the device. [Group role](docs/integration/API_REFERENCE.md#multiroom--group-role) and [Group](docs/integration/API_REFERENCE.md#group-object)
- **Graphic EQ** — Per-input preset, an unsaved `Custom` curve, `Off`, or unknown. Supported band and preset changes are read back from the device. [EQ presets](docs/integration/API_REFERENCE.md#eq-presets)
- **Parametric EQ** — Profiles and per-band edits on compatible WiiM speakers. [PEQ](docs/integration/API_REFERENCE.md#parametric-eq-peq--wiim-only)
- **RoomFit** — Load a saved profile or turn RoomFit off on WiiM speakers that support PEQ. [RoomFit](docs/integration/API_REFERENCE.md#roomfit--wiim-only)
- **DLNA Out** — List renderers and turn casting to one renderer on or off. [DLNA Out](docs/integration/API_REFERENCE.md#dlna-out-cast-to-dlna-renderers)
- **Voice remote** — Paired-remote state, battery, charging, and the remote volume step. [Voice remote](docs/integration/API_REFERENCE.md#wiim-voice-remote)
- **Subwoofer** — Crossover, phase, level, and delay on WiiM speakers that report a subwoofer. [Subwoofer](docs/integration/API_REFERENCE.md#subwoofer-control-wiim-devices)
- **Display, standby, filter, and channel** — Display power and brightness, standby timeout, DAC filter, and stereo, left, right, or solo mono. [Device capabilities](docs/integration/API_REFERENCE.md#device-capabilities)
- **Audio Pro tone** — Night mode, bass, treble, and MCU sub level over the speaker's UART passthrough. [MCU tone controls](docs/integration/API_REFERENCE.md#mcu-tone-controls-audio-pro)
- **Notifications** — Source-aware prompt playback, with an interrupt fallback when the prompt path is unreliable. [Notifications](docs/integration/API_REFERENCE.md#notification-playback)
- **Discovery and diagnostics** — Find speakers and inspect them with the command-line tools below.

## Installation

Python 3.11 or later.

```bash
pip install pywiim
```

That install provides `wiim-discover`, `wiim-diagnostics`, `wiim-monitor`, and `wiim-verify`. Confirm with `wiim-discover --help`. On Windows, the Python Scripts directory must be on `PATH`.

## Quick start

Create a client for the device, then use `Player` for cached state and controls. Replace the address with the speaker's IP or hostname, and leave the port unset.

```python
import asyncio

from pywiim import Player, WiiMClient


async def main():
    client = WiiMClient("192.168.1.100")
    player = Player(client)
    try:
        await player.refresh(full=True)
        print(f"Device: {player.name} ({player.model_name or player.model})")
        print(f"Playing: {player.play_state}; volume: {player.volume_level}")
        print(f"Input: {player.source}; graphic EQ: {player.eq_preset}")
    finally:
        await client.close()


asyncio.run(main())
```

`player.eq_preset` can be a device-reported preset, `Custom` for an unsaved graphic curve, `Off`, or `None` when unknown. `player.peq_enabled` is the separate parametric EQ state when the speaker supports it. More examples are in the [quick start](docs/user/QUICK_START.md) and the [API reference](docs/integration/API_REFERENCE.md).

## How it works

The player takes commands over HTTP and over UPnP. Play, pause, volume, source, and EQ use HTTP. `set_av_transport_uri` sends UPnP `SetAVTransportURI` and then `Play`. The next item and the queue use UPnP actions as well, including the WiiM PlayQueue service where that is what the speaker implements. UPnP events report track and volume changes.

Pass a host and leave the port unset. The client tries HTTPS on 443, then 4443 and 8443, then HTTP. A WiiM answers on HTTPS. An Audio Pro MkII answers on HTTPS port 4443 and expects a client certificate. The device profile chooses that path.

`client.capabilities` is the gate for optional features. Read that dict before you trust a model name.

Device profiles choose vendor behavior: which of HTTP or UPnP is authoritative for play state, the loop-mode scheme, and connection requirements such as Audio Pro MkII mutual TLS. [Device profiles](docs/design/DEVICE_PROFILES.md).

`play_notification()` tries the firmware prompt (`playPromptUrl`) on sources the library treats as native, such as wifi, TuneIn, and USB. When that path is unreliable it uses `play_url`, which interrupts the current session so the notification is heard. `force_interrupt=True` always uses `play_url`. The result reports `method_used`, `source_before`, `likely_interrupted`, and `reason`. Duck-and-resume depends on the firmware and the source.

`player.media_position` and `player.media_duration` are the last values reported by the device. The library does not estimate position between readings.

Read next: [Architecture](docs/design/ARCHITECTURE.md), [LinkPlay control](docs/design/LINKPLAY_ARCHITECTURE.md), and [protocol detection](docs/design/PROTOCOL_DETECTION.md).

## Command-line tools

Pass a host. In Python, omit `port`. The tools' `--port` option still defaults to 80: that port is tried first, and the client then continues through the HTTPS and HTTP probe list. Use each tool's `--help` for the current flags.

- `wiim-discover` finds speakers with SSDP/UPnP or a network scan. [Discovery guide](docs/user/DISCOVERY.md)
- `wiim-diagnostics HOST` reads one speaker and lists what it can do. [See what your speaker can do](#see-what-your-speaker-can-do).
- `wiim-monitor HOST` prints live playback, volume, input, and group role. It uses UPnP events when they arrive and HTTP polling otherwise. [Monitor notes](docs/user/QUICK_START.md#command-line-tools)
- `wiim-verify HOST` exercises playback, volume, and sources, so it can interrupt listening. EQ checks are read-only. Multiroom checks read status and leave group membership unchanged.

`wiim-group-test` and `wiim-join-test` are maintainer tools. See the [group test CLI](docs/testing/GROUP_TEST_CLI.md) and [group routing tests](docs/testing/GROUP_ROUTING_TESTS.md).

## See what your speaker can do

`wiim-diagnostics` is the command. It reads the speaker and prints the model string, the firmware, and the features this library detected. Playback stays where it was.

```bash
wiim-diagnostics 192.168.1.100
```

Look for the supported-features line. That is the answer for this player. Save the report when you want to keep it, or when you want a model added to the [tested devices](docs/user/TESTED_DEVICES.md) list:

```bash
wiim-diagnostics 192.168.1.100 --output report.json
```

Open an [issue](https://github.com/mjcumming/pywiim/issues) or a pull request with the model string, the firmware, and what you tried. A pull request adds one row to that table. The same report is how a speaker that fails gets recorded, once the problem is fixed.

The JSON file includes the speaker name, MAC addresses, UUID, and the address you passed in. Take those out before you post the file in public. The model string and the firmware are the two values the table needs. In Home Assistant, the device diagnostics download is the same kind of record.

`wiim-verify` is a different tool. It changes playback, volume, and source, so it is the wrong command for a capability list. Details of the report are in the [diagnostics guide](docs/user/DIAGNOSTICS.md).

## Documentation

- [Quick start](docs/user/QUICK_START.md) and [examples](docs/user/EXAMPLES.md)
- [API reference](docs/integration/API_REFERENCE.md)
- [Home Assistant integration](docs/integration/HA_INTEGRATION.md) and [capability map](docs/integration/HA_CAPABILITIES.md)
- [Tested devices](docs/user/TESTED_DEVICES.md) and [device profiles](docs/design/DEVICE_PROFILES.md)
- [Architecture](docs/design/ARCHITECTURE.md), [data flow](docs/design/ARCHITECTURE_DATA_FLOW.md), and [group state](docs/design/STATE_MANAGEMENT.md)
- [Documentation index](docs/README.md)

## Optional MCP server (`wiim-mcp`)

The optional [Model Context Protocol](https://modelcontextprotocol.io) server exposes device controls to compatible MCP hosts.

```bash
pip install 'pywiim[mcp]'
wiim-mcp
```

For Cursor or Claude Desktop, add the server to the host's MCP configuration:

```json
{
  "mcpServers": {
    "wiim": {
      "command": "wiim-mcp",
      "args": []
    }
  }
}
```

The server reads `~/.config/wiim/config.json` by default; `WIIM_CONFIG_FILE` changes the path. Start with the [example configuration](pywiim/mcp/config.example.json) and add your device addresses. The file supports `default_device`, `named_devices`, `discovery_disabled`, `timeout`, and `discovery_timeout`. Environment variables `WIIM_DEFAULT_DEVICE`, `WIIM_NAMED_DEVICES` (JSON), `WIIM_DISCOVERY_DISABLED`, `WIIM_TIMEOUT`, and `WIIM_DISCOVERY_TIMEOUT` override the file. If discovery is unavailable, such as in some WSL setups, configure named devices and set `discovery_disabled` to `true`.

Available tools cover discovery, status, playback, volume, mute, source selection, URL playback, and group join/leave.

## Development setup

See [DEVELOPMENT.md](docs/development/DEVELOPMENT.md) and [CONTRIBUTING.md](CONTRIBUTING.md).

```bash
python3 -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest tests/unit/ -v
```

## Acknowledgments

This library was made possible by the work of many developers who have reverse-engineered and documented the WiiM/LinkPlay API. We would like to acknowledge the following projects and resources that provided valuable API information and implementation insights:

### Libraries and Implementations
- **[python-linkplay](https://pypi.org/project/python-linkplay/)** - Python library for LinkPlay devices that provided insights into state detection and API patterns (enhanced state detection logic from v0.2.9)
- **[linkplay-cli](https://github.com/ramikg/linkplay-cli)** - Command-line tool for LinkPlay devices (provided SSL certificate reference for Audio Pro devices)
- **[WiiM HTTP API OpenAPI Specification](https://github.com/cvdlinden/wiim-httpapi)** - Comprehensive OpenAPI 3.0 specification for WiiM HTTP API endpoints
- **[Home Assistant WiiM Integration](https://github.com/mjcumming/wiim)** - Production-tested implementation that informed many design decisions, polling strategies, and state management patterns
- **[WiiM Play](https://github.com/shumatech/wiimplay)** - UPnP-based implementation that provided UPnP integration insights
- **[Velleman python-linkplay](https://github.com/Velleman/python-linkplay)** - Provided valuable API information and patterns for LinkPlay device communication
- **[Home Assistant LinkPlay Custom Component](https://github.com/nagyrobi/home-assistant-custom-components-linkplay)** - Custom Home Assistant integration for LinkPlay devices
- **[LinkPlay A31 Alternative Firmware](https://github.com/hn/linkplay-a31)** - Alternative firmware project that provided insights into LinkPlay hardware capabilities

### Official Documentation
- [Arylic LinkPlay API Documentation](https://developer.arylic.com/httpapi/) - Official LinkPlay protocol documentation
- [WiiM HTTP API PDF](https://www.wiimhome.com/pdf/HTTP%20API%20for%20WiiM%20Products.pdf) - Official WiiM API documentation

### Contributors and Notable Contributions
- **[jeromeof](https://github.com/jeromeof)** – Full Parametric EQ (PEQ) API ([PR #12](https://github.com/mjcumming/pywiim/pull/12)): WiiM LV2 PEQ support (10-band per-source, stereo/L-R channel modes, preset save/load/delete/rename). Implemented with capability probing (`supports_peq`) and integration tests against real devices.

### Additional Resources
- Various GitHub repositories and community contributions that helped document the LinkPlay protocol and WiiM-specific enhancements
- The LinkPlay and WiiM developer communities for sharing API discoveries and reverse-engineering efforts

If you know of other libraries or resources that should be acknowledged, please [open an issue](https://github.com/mjcumming/pywiim/issues) or submit a pull request.

## License

MIT License
