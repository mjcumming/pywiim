# ADR 014: Audio Output Hardware — Probe Order and Field Semantics

## Status
Accepted - 2026-04-20. Amended 2026-12-10: a non-empty `getSoundCardModeSupportList` is the option list; the model catalog is the fallback. Amended again the same day: each row keeps its own set integer, and `devName` is the label when it is a known output name (section 2).

## Context
WiiM firmware and documentation evolved: **`getAudioOutputStatus`** may return **`unknown command`** on some models while **`getNewAudioOutputHardwareMode`** works. **`audiocast`** (and related fields) in **`getStatusEx`** are **not** the same semantics as fields in the **audio output status** JSON—conflating them caused wrong UI and wrong mode sends (e.g. USB Out mode numbers on Ultra).

## Decision

### 1. Probe order and fallbacks
- **Prefer** the modern / broadly working hardware-mode read (**`getNewAudioOutputHardwareMode`**) **first** when probing or refreshing output mode, with **fallback** to legacy **`getAudioOutputStatus`** (and profile-specific behavior) as implemented in **`API_DESIGN_PATTERNS`** and code.
- **False negatives** (marking `supports_audio_output` false because one probe failed) are unacceptable when another probe would succeed—capability and refresh logic should **retry / alternate** per documented patterns.

### 2. Output lists
- **`available_output_modes`** must reflect **hardware reality** (e.g. **no HDMI Out** on Ultra if HDMI is input-only; **USB Out** mode numbers from **device testing**, not stale public docs alone).
- A non-empty cached `getSoundCardModeSupportList` is the option list. Each option keeps the integer of its `mode` string (`SPDIF` 1, `AUX` 2, `COAX` 3, `PHONE_JACK` 4, `SPEAKER` 7, `UAC_CARD` 8). `index` is not that integer. `devName` is the label when the text is a known name (`"COAX Out"` → Coax Out, `"Speaker Out"` stays Speaker Out). A USB row stays USB Out when `devName` is a DAC product string. Unknown mode strings are omitted. Bluetooth Out and DLNA Out are overlays from `source` and `audiocast`; they are not rows in this list.
- A WiiM Amp on `WiiM_AMP` / `Linkplay.5.0.814734` reports one `AUDIO_OUTPUT_AUX_MODE` row with `devName` `"Speaker Out"` and hardware 2. The option is Speaker Out and the set command sends 2. Amp Ultra (`WiiM_Amp_Ultra`, `Linkplay.5.2.820839`), Sound Lite, and `WiiM_Amp_4layer` report `AUDIO_OUTPUT_SPEAKER_MODE` and hardware 7. Those options send 7. Selecting still uses `setAudioOutputHardwareMode`.
- The list is read at connect and again on the configuration tier (~60 s), because a USB DAC can be plugged in. An empty list, `unknown command`, or a transport failure falls through. An empty list is not "no outputs": a WiiM Pro on `Linkplay.4.8.814756` returned `[]` while the jacks were present, and the same model on `Linkplay.4.8.833748` returned the three jacks.
- Fallback is `get_device_output_modes`: Pro / Pro Plus Line, Optical, Coax; Mini Line, Optical; Ultra Line, Optical, Coax, USB, Headphone; Amp Ultra Speaker Out; Sound / Sound Lite Speaker Out; Amp Pro Line, USB. A plain WiiM Amp has no static list, because a guessed Speaker Out would send 7. The match requires `wiim` in the model key, and Amp Ultra is matched before Ultra. With no model yet, the list is Line, Optical, Coax. With a model, no rows, and no catalog entry, the only option is the current hardware mode: mode 2 is Line Out, and mode 7 on an Amp or Sound is Speaker Out. Bluetooth is not guessed that way. No captured row has an HDMI output mode string, so HDMI stays out of the fallback.
- **Mode integers are overloaded.** Do not treat the static `AUDIO_OUTPUT_MODE_MAP` as model-agnostic: **mode 4** is Bluetooth vs Headphone; **mode 7** is Speaker Out when the device reported `AUDIO_OUTPUT_SPEAKER_MODE` or the Amp / Sound fallback applies, HDMI Out when the catalog lists HDMI, and unresolved otherwise. The static map's HDMI default is not used for mode 7. A probed Speaker Out label is sent as that row's integer, not the static name map.
- `getAudioOutputModeSupportList` returns the same mode rows without `soundCard`. On every device where both commands were tried they succeeded or failed together, so it is not probed at runtime.

### 3. Field semantics
- Treat **`getStatusEx`** output-related fields and **dedicated audio output** endpoint JSON as **different schemas**—do not assume key names imply identical meaning across endpoints.

## Consequences
- New devices or firmware may require **probe order** or **capability** tweaks; changes belong with **regression tests** and **curl** documentation updates (**`docs/testing/CURL_HTTPAPI.md`**).
- Integrations should use **player-level** output APIs that respect the probe strategy, not hard-coded legacy endpoints.
