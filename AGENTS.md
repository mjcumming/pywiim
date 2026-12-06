# Agent instructions

This file is for AI coding agents: Claude Code, Cursor, Copilot, Codex. Humans read [CONTRIBUTING.md](CONTRIBUTING.md).

pywiim is the Python library for WiiM and LinkPlay speakers: HTTP and UPnP, parsing, capabilities, `Player`, and `Group`. Home Assistant entities and services belong in the [WiiM integration](https://github.com/mjcumming/wiim). Keep the repositories, commits, pull requests, and releases separate. Do not copy this library into the integration repo.

## Read first

- [docs/design/API_DESIGN_PATTERNS.md](docs/design/API_DESIGN_PATTERNS.md), [docs/design/DESIGN_PRINCIPLES.md](docs/design/DESIGN_PRINCIPLES.md), and [docs/design/ARCHITECTURE.md](docs/design/ARCHITECTURE.md) before changing device behavior.
- Group role follows [Group Role Logic](docs/design/API_DESIGN_PATTERNS.md#group-role-logic): `get_device_group_info()`, then the existing status, slave, and slave-list checks. Don't add stability tracking or debounce unless asked.
- [docs/design/adr/](docs/design/adr/README.md) lists decisions 001 through 027. Do not reverse an accepted ADR. Propose a new one that supersedes it. Leave these files where they are. The package cites them by number, and the WiiM integration links to them by path.
- Read only the sections a task needs.
- Follow [CONTRIBUTING.md](CONTRIBUTING.md).

Routine fixes do not need a design sign-off. Ask when a change would reverse an ADR, when the approach is unclear, or when you are about to add a device-specific special case.

## Hard rules

- Player code calls player methods, such as `player.get_audio_output_status()`, so the player cache stays current. Client methods are for the implementation of those player methods, and for scripts, the CLI, and tests.
- Capabilities decide endpoints and device differences. A model check, a hard-coded endpoint, or a one-off flag is a signal to look at the existing capability path first. See ADRs 003, 016, and 018.
- HTTPS is the default for device HTTP. See [ADR 015](docs/design/adr/015-https-default-and-protocol-port-fallback.md).
- New behavior and bug fixes need tests. Unit tests live in `tests/unit/`. Tests that need a device live in `tests/integration/` and use `WIIM_TEST_DEVICE`. Put scripts in `scripts/`.
- Take today's date from the system (`date +%Y-%m-%d`). Never write a placeholder date.
- Do not commit, push, tag, publish, or open issues or pull requests unless the maintainer asks.
- After a pull request is merged, delete its local branch, its remote branch, and any worktree made only for it. Keep a branch that still has unmerged work, an open pull request, or another stated use.

## Commands

```bash
source .venv/bin/activate
pip install -e ".[dev]"
make test
make check
```

After pushing a release candidate and before merging it, run `python scripts/prepare_release.py` with Docker and BuildKit. Publishing steps are in [docs/RELEASE_PROCESS.md](docs/RELEASE_PROCESS.md). When the maintainer asks for a release, use `make release VERSION=X.Y.Z`. The version in `pyproject.toml` has to match.

## Layout

```text
pywiim/                 library
tests/unit/             unit tests
tests/integration/      device tests
scripts/                manual tools
docs/design/            patterns, principles, architecture, ADRs
docs/integration/       Home Assistant and API reference
```
