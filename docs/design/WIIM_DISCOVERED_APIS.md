# WiiM Discovered Read-Only APIs

This note records WiiM HTTP APIs discovered from app traffic and reported in
[pywiim issue #20](https://github.com/mjcumming/pywiim/issues/20). Treat these
as WiiM-specific until real-device testing proves broader LinkPlay/OEM support.

pywiim exposes these endpoints as read-only helpers first. The three input
endpoints below are now consumed as a WiiM-only overlay on source enumeration
(verified on a real WiiM device); the others remain diagnostics-only until their
payloads are tested across more devices and firmware versions.

## Endpoint Summary

| Command | pywiim helper | Model | Current use |
| --- | --- | --- | --- |
| `getAudioInputEnable` | `client.get_audio_input_enable()` | `AudioInputEnable` | Enable-filter overlay: hides user-disabled inputs from `available_sources` |
| `getAudioInputCapbility` | `client.get_audio_input_capability()` | `AudioInputCapability` | Authoritative input list: gap-fills enumeration missed by `plm_support`/`InputList` |
| `getModeRename` | `client.get_mode_rename()` | `dict[str, str]` | Custom label overlay on `source_catalog` names (stable ids preserved) |
| `GetAcousticCapability` | `client.get_acoustic_capability()` | `AcousticCapability` | Read-only acoustic capability blocks |
| `getAllRoutines` | `client.get_all_routines()` | `RoutineList` | Read-only routine list |
| `getSoundCardModeSupportList` | `client.get_sound_card_mode_support_list()` | `list[SoundCardModeSupport]` | Read-only output hardware metadata |
| `multiroom:getSlaveList` | `client.get_slave_list()` | raw dict | Existing slave list; now also the source of `group_type`, `surround`, and `group_channel` |
| `multiroom:getnamegrouplist` | `client.get_saved_groups()` | `SavedGroupList` | Read-only saved multiroom profiles |

Unsupported endpoints, plain `Failed`, `unknown command`, non-JSON bodies, and
transport errors should not make discovery fail. Helpers return `None` or an
empty list, depending on the natural shape of the API.

The WiiM Voice Remote endpoints are listed in [their own section](#wiim-voice-remote).

## `getAudioInputEnable`

Example shape:

```json
{
  "ver": "1.0",
  "audioInput": [
    {"mode": "wifi", "enable": 1},
    {"mode": "bluetooth", "enable": 1},
    {"mode": "line-in", "enable": 1},
    {"mode": "optical", "enable": 1},
    {"mode": "HDMI", "enable": 1},
    {"mode": "phono", "enable": 1}
  ]
}
```

Implemented: overlaid on stable source ids at connect (`wiim_input_enable` in
`capabilities`). `available_sources` drops inputs with `enable=0`, except the
currently active source, which stays visible for correct state display.

## `getAudioInputCapbility`

The firmware command is misspelled as `Capbility`. It returns available input
modes without the enable/disable state from `getAudioInputEnable`.

Example shape:

```json
{
  "ver": "1.0",
  "audioInput": [
    {"mode": "wifi"},
    {"mode": "line-in"},
    {"mode": "bluetooth"},
    {"mode": "optical"}
  ]
}
```

Implemented: gap-fills `available_sources` with authoritative physical inputs
that `plm_support`/`InputList` enumeration missed (`wiim_input_capability` in
`capabilities`). Modes are normalized through `canonical_source_key()` and deduped
by canonical id before use.

## `getModeRename`

Example shape:

```json
{
  "phono": "unused phono",
  "SPDIF-In": "Phono",
  "optical": "Phono"
}
```

Firmware may return plain `Failed` when no input has been renamed.

Implemented: overlaid as the display `name` on `source_catalog` entries and in
`available_sources` (`source_rename` in `capabilities`). Stable ids are never
changed — if the user names Optical "Phono", the id stays `optical`. `set_source()`
resolves the custom label back to the canonical id. When firmware points several
mode keys at one label (e.g. `optical` and `SPDIF-In` → "Optical Mike"), the
canonical hardware id wins (`source_rename_reverse()`).

## `GetAcousticCapability`

Example shape:

```json
{
  "Version": "1.0",
  "GEQ": {"Version": "1.0"},
  "PEQ": {"Version": "1.0", "Filters": ["OFF", "LS", "PK", "HS", "LP", "HP"]},
  "RC": {"Version": "1.0"},
  "HeadphoneEQ": {"Version": "1.0"},
  "SubLPF": {"Version": "1.0"},
  "Evaluation": {"Version": "1.1"},
  "EQBlock": {"Version": "1.0", "Blocks": [{"id": 1, "type": "EQ"}]},
  "OutputDelay": {
    "Version": "1.0",
    "PerOutputDelay": false,
    "EnableMicroDelay": true,
    "MinDelayUs": -1000000,
    "MaxDelayUs": 1000000,
    "StepDelayUs": 100
  }
}
```

Current model keeps capability blocks as dictionaries. This avoids committing
too early to HA controls or high-level pywiim feature flags for GEQ, PEQ, room
correction, headphone EQ, output delay, or evaluation APIs.

## `getAllRoutines`

Example shape:

```json
{
  "routines": [
    {
      "id": "0000000067570795",
      "name": "PC",
      "index": 3,
      "createDate": "2026-06-23T06:08:26Z",
      "updateDate": "2026-06-23T06:08:56Z",
      "steps": [
        {"type": "audioInput", "payload": {"input": "optical"}},
        {"type": "audioOutput", "payload": {"output": ""}},
        {"type": "loopMode", "payload": {"mode": 4}},
        {"type": "subwoofer", "payload": {"subOutput": 1}}
      ]
    }
  ]
}
```

Routines are not playback presets. They are device-side action sequences.
pywiim exposes read-only routine metadata only; execution and mutation endpoints
are not known yet.

## `getSoundCardModeSupportList`

Example shape:

```json
[
  {
    "index": 5,
    "mode": "AUDIO_OUTPUT_UAC_CARD_MODE",
    "soundCard": {
      "cardName": "SABRE-D70 Pro SABRE",
      "devName": "Topping D70 Pro SABRE at usb-xhci-hcd.0.auto-1.2, high speed",
      "cardId": "hw:1,0",
      "channelMax": 2,
      "bitDepthMax": 32,
      "sampleRateMax": 192000,
      "sampleRateSupportList": [44100, 48000, 88200, 96000, 176400, 192000],
      "HiFiSRCVersion": "1.1"
    }
  }
]
```

Field note: `index` does not appear to match the older output mode integer used
for reads or writes. Treat `mode` as identity and `index` as display/debug
metadata only.

A non-empty list is `Player.available_output_modes` ([ADR 014](adr/014-audio-output-hardware-probe-strategy.md)).
pywiim reads it at connect and again on the configuration tier (~60 s). Known
`mode` strings map to the set integer. Unknown strings are omitted.
`devName` is the option label when it is a known name (`"Speaker Out"`,
`"COAX Out"`). A USB DAC product string stays USB Out.

The list does **not** include Bluetooth Out or DLNA Out and does **not** change
when the app is on Bluetooth Out. Current output still comes from
`getNewAudioOutputHardwareMode` (`hardware`, `source`, `audiocast`).

Captured bodies:

| Device | Firmware | Rows |
| --- | --- | --- |
| WiiM Pro (`WiiM_Pro_with_gc4a`) | `Linkplay.4.8.833748` | SPDIF Optical, AUX Line, COAX. An older `Linkplay.4.8.814756` returned `[]` while the jacks existed, so an empty list falls through to the model catalog. |
| WiiM Ultra | (ozbenh, pywiim #20) | AUX Line, SPDIF Optical, COAX, PHONE_JACK Headphone, UAC (Topping D70). `index` 1 is AUX while hardware mode 2 is Line; `index` 5 is UAC while hardware mode 8 is USB. |
| WiiM Amp (`WiiM_AMP`) | `Linkplay.5.0.814734` | One `AUDIO_OUTPUT_AUX_MODE` row, `devName` `"Speaker Out"`. Hardware mode is 2. Selecting Speaker Out sends 2. |
| WiiM Amp Ultra (`WiiM_Amp_Ultra`) | `Linkplay.5.2.820839` | One `AUDIO_OUTPUT_SPEAKER_MODE` row, `devName` `"Speaker Out"`. Hardware mode is 7. No line, USB, or HDMI row in that capture. |
| WiiM Sound Lite, WiiM Amp (`WiiM_Amp_4layer`), Audio Pro A10 MkII W | `Linkplay.5.2.x` (wiim #270) | One `AUDIO_OUTPUT_SPEAKER_MODE` row, `devName` `"Speaker Out"`. Hardware mode is 7. |
| Arylic H50, UP2STREAM Amp V4 | `Linkplay.4.6.529755`, `4.6.415145` | `unknown command`. |

`getAudioOutputModeSupportList` returns the same `index` and `mode` rows without
`soundCard`. It is documented on the community HTTP API and is not called at
runtime. `setSoundCardOutputMode` is not used; selecting an output still sends
`setAudioOutputHardwareMode`.

## Related daily-use APIs

The same app-string sweep exposed a few endpoints that are closer to daily
listening than one-time setup:

| Command | pywiim helper | Model | Current use |
| --- | --- | --- | --- |
| `EQGetLV2Band:http://moddevices.com/plugins/caps/Eq10HP` | `client.get_graphic_eq_bands()` | `GraphicEQSettings` | Read-only graphic EQ state |
| `EQGetLV2SourceBandEx:{...Eq10HP...}` | `client.get_graphic_eq_bands(source_name=...)` | `GraphicEQSettings` | Read-only per-source graphic EQ state |
| `EQv2GetList:http://moddevices.com/plugins/caps/Eq10HP` | `client.get_graphic_eq_preset_list()` | `dict[str, list[str]]` | Read-only graphic EQ preset names |
| `EQGetLV2SourceBandEx` at EQLevel 2 | `client.get_room_correction()` | `RoomCorrectionSettings` | RoomFit on/off and active profile |
| `EQv2GetNewList` at EQLevel 2 | `client.get_room_correction_profiles()` | `list[str]` | Saved RoomFit profile names |
| `EQv2SourceLoad` / `EQSourceOff` at EQLevel 2 | `client.set_room_correction(name)` | none | Load a RoomFit profile, or turn it off |

Write commands for graphic EQ are intentionally not exposed yet. Use the WiiM
app for graphic EQ setup until write behavior is validated across more models
and firmware versions. RoomFit profile create and edit stay in the WiiM app.

## DLNA Out (audio cast)

Verified on a WiiM Pro Plus (firmware `Linkplay.4.8.833841`); other models and firmware are not
tested. Design: [ADR 026](adr/026-dlna-out-renderers.md). Every `audio_cast:` command needs the
prefix; `get_speaker_list` without it is `unknown command`. The commands below were checked with the
app (traffic capture) and by hand.

| Command | pywiim helper | Model | Current use |
| --- | --- | --- | --- |
| `streamServicesCapability` | `client.get_dlna_out_active()` | `bool` | `AudioCast` entry = capability probe (WiiM-class devices); its `active` flag = the app toggle (`Player.dlna_out_enabled`) |
| `audio_cast:get_speaker_list` | `client.read_dlna_renderers()` / `get_dlna_renderers()` | `DlnaRenderer` list | Renderer list. Plain `Failed` while the toggle is off |
| `audio_cast:speaker_enable:<id>` | `client.enable_dlna_renderer(id)` | none | Turn one renderer on. Reply `{"code":0}` |
| `audio_cast:speaker_disable:<id>` | `client.disable_dlna_renderer(id)` | none | Turn one renderer off. Reply `{"code":0}` |
| `SetStreamServicesCapability:Active:AudioCast` / `…:Deactive:AudioCast` | `client.set_dlna_out_active(bool)` / `Player.set_dlna_out_enabled(bool)` | none | The app's "Enable DLNA Out" toggle. Reply plain `OK`. Off ends casting; on resumes a renderer that was selected before |
| `audio_cast:scan_speaker` | not modelled | none | The app calls it every 5 s while its DLNA Out screen is open. Not sent by pywiim |
| `audio_cast:speaker_get_transcode_profile` / `speaker_set_transcode_profile:{…}` | not modelled | none | Codec for the cast: `{"bit_rate":…,"sample_format":0\|1,"sample_rate":48000,"transcode_profile":"mp3"\|"flac"}` |
| `audio_cast:speaker_get_transcode_buffer_time` / `speaker_set_transcode_buffer_time:{…}` | not modelled | none | "Playback Latency" Low / Medium / High: `{"cache_max_time":0\|1000\|3000}` |

`streamServicesCapability` (other services trimmed; `active` is the app toggle):

```text
{"version":"1.6","encrypt":"1.0","streamServices":[…,{"id":"AudioCast","version":"1.0","configurable":true,"active":true},…]}
```

`active` is `false` while the toggle is off (the entry stays: #225's "present but inactive"). It is readable
without the app: with the app closed and the toggle left off it still read `false`. `getStatusEx` has no
field for the toggle (`audiocast` and `cast_enable` read the same either way).

`get_speaker_list` (fake ids; the volume and auth flags are not kept by pywiim):

```text
{"outputs":[{"id":"900000001","name":"Living Room","type":"Upnp","group_id":"","device":"Default",
             "selected":true,"has_password":false,"requires_auth":false,"needs_auth_key":false,"volume":30}]}
```

Observed on the Pro Plus:

- Toggle off: `get_speaker_list`, `speaker_enable` and the scan command all answer the plain text `Failed`.
- Toggle turned on (app closed, no scan sent): `Failed` at +0.1 s, `{"outputs": []}` at +2.1 s, the renderer
  listed at +4.3 s. The list fills by itself; the roughly 30 s seen in an app capture came from the app,
  which scans every 5 s meanwhile.
- Several renderers can be `selected` at once; enabling one does not disable another.
- A TV is listed only while it is on; a receiver is listed in standby, and enabling it switches it on.
- Enable and disable answer `{"code":0}`, also when repeated. An unknown id answers `{"code":-1}`, and the
  list gains no entry. The list and `audiocast` in `getNewAudioOutputHardwareMode` changed within the same
  second as the command; the app reads the list back right after each.
- Selecting a hardware output while casting ends casting: `selected` goes false and `audiocast` goes to `0`.
- `volume` in the list varies (0, 30, 32, 100); pywiim does not keep it.
- `name` follows a rename on the renderer at once. The `id` is not derived from the name, but it can
  change: one renderer had id `900000001` on 2026-11-28 and `900000004` on 2026-11-30 (old id then
  `{"code":-1}`), and kept the second id across a rename back and across the toggle off and on. Cause
  untested (first rename, a restart, or rediscovery). Do not persist ids.
- Not tested: non-numeric ids, a selected renderer powering off, a TV switched on while the toggle is on,
  the size of the `streamServicesCapability` reply, other models.

## WiiM Voice Remote

Verified on a WiiM Pro Plus (firmware `Linkplay.4.8.833841`, pywiim 3.0.3 had none of
this). Other models and firmware are not tested. Design: [ADR 025](adr/025-wiim-voice-remote-state-and-volume-step.md).

| Command | pywiim helper | Model | Current use |
| --- | --- | --- | --- |
| `getStatusEx` `BleRemoteControl` | capability probe | bool | Already read at connect. `"1"` means the speaker can have a remote. Not polled again |
| `getblehidstatus` | `client.get_ble_remote_identity()` | `BleRemoteState` | Connected, battery, RSSI, name, MAC, firmware, charging (`powerstatus`); also the capability probe |
| `get_remote_volume_step` | `client.get_remote_volume_step()` | `int` (1-5) | Read the remote's volume step |
| `set_remote_volume_step:N` | `client.set_remote_volume_step(N)` | none | Write the volume step (N = 1-5), verified by read-back |

`getStatusEx` while the remote is connected:

```text
"BleRemoteControl":"1","BleRemoteConnected":"1","BleRemoteException":"0","BleRemoteVersion":"0054",
"BleRemoteBatterylevel":"100","BleRemoteRSSI":"-61","BleRemote_dev_state":"normal",
"BleRemote_power_status":"0","BleRemote_has_new":"0","BleRemoteNewVersion":"",
"BleRemote_update_checked_counter":"11"
```

While not connected only `BleRemoteControl` `"1"` and `BleRemoteConnected` `"0"` are present; the
other keys are missing. `BleRemoteControl` is `"1"` in every state, so it means "the speaker
supports a remote", not "a remote is paired".

`getblehidstatus` (note the space before `doubleclickdisable` in the real response):

```text
connected:   {"status":"connected","error":0,"name":"WiiM Voice Remote","mac":"<BLE MAC>","battery":100,"ver":"0054","rssi":-61,"powerstatus":0, "doubleclickdisable":0}
notconnect:  same keys; name, mac and ver kept, rssi = last value (batteries out)
scanning:    not paired: name "", mac "00:00:00:00:00:00", ver "", rssi 0
```

| State | `getblehidstatus` `status` | `getStatusEx` |
| --- | --- | --- |
| Paired and connected | `connected` | `BleRemoteConnected` `1` plus the `BleRemote*` keys |
| Paired, not connected (batteries out) | `notconnect`, identity kept | `BleRemoteConnected` `0`, other keys missing |
| Not paired | `scanning`, empty name, zero MAC | `BleRemoteConnected` `0`, other keys missing |

`powerstatus` is the charging state. A WiiM Voice Remote (replaceable batteries) always sends
`0`. A WiiM Remote 2 LE (rechargeable; seen on a WiiM Sound Lite, firmware
`Linkplay.5.2.829446`) sends `1` while it charges and `0` when it is off the charger.
`getStatusEx` `BleRemote_power_status` had the same value in those captures. Once the battery
is full and the remote stays on the charger, `powerstatus` is `17` (solid green LED, "Charging
completed") and it stays at `17` until the remote is unplugged:

```text
charging:     {"status":"connected","error":0,"name":"WiiM Remote 2 LE","mac":"<BLE MAC>","battery":90,"ver":"0014","rssi":-94,"powerstatus":1,"doubleclickdisable":0}
not charging: same keys; "battery":100, "powerstatus":0
full, plugged: same keys; "battery":100, "powerstatus":17
```

The name is the only field that tells the two remotes apart, so pywiim reports `charging` only
for the names in `RECHARGEABLE_REMOTE_NAMES` (`"WiiM Remote 2 LE"`). `charging` is `True` for
`1`, `False` for `0` and `17`, and `None` for any other value. The parsed number is kept.

`getblehidstatus` `battery` lags after a battery change (0 right after, 100 on a later read; the
delay is unknown). pywiim uses that value anyway. `getStatusEx` is not polled to freshen it.

Volume step: `get_remote_volume_step` → `{"status":"OK","remote_volume_step":1}`;
`set_remote_volume_step:N` → `{"status":"OK"}` for N = 1-5 (app labels: 1 Fine Adjustment
(default), 2 Small Step, 3 Medium Step, 4 Large Step, 5 Quick Adjustment). Values outside 1-5
are not tested; pywiim rejects them before sending.

Never sent by pywiim (they pair, remove or update the remote): `blehidremoveall`,
`startblescan`, `blehidpair`, `getMvRemoteUpdateStart`, `getMvRemoteUpdateStartCheck`.
Device test scripts must block them in code. The BLE MAC is private: it is hidden from
`repr()`, never logged, and masked in diagnostics.

## Saved multiroom profiles

`multiroom:getnamegrouplist` returns saved profiles (`grouplist`) and
`current_group_id`. `multiroom:getSlaveList` already listed followers; newer
firmware also reports `group_type`, `surround`, and per-slave `group_channel`.
pywiim reads these. It does not activate a profile.

On 2026-12-31, three solo WiiM Pros (`Linkplay.4.8.833748`) answered both
commands. `getStatusEx` left `multiroom` empty, so `get_multiroom_status()`
used the `getSlaveList` fallback. Each Pro reported `group_type` 1 while solo
and listed one saved `group_type` 1 profile. That is not Home Theater.
`group_type` 3 has not been read on a local hub.

## Intentionally Not Exposed

One-off setup, account, network, update-server, token, static-IP, Wi-Fi, Alexa,
and factory-reset style commands from the app bundle are not good Home
Assistant surfaces. pywiim may keep selected read-only diagnostics over time,
but user-facing HA entities/services should focus on daily listening and
automation workflows. [ADR 023](adr/023-daily-use-surface.md) records that as
guidance for new features: daily use is the focus, and set-and-forget settings
are not.

## Real-Device Testing

Use the diagnostics CLI for a focused JSON report:

```bash
python -m pywiim.cli.diagnostics 192.168.1.100 --discovered-apis-only --output discovered-apis.json
```

Use `docs/testing/CURL_HTTPAPI.md` when raw HTTP payloads are needed. For each
endpoint, record:

- device model and firmware
- protocol/port used
- endpoint response when supported
- exact unsupported response when not supported
- whether the WiiM app setting changes the payload predictably

Once we have enough data, decide separately whether to wire these into:

- `source_catalog` metadata
- audio-output support lists
- capability flags
- diagnostics
- Home Assistant integration behavior

### Observed Devices

| Date | Device | Firmware | Supported discovered endpoints | Notes |
| --- | --- | --- | --- | --- |
| 2026-06-27 | Cabin Speakers (`WiiM_Pro_with_gc4a`) | `Linkplay.4.8.814756` | `getAudioInputEnable`, `GetAcousticCapability`, `getAllRoutines` | `getModeRename` returned empty/unsupported; `getSoundCardModeSupportList` returned empty. Inputs reported: `wifi`, `bluetooth`, `line-in`, `optical`. |
| 2026-06-27 | Main Deck (`ARYLIC_H50`) | `Linkplay.4.6.529755` | None | Optional endpoints returned firmware error payloads such as `unknown command` / `Fail`; helpers classify these as unsupported. |
| 2026-06-27 | Dock Speakers (`UP2STREAM_AMP_V4`) | `4.6.415145` | None | All five helpers returned unsupported/empty. |
| 2026-12-31 | Main Floor Speakers, Outdoor, Master Bedroom (`WiiM_Pro_with_gc4a`) | `Linkplay.4.8.833748` | `multiroom:getSlaveList`, `multiroom:getnamegrouplist` | Solo; `getStatusEx` left `multiroom` empty. `getSlaveList` reported `slaves` 0, `surround` 0, `group_type` 1. Each device returned one saved `group_type` 1 profile. Home Theater `group_type` 3 was not tested. |
