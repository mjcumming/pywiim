# ADR 028: WiiM Router Join Uses `multiroom:JoinGroup`

## Status
Accepted - 2026-12-15

## Context
`ConnectMasterAp:JoinGroupMaster:eth<ip>:wifi0.0.0.0` is the router join in the Arylic HTTP API and the command pywiim has sent for years. On Sound Lite firmware `Linkplay.5.2.838341` it returns `OK` and the speaker stays solo ([wiim#344](https://github.com/mjcumming/wiim/issues/344)). `multiroom:JoinGroup:IP=<master ip>:uuid=<master uuid>` groups those speakers. The uuid is the master's 24-hex `getStatusEx` uuid. Linkplay's own SDK, which Home Assistant's built-in WiiM integration calls, sends only that command.

Both commands worked, in under about a second, on a WiiM Pro (`Linkplay.4.8.833748`), an Arylic H50 (`Linkplay.4.6.529755`), and an UP2STREAM Amp V4 (`4.6.415145`). Arylic's published multiroom page does not mention `JoinGroup`. Switching every brand to it would leave the documented Arylic command and is likely to break older LinkPlay boards we have not tried.

`JoinGroupMaster` and `JoinGroup` both return `OK` when the speaker ignores them, so the response cannot choose the command. [ADR 002](002-trust-api-after-success.md) does not apply to this request. The slave's role has to be read back. Sound Lites took about 10–11 seconds to appear in the master's slave list. A per-model timer is the wrong fix.

## Decision
- A WiiM slave on the router path, with the master's uuid already known, is joined with `multiroom:JoinGroup:IP=<ip>:uuid=<uuid>`.
- Arylic, Audio Pro, other LinkPlay slaves, a WiiM slave with no master uuid, and Wi-Fi Direct (firmware older than 4.2.8020) keep the commands they use now.
- The command is chosen before the request. There is no fallback attempt.
- Every join polls from the start and returns as soon as the slave is no longer solo. A slave still solo at 15 seconds is a failed join. The deadline does not vary by model or command.

## Consequences
- A future non-WiiM firmware that ignores `JoinGroupMaster` needs an explicit decision to widen `join_group_uuid`. Do not flip the default because one more brand happened to accept `JoinGroup`.
- Do not add a second join command after the first one fails. Do not give one model its own timeout.
