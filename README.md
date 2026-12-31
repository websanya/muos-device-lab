# muos-device-lab

**English** | [Русский](README.ru.md)

[![CI](https://github.com/websanya/muos-device-lab/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/websanya/muos-device-lab/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/websanya/muos-device-lab)](https://github.com/websanya/muos-device-lab/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-green)](LICENSE)
[![Python: 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB)](pyproject.toml)

Presses buttons, takes screenshots, and runs UI tests on a real muOS handheld over SSH.

CLI for remote E2E testing of muOS Linux handhelds over SSH, `evemu-event`, and `screen.sh`.

Built for theme authors, port maintainers, and muOS developers who want repeatable UI navigation, real-hardware screenshot checks, and automated launch and exit checks without manually tapping through menus on every change.

## What it touches

- Sends real button presses to a live handheld through `evemu-event`.
- Runs scenario `cmd` strings as the SSH user (usually `root`) on the device.
- Writes temporary files under `/tmp` on the device and removes them after each run.
- Never writes to SD cards by itself.
- Scenarios can change settings or exit a running game, so start from a known screen with your game saved.

## Features

- Pure Python 3.12+ standard library, no external runtime dependencies. Pillow is optional and only makes PNG inspection faster.
- Built-in device profiles, including `rg40xx-h-supernova-2612` for muOS 2612 Supernova, `rg40xx-h-andromeda-2606` and the legacy `rg40xx-h` alias for 2601/2606, plus the `rg35xx-plus` template and custom JSON profiles.
- Hardened SSH transport through local `ssh` and `scp` with `BatchMode=yes`, `ConnectTimeout`, strict `shlex.quote` escaping, no `shell=True`, UTF-8 replacement decoding for non-UTF-8 device output, and temporary file cleanup under `/tmp` after each run.
- Declarative JSON scenarios that chain `press`, `combo`, `sleep`, `screenshot`, `assert_cmd`, `assert_nonblank`, `wait_for`, and `ensure_awake` steps, with machine-readable JSON reports.

## Prerequisites

- Python 3.12+ on the machine running the CLI.
- SSH enabled on the muOS handheld.
- An SSH key installed on the device, for example with `ssh-copy-id root@192.0.2.50`.
- One manual login first, `ssh root@192.0.2.50`, so `known_hosts` is populated; `BatchMode=yes` cannot prompt for passwords or host keys.
- Environment variables for the target:
  - `MUOS_LAB_HOST`, the handheld address, for example `192.0.2.50`.
  - `MUOS_LAB_USER`, the SSH user, usually `root`.
  - `MUOS_LAB_PROFILE`, the device profile, for example `rg40xx-h-supernova-2612`.
- `evemu-event` on the handheld (`preflight` checks that it is present).
- Optional `[images]` extra pulls `Pillow>=11.0` and makes PNG inspection faster, for example `pipx install "muos-device-lab[images] @ git+https://github.com/websanya/muos-device-lab@main"`.

## Quick start

### 2612 Supernova vs 2601/2606 Andromeda

| Profile | A/B mapping | Firmware |
| :--- | :--- | :--- |
| `rg40xx-h-supernova-2612` | `A=BTN_SOUTH, B=BTN_EAST` | muOS 2612 Supernova |
| `rg40xx-h-andromeda-2606` | `A=BTN_EAST, B=BTN_SOUTH` | muOS 2601/2606 Andromeda |
| `rg40xx-h` | `A=BTN_EAST, B=BTN_SOUTH` | Default legacy alias matching 2601/2606 |
| `rg35xx-plus` | Verify on device | Template; verify input node and A/B mapping on device |

`preflight`/`doctor`, `press`, `combo`, and `run` all read `/opt/muos/config/system/version` and refuse to continue on an A/B mapping mismatch unless `--skip-version-check` is passed.

### Install

```bash
pipx install git+https://github.com/websanya/muos-device-lab@main
```

To pin `v0.2.1` instead, replace `@main` with `@v0.2.1`, noting that it uses `doctor`, needs an explicit `--profile` on each command, and reports with `--json`, without the version guard on `press`, `combo`, and `run`.

`git clone` is only needed for the bundled `scenarios/` folder or for development.

Point the CLI at your handheld:

```bash
export MUOS_LAB_HOST=192.0.2.50
export MUOS_LAB_USER=root
export MUOS_LAB_PROFILE=rg40xx-h-supernova-2612
```

### Checks without button presses

```bash
muos-device-lab profiles
muos-device-lab preflight
muos-device-lab screenshot artifacts/main-menu.png
```

`preflight` has the alias `doctor`. Sample output:

```text
$ muos-device-lab preflight
[ ok ] ssh reachability (uname)
[ ok ] evemu-event present
[ ok ] input node /dev/muinput/h700-source
[ ok ] screen.sh executable (/opt/muos/script/web/screen.sh)
[ ok ] os-release present
[ ok ] muOS version: 2612.0_SUPERNOVA
[ ok ] board: rg40xx-h
[ ok ] /dev/fb0 holders: 1234 (muxlaunch)
[ ok ] device not idle/blank
doctor: all checks passed for profile rg40xx-h-supernova-2612
```

### Real button presses

> These send real button presses to the handheld. Save your game and return to the main menu first.

```bash
muos-device-lab press A
muos-device-lab combo MENU START
```

### Scenarios

```bash
muos-device-lab run scenarios/menu-smoke.json --format json
```

`--format json` has the alias `--json`. Note that `muos-device-lab preflight` (alias `doctor`) checks a live device over SSH, while `muos-sd-doctor` (in development) checks SD cards offline.

## Exit codes

| Code | Meaning |
| :--- | :--- |
| 0 | Passed |
| 1 | Failed check or scenario, firmware/profile mismatch, or SSH failure |
| 2 | Usage or input error |

## Built-in profiles

| Profile | Input node | Resolution | Status |
| :--- | :--- | :--- | :--- |
| `rg40xx-h-supernova-2612` | `/dev/muinput/h700-source` | `640x480` | Verified on muOS 2612 Supernova |
| `rg40xx-h-andromeda-2606` | `/dev/muinput/h700-source` | `640x480` | For muOS 2601/2606 Andromeda (legacy A/B mapping) |
| `rg40xx-h` | `/dev/muinput/h700-source` | `640x480` | Default legacy alias matching 2601/2606 |
| `rg35xx-plus` | `/dev/input/event0` | `640x480` | Template; verify input node and A/B mapping on device |

Pass `--profile /path/to/custom-profile.json` to define other handhelds or custom button maps.

## Preflight checks

`preflight` (alias `doctor`) verifies SSH reachability (`uname`), `evemu-event`, the profile input node, the `screen.sh` executable, and `/etc/os-release`. A failed `uname` stops the remaining checks early with a clear message. It then reads `/opt/muos/config/system/version` and the board name, and fails when the detected version prefix and the profile A/B mapping disagree: 2612 and newer need `rg40xx-h-supernova-2612`, while 2601/2606 need `rg40xx-h` or `rg40xx-h-andromeda-2606`. Pass `--skip-version-check` to override. It lists the processes holding `/dev/fb0`, fails when `muxmessage` holds it alongside a mux frontend, and warns when multiple processes hold it. It also probes the muOS idle/blank state (`/run/muos/idle_state`, `/tmp/mux_blank`) and warns when the device is idle or the screen is blank.

## Custom profile & scenario examples

A minimal custom profile:

```json
{
  "name": "my-handheld",
  "input_device": "/dev/input/event0",
  "resolution": [640, 480],
  "screen_cmd": "/opt/muos/script/web/screen.sh",
  "buttons": {
    "A": "BTN_SOUTH",
    "B": "BTN_EAST",
    "MENU": "BTN_MODE",
    "START": "BTN_START",
    "UP": "ABS_HAT0Y:-1"
  }
}
```

A minimal scenario:

```json
{"name": "quick", "steps": [
  {"type": "ensure_awake"},
  {"type": "press", "button": "A"},
  {"type": "wait_for", "cmd": ["pgrep", "-x", "muxplore"], "timeout": 5.0},
  {"type": "screenshot", "as": "explore"}
]}
```

Run them with `--profile /path/to/custom-profile.json` and `run /path/to/scenario.json`.

## Scenario steps

A scenario is a JSON object with `name`, optional `output_dir`, optional `continue_on_failure`, and a non-empty `steps` list. Allowed top-level keys are `name`, `output_dir`, `continue_on_failure`, `steps`, `description`, and `version`; unknown keys are rejected at load. Unknown per-step keys (for example a misspelled `stdout_regexp`) are rejected too.

- `press`: one logical button, optional `hold_delay`.
- `combo`: buttons pressed simultaneously, optional `hold_delay`.
- `sleep`: `seconds`, clamped to 0 to 60.
- `screenshot`: `as` names the shot; when `output_dir` is set, the copy there is what the report points at.
- `assert_cmd`: one-shot remote command check with `exit_code` (int or list), `stdout_regex`, `stdout_not_regex`, and `stdout_limit` (1 to 16384, default 200). Regexes match stdout only.
- `assert_nonblank`: PNG structure and not-solid check for a named screenshot or an explicit `path`.
- `wait_for`: like `assert_cmd` but polls until a deadline. Keys: `cmd`, `exit_code`, `stdout_regex`, `stdout_not_regex`, `stdout_limit`, `timeout` (0.1 to 120.0, default 10.0), `interval` (0.05 to 10.0, default 0.25). The report includes attempt count and elapsed time.
- `ensure_awake`: probes the muOS idle/blank state (`/run/muos/idle_state`, `/tmp/mux_blank`) and presses `button` (default `B`) when the device is idle or the screen is blank, then polls until awake. Not purely read-only: it can send a real button press. Keys: `button`, `timeout` (0.2 to 30.0, default 3.0), `settle` (0.0 to 5.0, default 0.2).

## Example scenarios

- [`scenarios/menu-smoke.json`](scenarios/menu-smoke.json)
  - Start screen: Main Menu (`muxlaunch`), with `Explore Content` highlighted and no game running.
  - Side effects: wakes the device, presses A and B, switches the foreground between `muxlaunch` and `muxplore`, and writes screenshots into `output_dir`.
  - Wakes the device, asserts `muxlaunch` is foreground and `muxplore` is absent, captures the main menu, presses A, waits for `muxplore` via `wait_for`, captures Explore, presses B, waits for `muxlaunch`, and asserts `muxplore` is absent.
- [`scenarios/explore-navigation.json`](scenarios/explore-navigation.json)
  - Start screen: Main Menu (`muxlaunch`), with `Explore Content` highlighted.
  - Side effects: presses A, RIGHT, and B, and writes comparison screenshots.
  - Wakes the device, opens Explore with A, waits for `muxplore`, steps through systems with RIGHT, captures comparison screenshots, returns with B, and waits for `muxlaunch`.
- [`scenarios/retroarch-launch-exit.json`](scenarios/retroarch-launch-exit.json)
  - Start screen: inside Explore (`muxplore`), with a launchable RetroArch game highlighted, and your game saved, because exiting can lose progress.
  - Side effects: launches RetroArch, exits via `MENU+START` twice, changes in-game state, writes screenshots, and lets RetroArch write save or state files to the SD card.
  - Wakes the device, launches a game with A, waits up to 12 seconds for `retroarch`, captures in-game, exits via `MENU+START` twice, waits for `retroarch` to exit and `muxplore` to return, and captures the result.
- [`scenarios/volume-observe.json`](scenarios/volume-observe.json)
  - Preconditions: run after boot, with playback stopped and headphones disconnected; it reads the built-in output, not external audio outputs.
  - Side effects: none beyond reads; it does not reboot or change settings.
  - Reads the muOS reported and saved volume alongside ALSA `audiocodec` mixer state three times on RG40XX H with Supernova 2612. Run it explicitly with `--json`. Compare the output with the expected setting manually; an unavailable mixer, an unavailable `audiocodec` card, or truncated output cannot establish the volume.

## Trust boundary

Scenarios execute arbitrary remote shell commands as the SSH user, which is usually `root` on the handheld. `assert_cmd` and `wait_for` accept either a string `cmd`, which is passed to the remote shell without escaping, or an argv list `cmd` such as `["pgrep", "-x", "muxplore"]`, whose arguments are shell-quoted. A string `cmd` makes a scenario file effectively a remote shell script. Screenshot steps write PNG files into the local `output_dir`. Run only scenario files you trust.

## USB host snapshots

`usb-snapshot` records a point-in-time inventory of the USB host state around connecting a known low-power peripheral with a known VID:PID. Disconnect charging before attaching USB peripherals to the OTG port, then capture `before`, `connected` immediately, `connected` after 30 seconds, and `after`. Compare the JSON reports; a snapshot does not decide whether a test passed. Full walkthrough, phases, and status meanings live in [docs/usb.md](docs/usb.md).

## Development

```bash
pip install -e ".[dev]"
pytest
ruff check src tests
mypy src
bandit -r src
```

## Related muOS projects

| Project | What it does |
| :--- | :--- |
| [muos-neoretro](https://github.com/websanya/muos-neoretro) | Dark and light themes for all 5 muOS resolutions |
| [muos-observer](https://github.com/websanya/muos-observer) | Self-hosted playtime, Wrapped cards, and Battery Lab sleep telemetry |
| [muos-theme-lint](https://github.com/websanya/muos-theme-lint) | Static linter for unpacked muOS themes (no handheld needed) |
| [muos-device-lab](https://github.com/websanya/muos-device-lab) | Live UI automation, input injection, and screenshot harness over SSH |
| [muos-sd-doctor](https://github.com/websanya/muos-sd-doctor) | Offline SD card layout and archive diagnostics (design phase) |

## Support

If the project saves you time, support it on [Boosty](https://boosty.to/websanya).

## License

MIT. See [LICENSE](LICENSE).
