# ADR 027: MCU Tone Controls over the UART Passthrough

## Status
Accepted - 2026-12-06

## Context

Some Audio Pro speakers have night mode and bass/treble/subwoofer controls in the vendor app that the LinkPlay HTTP API cannot reach. On an Audio Pro C20 (firmware `audiopro_c20-user 1.56.634269`, MCU `125`, HTTPS with the client certificate on port 4443), `EQGetStat`, `EQGetList`, `getEQ`, `getEqualizer` and similar all answer `unknown command`. The settings live on the speaker's own microcontroller (MCU). The app reaches them through the LinkPlay module's UART passthrough: a plain TCP port, reported by `getStatusEx` as `uart_pass_port` (`"8899"`), that forwards framed ASCII messages to and from the MCU.

What the device does (C20 only; other models are not tested):

- **Framing.** `18 96 18 20`, payload length (u32 LE), payload byte sum (u32 LE), 8 zero bytes, payload. The same framing as the Arylic TCP API.
- **Read.** `MCU+PAS+GET:EQ&` makes the MCU reply with one frame per register: `MCU+PAS+B00&`, `T00`, `V00`, `M00`, `S00`, `W02`. Values are two characters, `00`..`09` or `-1`..`-9`.
- **Write.** A register is written with the frame it is read back as (`MCU+PAS+M01&`, `MCU+PAS+T-2&`). There is no reply. A read straight afterwards shows the new value.
- **No clamping on read.** The MCU stores out-of-range values (`B06` and `B09` read back unchanged). A readback proves the value was stored, not that it is in range. By ear, bass `09` sounds the same as `05`, so the speaker limits what it applies to the app's range.
- **Meaning.** B bass, T treble, S subwoofer level, M night mode. The vendor app shows -5..+5 for B, T and S. V (virtual surround) is stored and read back, but the app does not offer it, and by ear values 1, 2, 3 and 5 sound no different from 0. W is unknown.
- **Unsolicited frames.** After some writes the MCU repeated its state on the open connection without being asked.

The protocol was first documented by [jonatanpolak/ha-audiopro](https://github.com/jonatanpolak/ha-audiopro) (MIT), for other Audio Pro models.

## Decision

1. **A new transport, kept to one mixin.** `McuEqAPI` (`pywiim/api/mcu_eq.py`) is the only code that opens the passthrough port. It uses `asyncio.open_connection` to `client.host` and the port from `capabilities["mcu_uart_port"]`, with one connection per message, as the vendor app does. A per-client lock serializes exchanges, because the MCU answers every open connection and overlapping queries would read each other's replies.

2. **Capability `supports_mcu_eq`, Audio Pro only.** The probe runs only when `vendor == "audio_pro"` and `uart_pass_port` parses as a port. The passthrough hands bytes to whatever MCU the speaker has, and other vendors' MCUs use other command sets (Arylic: `MCU+PAS+RAKOIT:`), so the query is not sent to them. This vendor gate is the same kind as the subwoofer probe's WiiM-only gate ([ADR 006](006-subwoofer-control-and-caching.md)). The probe is one read (`GET:EQ`), following [ADR 016](016-connect-time-read-only-capability-probes.md):
   - **`True`**: the reply has the B, T, S and M registers.
   - **`False`**: the vendor or port gate fails, the connection is refused, or the reply lacks those registers.
   - **`None`**: the connection timed out, or the probe failed in an unexpected way. A probe error never breaks the rest of capability detection. A later configuration-tier read that succeeds sets it to `True`; three failed reads in a row set it to `False`, so a port a firewall silently drops does not cost a connect timeout on every refresh for good.

   A device that was never probed does not see passthrough traffic. A missing `supports_mcu_eq` key (capabilities cached by an older pywiim) counts as `False`. The client has no default port: without `mcu_uart_port` from the probe it refuses to connect. The probe stores the port before it knows the outcome, so the client's own setters also refuse to write while `supports_mcu_eq` is `False`. The `Player` setters require `supports_mcu_eq` to be `True`, and `Player.get_mcu_eq_status()` reads nothing while it is `False`.

3. **Setters read back, unlike [ADR 002](002-trust-api-after-success.md).** ADR 002 trusts a successful HTTP reply. A passthrough write has no reply to trust, so each setter writes, waits 120 ms, reads all registers, and raises `WiiMResponseError` if the written register does not hold the new value. The player cache takes every register from that readback, so a change made in the vendor app at the same time is picked up as well. When a setter fails, the write may still have landed (e.g. the readback connection was reset), so the player schedules a fresh read on the next refresh instead of keeping a cache it cannot trust. Setters accept only whole numbers in -5..+5 and check before sending, because the MCU does not.

4. **Cadence.** The player reads the registers on a full refresh and on the configuration tier (~60 s), like the subwoofer status. The unsolicited frames are not used yet; listening for them would need a long-lived connection and is left for later.

5. **Scope ([ADR 023](023-daily-use-surface.md)).** Night mode is a daily control (late-evening listening) and a natural automation target. Bass and treble are the tone controls on a speaker whose only EQ is these. The S register is read and can be set, and it does not say whether a subwoofer is connected. V and W are left out of the API because the vendor app does not offer them. A speaker without the capability pays nothing: no probe unless it is Audio Pro with `uart_pass_port`, and no polling unless the probe succeeded.

## Consequences

- Integrations gate night mode and bass/treble on `player.supports_mcu_eq` ([ADR 018](018-capabilities-dict-source-of-truth.md)).
- Other Audio Pro models that report `uart_pass_port` are probed and get the controls if their MCU answers the same way. Ranges and register meaning are verified only on the C20.
- `mcu_sub_level` is the S register. The MCU does not say whether a subwoofer is connected, so an integration must not create a subwoofer level control from `supports_mcu_eq` alone. Night mode, bass and treble do not depend on a subwoofer.
- A firewall that allows HTTPS to the speaker but not the passthrough port shows up as `supports_mcu_eq` `False` (refused) or `None` (dropped).
