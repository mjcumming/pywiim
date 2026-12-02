# ADR 026: DLNA Out — Toggle, Capability, Renderer List, Enable/Disable, Cadence, and Identity

## Status
Accepted - 2026-11-30. Section 7 (the output list) added 2026-12-02.

## Context

A WiiM speaker can cast its audio to DLNA renderers (receivers, TVs, PCs). The WiiM Home app calls this *DLNA Out*. Home Assistant users want one switch per renderer ([mjcumming/wiim#333](https://github.com/mjcumming/wiim/issues/333); #225 before it). The agreed shape: pywiim provides the renderer list plus enable and disable, and the integration builds a switch per renderer (on = enable, off = disable, state = `selected`).

What the device does (WiiM Pro Plus, firmware `Linkplay.4.8.833841`; other models and firmware are not tested):

- **The app toggle.** The app has an "Enable DLNA Out" toggle. It is `SetStreamServicesCapability:Active:AudioCast` / `…:Deactive:AudioCast` (both answer `OK`), and its state is the `active` flag of the `AudioCast` entry in `streamServicesCapability`: `{"streamServices":[…,{"id":"AudioCast","version":"1.0","configurable":true,"active":true},…]}`. The entry is present whether the toggle is on or off. This is what issue #225 called "present but inactive". `getStatusEx` has no field for it (`audiocast` and `cast_enable` read the same either way). The flag is readable without the app open: with the app closed and the toggle left off it still read `active:false`, while `get_speaker_list` kept answering `Failed` for 2 minutes.
- **Toggle off.** `audio_cast:get_speaker_list`, `speaker_enable` and the scan command all answer the plain text `Failed`.
- **Toggle just turned on** (measured with the app closed, no scan sent): `Failed` at +0.1 s, a real empty list `{"outputs": []}` at +2.1 s, the renderer listed at +4.3 s. The list therefore fills by itself. The roughly 30 s seen in an app capture came from the app: it calls the scan command every 5 s while its DLNA Out screen is open.
- Every command needs the `audio_cast:` prefix. `get_speaker_list` without it is `unknown command`.
- `audio_cast:get_speaker_list` returns `{"outputs": [{"id", "name", "type", "selected", "volume", ...}]}`. Several renderers can be `selected` at once; enabling one does not disable another. A TV is listed only while it is on; a receiver is listed in standby. With the WiiM Home app fully closed (2026-12-02, seen through Home Assistant): after the TV was switched off, its renderer stayed listed for a while before it dropped out of the list; after the TV was switched on, it was listed again by itself, with no scan sent by the app or by pywiim. Neither was timed; the drop after switching off took noticeably longer than the return after switching on. The `volume` value varies (0, 30, 32, 100) and is not kept.
- `audio_cast:speaker_enable:<id>` and `audio_cast:speaker_disable:<id>` answer `{"code":0}`. An unknown id answers `{"code":-1}`. Repeating the same command answers `{"code":0}` again. The list and `audiocast` in `getNewAudioOutputHardwareMode` changed in the same second as the command. The app reads the list back right after each of them.
- Selecting a hardware output while casting ends casting: `selected` goes to false and `audiocast` to 0 at once.
- **The output list in the WiiM Home app** (app captures, 2026-12-02). The list is Optical / Line Out / COAX / Bluetooth Out / DLNA Out, and the app treats the entries as exclusive. The app shows "DLNA Out" as the active output from `"audioCast":"1"` in `getActiveSoundCardOutputMode`, the way it shows "Bluetooth Out" from `btSource`. The speaker itself still reports its hardware output there, and `getSoundCardModeSupportList` has no DLNA mode. Picking Line Out sends only the hardware mode command. Tapping the DLNA Out row sends no enable: the app reads, scans and opens the renderer list.
- **Bluetooth output and DLNA Out exclude each other on the speaker** (2026-12-02, driven from Home Assistant). While casting to one renderer, a paired Bluetooth speaker was selected: `{"hardware":"2","source":"1","audiocast":"0"}` and the renderer `selected: false`, so the speaker ended casting by itself (done twice). While on Bluetooth output, the renderer was enabled: `{"hardware":"2","source":"0","audiocast":"1"}`, the Bluetooth speaker `"ct": 0` in `getbthistory`, and sound on the receiver only, so the speaker dropped Bluetooth by itself. `source` 1 and `audiocast` 1 together were never seen.
- A plain-text reply (`unknown command`, `Failed`) arrives as `ApiResponse(parsed=None, raw=...)`; `_request` does not raise ([wiim#332](https://github.com/mjcumming/wiim/issues/332) was the same trap).

## Decision

### 1. Surface
- `DlnaRenderer(id, name, type, selected)`, `Player.dlna_renderers` (`tuple | None`), `Player.dlna_out_enabled` (`bool | None`), `Player.supports_dlna_out`, `Player.enable_dlna_renderer(id)`, `Player.disable_dlna_renderer(id)`, `Player.get_dlna_renderers()`. The client has the reads and writes, a tri-state `read_dlna_renderers()` (`ok` / `failed` / `unreadable`) and `get_dlna_out_active()`.
- **Not modelled, documented only:** the app toggle command (a set-and-forget setting, [ADR 023](023-daily-use-surface.md); `dlna_out_enabled` is read-only), the speaker scan, the transcode settings (`speaker_get/set_transcode_profile`, `speaker_get/set_transcode_buffer_time`: playback latency Low/Medium/High and the codec), the renderer volume (stays in the app, and it varies), and the `has_password` / `requires_auth` / `needs_auth_key` flags (always false so far, meaning unknown). `Player.is_audio_cast_active` stays the separate "casting is on" flag ([wiim#331](https://github.com/mjcumming/wiim/issues/331)). A unit test fails if the toggle command, the scan command or the transcode setters appear under `pywiim/`.
- **No scan.** The app scans every 5 s while its screen is open, but the list fills on its own within about 4 s after a toggle-on, so v1 does not scan. A renderer that appears later is listed without a scan as well: a TV switched on while the toggle was already on came back into the list by itself, with the app closed (see Context).

### 2. Capability: `supports_dlna_out` (read-only probe), gated by device class
- Detected in `WiiMCapabilities.detect_capabilities()` ([ADR 016](016-connect-time-read-only-capability-probes.md), [ADR 018](018-capabilities-dict-source-of-truth.md)): for devices with `is_wiim_device`, one read of `streamServicesCapability`. An `AudioCast` entry, with the toggle on or off, is `True`. A valid reply without the entry, `unknown command` or an unexpected body is `False`. A transient error is `None` (inconclusive); the first good list read sets `True`. Other devices are `False` and receive no request.
- **ADR 003 trade-off.** [ADR 003](003-capability-probing-before-endpoints.md) rule 4 prefers a probed key over a device class. `streamServicesCapability` is a probed key, but the command is **not confirmed on non-WiiM LinkPlay devices** (every capture is from a WiiM Pro Plus), and we do not send it blind to every device. So we gate on `is_wiim_device`, as the subwoofer probe does ([ADR 006](006-subwoofer-control-and-caching.md)); the probe result still decides support. If the command is shown to exist on other devices, widen the gate; do not add a model list.

### 3. State, cadence and cost
- `dlna_out_enabled` is the `AudioCast` `active` flag, learned without an extra request in steady state: a good list read means on; a `Failed` list read is checked once against the flag (see below). `None` until the first read, and when unsupported. `getStatusEx` is not used ([ADR 024](024-getstatusex-off-regular-poll.md)).
- **Toggle on (or not known yet):** `audio_cast:get_speaker_list` about every 60 seconds (`CONFIGURATION_INTERVAL`), and on a full refresh. There is no slower tier: a TV is listed only while it is on, so a longer interval would be too slow for daily use ([ADR 023](023-daily-use-surface.md)).
- **Toggle off:** only `streamServicesCapability` is read, every 5 minutes (`DLNA_OUT_DISABLED_INTERVAL`), to pick up a toggle turned on in the app. The reply is larger than the list and its size is unmeasured, so it is read rarely; the toggle is set-and-forget. When it is on, the list is read in the same call.
- **A `Failed` list read is ambiguous** (off, or on for less than about 2 s), so it triggers one `streamServicesCapability` read: `active:false` sets `dlna_out_enabled` to `False` and `dlna_renderers` to `()`; `active:true` keeps the previous list and the next cycle retries; an unreadable flag keeps everything.
- **Cost:** one small request per minute on a WiiM-class speaker whose toggle is on, whether or not it casts; one per 5 minutes while the toggle is off. Speakers that answer `unknown command` are `False` and cost nothing after connect.
- An early read happens (no extra request, the state just becomes due) when `audiocast` changes between two output-status reads, after an accepted enable/disable, and after any rejected write.
- A failed or unreadable read keeps the previous list. A valid reply replaces the list wholesale, an empty one included. A renderer that is not listed is absent from `dlna_renderers`; the integration decides what an absent id means (an unavailable switch, not a removed one).
- A read that was in flight while enable/disable ran is dropped, so it cannot undo the write.
- `set_audio_output_mode` needs no extra hook: it already runs `refresh(full=True)`, which reads the DLNA Out state.

### 4. Writes
- Success is only a parsed `{"code":0}`. Plain text (`unknown command`, a bare `OK`), an empty body, a missing `code` or a non-zero `code` raises `WiiMRequestError`. The plain text `Failed` raises `WiiMRequestError("DLNA Out is turned off in the WiiM Home app …")`. Messages carry the code or the first 80 characters of the reply, never the id.
- **Any rejected write** (toggle off, `{"code":-1}` for an id the speaker no longer knows, anything else) leaves the cached state unchanged and makes the DLNA Out state due for the next regular refresh. It sends no extra request.
- The id is pasted into the command, so it must match `^[A-Za-z0-9_-]{1,64}$`; anything else is a `ValueError` and nothing is sent.
- **ADR 002 applies.** After `{"code":0}` the player sets `selected` for that renderer from the known outcome, sets `dlna_out_enabled` to `True` (an accepted write means the toggle is on), calls back, and marks the list and the output status due. It does not read back to confirm. Retried requests are harmless because a repeated enable or disable answers `{"code":0}` again.

### 5. Identity: `id` is the key for now, and no field is permanent
- `id` identifies a renderer in the current list. The speaker can assign a new id: on a Pro Plus a renderer had id `900000001` on 2026-11-28 and `900000004` on 2026-11-30 (fake values for the real ones), and the old id then answered `{"code":-1}`. The id stayed the same through a later rename back, and through a toggle off and on.
- `name` is the display label. The user can change it on the renderer and the list follows at once. It is not a key either.
- So callers must use the id from the latest list for every write, must not persist ids, and cannot rely on any list field being permanent. pywiim does not remember renderers that left the list, and does not match renderers by name.
- **Open question:** why the id changed once between 2026-11-28 and 2026-11-30 (the first rename, a speaker or receiver restart, or rediscovery) is untested.

### 6. Privacy
- Renderer ids are masked in `diagnostics_dict()`, the player diagnostics and `wiim-diagnostics` (`XXXXXXXXX`, length only), and in the CLI's error text. Names are kept (they say "TV or receiver" in a bug report, and a PC hostname can appear; mask it before sharing if that matters). The raw `get_speaker_list` body is never stored or logged, and the volume is not in the model.

### 7. The output list
- While `audiocast` is 1, `Player.audio_output_mode` returns `"DLNA Out"` and `Player.available_outputs` ends with `"DLNA Out"`. This sits next to the existing Bluetooth override (`source` 1 gives `"Bluetooth Out"`), and it uses the output status that is already read, so it adds no request.
- `"DLNA Out"` is listed **only while casting**. The current output is then always in the list, and the list never offers an entry that cannot be selected. Casting starts from a renderer (`enable_dlna_renderer`), as in the app, where the DLNA Out row only opens the renderer list.
- `select_output("DLNA Out")` sends nothing while casting and raises `ValueError` otherwise. Selecting a hardware output is unchanged: the speaker ends casting by itself.
- **Bluetooth is checked first, as a safeguard.** On the tested speaker the two flags are never set together (see Context), so the order decides nothing there. Should another model or firmware report `source` 1 and `audiocast` 1 at once, the result is `"Bluetooth Out"`, which is what pywiim returned before this change.
- Selecting a `BT: …` output while casting, and enabling a renderer while on Bluetooth output, need no extra command from pywiim: the speaker ends the other one itself.
- `audio_output_mode_int` keeps the hardware mode number; DLNA Out has none. `available_output_modes` (hardware modes only) is unchanged.
- Timing: after `enable_dlna_renderer` / `disable_dlna_renderer` the output status is due on the next refresh, so `audio_output_mode` follows one refresh after the renderer state. Casting started or stopped in the app shows within about 60 seconds.
- Checked through pywiim on the WiiM Pro Plus (2026-12-02, refresh every 5 s, a TV and a receiver listed): after an enable, `"DLNA Out"` was current and last in the list on the next refresh; with a second renderer turned on and off again it stayed current; after the last disable the hardware output was back on the next refresh and `"DLNA Out"` had left the list; `select_output("Line Out")` while casting gave `"Line Out"` and every renderer off right after the call.
- Rejected: listing `"DLNA Out"` always (an entry that fails unless the speaker already casts), and one entry per renderer as with `BT: …` (several renderers can be on at once, and the list has one current value).

## Consequences
- Integrations gate switches on `player.supports_dlna_out`, build one per id in `player.dlna_renderers`, treat a missing id as unavailable, and can show `dlna_out_enabled is False` as "DLNA Out is off in the WiiM Home app".
- Cost, stated: one request a minute on supporting WiiM-class speakers whose toggle is on, one per 5 minutes while it is off; none on other devices after connect.
- The gate is a device class, an accepted deviation from ADR 003 rule 4, documented here.
- An integration whose output select passes `available_outputs` through and matches `audio_output_mode` against it shows "DLNA Out" while casting with no code of its own.
- Bluetooth output against DLNA Out is tested on one model and firmware (WiiM Pro Plus, `Linkplay.4.8.833841`): the speaker never reported both.
- **Not tested:** other models and firmware, the command on non-WiiM devices, non-numeric ids, a selected renderer that powers off, the size of the `streamServicesCapability` reply, and the cause of the id change.
