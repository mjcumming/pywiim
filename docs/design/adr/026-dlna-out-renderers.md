# ADR 026: DLNA Out — Capability, Renderer List, Enable/Disable, Cadence, and Identity

## Status
Accepted - 2026-11-30

## Context

A WiiM speaker can cast its audio to DLNA renderers (receivers, TVs, PCs). The WiiM Home app calls this *DLNA Out*. Home Assistant users want one switch per renderer ([mjcumming/wiim#333](https://github.com/mjcumming/wiim/issues/333); #225 before it). The agreed shape: pywiim provides the renderer list plus enable and disable, and the integration builds a switch per renderer (on = enable, off = disable, state = `selected`).

What the device does (WiiM Pro Plus, firmware `Linkplay.4.8.833841`; other models and firmware are not tested):

- Every command needs the `audio_cast:` prefix. `get_speaker_list` without it is `unknown command`.
- `audio_cast:get_speaker_list` returns `{"outputs": [{"id", "name", "type", "selected", "volume", ...}]}`. Several renderers can be `selected` at once; enabling one does not disable another. A renderer can be listed only while it is on (a TV), or while in standby (a receiver).
- `audio_cast:speaker_enable:<id>` and `audio_cast:speaker_disable:<id>` answer `{"code":0}`. An unknown id answers `{"code":-1}`. Repeating the same command answers `{"code":0}` again. The list and `audiocast` in `getNewAudioOutputHardwareMode` changed in the same second as the command.
- Selecting a hardware output while casting ends casting: `selected` goes to false and `audiocast` to 0 at once.
- A plain-text reply (`unknown command`, `Failed`) arrives as `ApiResponse(parsed=None, raw=...)`; `_request` does not raise ([wiim#332](https://github.com/mjcumming/wiim/issues/332) was the same trap).

## Decision

### 1. Surface
- `DlnaRenderer(id, name, type, selected)`, `Player.dlna_renderers` (`tuple | None`), `Player.supports_dlna_out`, `Player.enable_dlna_renderer(id)`, `Player.disable_dlna_renderer(id)`, `Player.get_dlna_renderers()`. The client has the same reads and writes.
- Not modelled: the speaker-scan command (Michael on #333: the list the speaker already has is enough), the renderer volume (stays in the app), and the `has_password` / `requires_auth` / `needs_auth_key` flags (always false so far, meaning unknown). `Player.is_audio_cast_active` stays the separate "casting is on" flag ([wiim#331](https://github.com/mjcumming/wiim/issues/331)). A unit test fails if the scan command name appears under `pywiim/`.

### 2. Capability: `supports_dlna_out` (read-only probe), gated by device class
- Detected in `WiiMCapabilities.detect_capabilities()` ([ADR 016](016-connect-time-read-only-capability-probes.md), [ADR 018](018-capabilities-dict-source-of-truth.md)): for devices with `is_wiim_device`, one read of `audio_cast:get_speaker_list`. A valid list (an empty one counts) is `True`. `unknown command` or an unexpected body is `False`. A transient error is `None` (inconclusive); the first good read sets `True`. Other devices are `False` and receive no request.
- **ADR 003 trade-off.** [ADR 003](003-capability-probing-before-endpoints.md) rule 4 prefers a probed key over a device class. `getStatusEx` has no flag for DLNA Out (the Voice Remote probe in [ADR 025](025-wiim-voice-remote-state-and-volume-step.md) gates on `BleRemoteControl`; nothing like it exists here), so there is nothing to gate on short of sending `audio_cast:get_speaker_list` to every LinkPlay device and collecting an `unknown command` from each. The commands are confirmed only on WiiM-class hardware (a Pro Plus, and an Ultra reported on #225). We gate on `is_wiim_device`, as the subwoofer probe does ([ADR 006](006-subwoofer-control-and-caching.md)). The probe result still decides support, so a WiiM-class model without DLNA Out ends up `False`. If a non-WiiM device is shown to support these commands, widen the gate; do not add a model list.

### 3. State, cadence and cost
- The list is read about every 60 seconds (`CONFIGURATION_INTERVAL`) whenever `supports_dlna_out` is not `False`, and on a full refresh. There is no slower idle tier: a TV is listed only while it is on, so a 5-minute interval would be too slow for daily use ([ADR 023](023-daily-use-surface.md)).
- **Cost:** one small request per minute on a WiiM-class speaker that supports DLNA Out, whether or not it ever casts. Speakers that answer `unknown command` are `False` and cost nothing after connect. `getStatusEx` is not used ([ADR 024](024-getstatusex-off-regular-poll.md)).
- An early read happens (no extra request, the list just becomes due) when `audiocast` changes between two output-status reads, and after an enable/disable.
- A failed or unreadable read keeps the previous list. A valid reply replaces the list wholesale, an empty one included. A renderer that is not listed is absent from `dlna_renderers`; the integration decides what an absent id means (an unavailable switch, not a removed one).
- A list read that was in flight while enable/disable ran is dropped, so it cannot undo the write.

### 4. Writes
- Success is only a parsed `{"code":0}`. Plain text (`unknown command`, `Failed`, a bare `OK`), an empty body, a missing `code` or a non-zero `code` raises `WiiMRequestError`. The message carries the code or the first 80 characters of the reply, never the id.
- The id is pasted into the command, so it must match `^[A-Za-z0-9_-]{1,64}$`; anything else is a `ValueError` and nothing is sent.
- **ADR 002 applies.** After `{"code":0}` the player sets `selected` for that renderer from the known outcome, calls back, and marks the list and the output status due for the next regular refresh. It does not read back to confirm. Retried requests are harmless because a repeated enable or disable answers `{"code":0}` again.

### 5. Identity: `id` is the key for now, and no field is permanent
- `id` identifies a renderer in the current list. The speaker can assign a new id: on a Pro Plus a renderer had id `900000001` on 2026-11-28 and `900000004` on 2026-11-30, and the old id then answered `{"code":-1}`. It kept the second id across a later rename back.
- `name` is the display label. The user can change it on the renderer and the list follows at once. It is not a key either.
- So callers must use the id from the latest list for every write, must not persist ids, and cannot rely on any list field being permanent. pywiim does not remember renderers that left the list, and does not match renderers by name.
- **Open question:** why the id changed once between 2026-11-28 and 2026-11-30 (the first rename, a speaker or receiver restart, or rediscovery) is untested.

### 6. Privacy
- Renderer ids are masked in `diagnostics_dict()`, the player diagnostics and `wiim-diagnostics` (`XXXXXXXXX`, length only), and in the CLI's error text. Names are kept (they say "TV or receiver" in a bug report, and a PC hostname can appear; mask it before sharing if that matters). The raw `get_speaker_list` body is never stored or logged, and the volume is not in the model.

## Consequences
- Integrations gate switches on `player.supports_dlna_out`, build one per id in `player.dlna_renderers`, and treat a missing id as unavailable.
- Cost, stated: one request a minute on supporting WiiM-class speakers; none on others after connect.
- The gate is a device class, an accepted deviation from ADR 003 rule 4, documented here.
- **Not tested:** other models and firmware, a real `{"outputs": []}` reply, ids that are not numeric, a selected renderer that powers off, and the cause of the id change.
