# Architecture Decision Records (ADRs)

ADRs capture **decisions we have committed to** so future changes don’t accidentally break them. They live alongside the rest of the design docs; the difference is that an ADR is a single, scoped decision with clear status and consequences.

## When to write an ADR

Write or update an ADR for a durable, non-obvious contract or trade-off that
future maintainers need in order to avoid undoing the decision. Examples are
stability guarantees, device capability probing, or an explicit reversal of an
earlier decision. A user-facing change or ordinary bug fix does not by itself
require a new ADR.

You do **not** need an ADR for:

- How-to or pattern docs (use the main design docs in `docs/design/`)
- One-off implementation details that are already clear from code and design docs

## Format

Use the same structure as [001-source-naming-stability.md](001-source-naming-stability.md):

1. **Title** – Short, decision-focused (e.g. “Source Naming Stability and Smart Normalization”).
2. **Status** – e.g. `Accepted - YYYY-MM-DD` (or Proposed / Deprecated / Superseded by ADR-XXX).
3. **Context** – What problem or situation led to this decision (constraints, pain points, options considered).
4. **Decision** – What we decided to do (concrete and actionable).
5. **Consequences** – Benefits, trade-offs, and any “we will / will not” follow-ups.

File naming: `NNN-short-slug.md` (e.g. `002-trust-api-after-success.md`). Number sequentially.

## Index

| ADR | Title | Status |
|-----|--------|--------|
| [001](001-source-naming-stability.md) | Source Naming Stability and Smart Normalization | Accepted |
| [002](002-trust-api-after-success.md) | Trust the API After Success — No Polling to Confirm | Accepted |
| [003](003-capability-probing-before-endpoints.md) | Capability Probing Before Using Endpoints | Accepted |
| [004](004-upnp-events-http-control.md) | UPnP for Events Only, HTTP API for All Control | Accepted |
| [005](005-led-indicator-and-display-apis.md) | LED Indicator and Display APIs | Accepted |
| [006](006-subwoofer-control-and-caching.md) | Subwoofer Control — WiiM-Only, Probing, Cache, Wire Semantics | Accepted |
| [007](007-media-position-raw-from-device.md) | Media Position and Duration — Raw from Device, No Client Estimation | Accepted |
| [008](008-loop-mode-vendor-specific-mapping.md) | Shuffle and Repeat (`loop_mode`) — Scheme and Source Context | Accepted |
| [009](009-group-role-and-slave-detection.md) | Multiroom Group Role — Authoritative `group` and `get_device_group_info` | Accepted |
| [010](010-wifi-direct-multiroom-player-resolution.md) | WiFi Direct Multiroom — UUID Resolution and Player Registry | Accepted |
| [011](011-stable-source-ids-and-catalog.md) | Stable Source Identifiers and `source_catalog` Round-Trip | Accepted |
| [012](012-play-notification-and-tts-fallback.md) | Play Notification (TTS) — Prompt Path, `play_url` Fallback, `force_interrupt` | Accepted |
| [013](013-http-apiresponse-parsed-and-raw.md) | HTTP API Layer — `ApiResponse(parsed, raw)` from `_request` | Accepted |
| [014](014-audio-output-hardware-probe-strategy.md) | Audio Output Hardware — Probe Order and Field Semantics | Accepted |
| [015](015-https-default-and-protocol-port-fallback.md) | Transport — HTTPS First and Port/Protocol Fallback | Accepted |
| [016](016-connect-time-read-only-capability-probes.md) | Connect-Time Capability Probes — Read-Only, Retries, Caching | Accepted |
| [017](017-eq-off-and-dynamic-preset-resolution.md) | EQ Presets — “Off” Semantics and Device-Native Preset Names | Accepted |
| [018](018-capabilities-dict-source-of-truth.md) | Client `capabilities` Dict — Single Source of Truth for Optional HTTP Features | Accepted |
| [019](019-12v-trigger-cache-and-configuration-tier-refresh.md) | 12V Trigger — Static Capability, Cache, Configuration-Tier Refresh | Accepted |
| [020](020-solo-and-group-channel-selection.md) | Solo and Group Output Channel Selection | Proposed |

| [021](021-a10-mkii-aux-input-evidence.md) | A10 MkII AUX Input — Advertised Command Evidence and Selectable Inputs | Proposed |
| [022](022-eq-preset-list-refresh.md) | Refresh EQ Preset Lists Separately from Active State | Accepted |
| [023](023-daily-use-surface.md) | Prefer Daily Use over Set-and-Forget Settings | Accepted |
| [024](024-getstatusex-off-regular-poll.md) | getStatusEx Stays Off the Regular Poll | Accepted |
| [025](025-wiim-voice-remote-state-and-volume-step.md) | WiiM Voice Remote — Capability, State Sources, Volume Step, and Safety | Accepted |
| [026](026-dlna-out-renderers.md) | DLNA Out — Toggle, Capability, Renderer List, Enable/Disable, Cadence, and Identity | Accepted |
| [027](027-mcu-tone-controls-over-uart-passthrough.md) | MCU Tone Controls over the UART Passthrough | Accepted |
| [028](028-wiim-router-join-command.md) | WiiM Router Join Uses `multiroom:JoinGroup` | Accepted |

When adding a new ADR, add a row to this table.
