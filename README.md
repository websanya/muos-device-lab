# muos-device-lab

[![CI](https://github.com/websanya/muos-device-lab/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/websanya/muos-device-lab/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/websanya/muos-device-lab)](https://github.com/websanya/muos-device-lab/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-green)](LICENSE)
[![Python: 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB)](pyproject.toml)

CLI for remote E2E testing of muOS Linux handhelds over SSH, `evemu-event`, and `screen.sh`.

Built for theme authors, port maintainers, and muOS developers who want repeatable UI navigation, real-hardware screenshot checks, and automated launch and exit checks without manually tapping through menus on every change.

## Features

- Pure Python 3.12+ standard library, no external runtime dependencies. Pillow is optional and only makes PNG inspection faster.
- Built-in device profiles, including `rg40xx-h` hardware-verified on muOS 2606.0 Andromeda via `/dev/muinput/h700-source`, the `rg40xx-h-supernova-2612` profile for muOS 2612 Supernova, plus the `rg35xx-plus` template and custom JSON profiles.
- Safe SSH transport through local `ssh` and `scp` with `BatchMode=yes`, `ConnectTimeout`, strict `shlex.quote` escaping, no `shell=True`, UTF-8 replacement decoding for non-UTF-8 device output, and temporary file cleanup under `/tmp` after each run.
- Declarative JSON scenarios that chain `press`, `combo`, `sleep`, `screenshot`, `assert_cmd`, `assert_nonblank`, `wait_for`, and `ensure_awake` steps, with machine-readable `--json` reports.

## Quick start

```bash
pip install -e .
```

Verify SSH connectivity, `evemu-event`, input node, `screen.sh`, the muOS version against the selected profile (board name is reported), `/dev/fb0` holders, and idle/blank state on your handheld.

```bash
export MUOS_LAB_HOST=192.0.2.50
muos-device-lab doctor --profile rg40xx-h-supernova-2612
```

Use `rg40xx-h-supernova-2612` on muOS 2612 Supernova, where A maps to BTN_SOUTH and B maps to BTN_EAST. The older `rg40xx-h` profile keeps the legacy A/B mapping (A=BTN_EAST, B=BTN_SOUTH) and is for muOS 2606 Andromeda. `doctor` fails when the detected version prefix and the profile mapping disagree.

Inject input or grab a screenshot.

```bash
muos-device-lab press A --profile rg40xx-h-supernova-2612
muos-device-lab combo MENU START --profile rg40xx-h-supernova-2612
muos-device-lab screenshot artifacts/main-menu.png --profile rg40xx-h-supernova-2612
```

Run a declarative E2E scenario.

```bash
muos-device-lab run scenarios/menu-smoke.json --profile rg40xx-h-supernova-2612 --json
```

## Built-in profiles

| Profile | Input node | Resolution | Status |
|---|---|---|---|
| `rg40xx-h` | `/dev/muinput/h700-source` | `640x480` | Verified on muOS 2606.0 (legacy A/B mapping) |
| `rg40xx-h-supernova-2612` | `/dev/muinput/h700-source` | `640x480` | Verified on muOS 2612 (A=BTN_SOUTH, B=BTN_EAST) |
| `rg35xx-plus` | `/dev/input/event0` | `640x480` | Template |

Pass `--profile /path/to/custom-profile.json` to define other handhelds or custom button maps.

## Doctor checks

`doctor` verifies SSH reachability (`uname`), `evemu-event`, the profile input node, the `screen.sh` executable, and `/etc/os-release`. A failed `uname` stops the remaining checks early with a clear message. It then reads and reports the muOS version and board name, and fails when the version prefix and profile mapping disagree: 2612 and newer need `rg40xx-h-supernova-2612`, while 2601/2606 need `rg40xx-h`. It lists the processes holding `/dev/fb0`, fails when `muxmessage` holds it alongside a mux frontend, and warns when multiple processes hold it. It also probes the muOS idle/blank state (`/run/muos/idle_state`, `/tmp/mux_blank`) and warns when the device is idle or the screen is blank.

## Scenario steps

A scenario is a JSON object with `name`, optional `output_dir`, optional `continue_on_failure`, and a non-empty `steps` list. Allowed top-level keys are `name`, `output_dir`, `continue_on_failure`, `steps`, `description`, and `version`; unknown keys are rejected at load. Unknown per-step keys (for example a misspelled `stdout_regexp`) are rejected too.

- `press`: one logical button, optional `hold_delay`.
- `combo`: buttons pressed simultaneously, optional `hold_delay`.
- `sleep`: `seconds`, clamped to 0 to 60.
- `screenshot`: `as` names the shot; when `output_dir` is set, the copy there is what the report points at.
- `assert_cmd`: one-shot remote command check with `exit_code` (int or list), `stdout_regex`, `stdout_not_regex`, and `stdout_limit` (1 to 16384, default 200). Regexes match stdout only.
- `assert_nonblank`: PNG structure and not-solid check for a named screenshot or an explicit `path`.
- `wait_for`: like `assert_cmd` but polls until a deadline. Keys: `cmd`, `exit_code`, `stdout_regex`, `stdout_not_regex`, `stdout_limit`, `timeout` (0.1 to 120.0, default 10.0), `interval` (0.05 to 10.0, default 0.25). The report includes attempt count and elapsed time.
- `ensure_awake`: read-only probe of muOS idle/blank state; presses `button` (default `B`) when the device is blank and polls until awake. Keys: `button`, `timeout` (0.2 to 30.0, default 3.0), `settle` (0.0 to 5.0, default 0.2).

## Example scenarios

- [`scenarios/menu-smoke.json`](scenarios/menu-smoke.json) wakes the device, asserts `muxlaunch` is foreground and `muxplore` is absent, captures the main menu, presses A, waits for `muxplore` via `wait_for`, captures Explore, presses B, waits for `muxlaunch`, and asserts `muxplore` is absent. On RG40XX H with Supernova 2612 use `--profile rg40xx-h-supernova-2612`.
- [`scenarios/explore-navigation.json`](scenarios/explore-navigation.json) wakes the device, opens Explore with A, waits for `muxplore`, steps through systems with RIGHT, captures comparison screenshots, returns with B, and waits for `muxlaunch`.
- [`scenarios/retroarch-launch-exit.json`](scenarios/retroarch-launch-exit.json) wakes the device, launches a title with A, waits up to 12 seconds for `retroarch`, captures in-game, exits via `MENU+START` twice, waits for `retroarch` to exit and `muxplore` to return, and captures the result.
- [`scenarios/volume-observe.json`](scenarios/volume-observe.json) reads the muOS reported and saved volume alongside ALSA `audiocodec` mixer state three times on RG40XX H with Supernova 2612. This reads the built-in output, not external audio outputs. Run it explicitly with `--json` after boot, with playback stopped and headphones disconnected. It does not reboot or change settings. Compare the output with the expected setting manually; an unavailable mixer, an unavailable `audiocodec` card, or truncated output cannot establish the volume.

## Trust boundary

Scenarios execute arbitrary remote shell commands as the SSH user, which is usually `root` on the handheld. `assert_cmd` and `wait_for` pass raw `cmd` strings through unquoted, so a scenario file is effectively a remote shell script. Screenshot steps write PNG files into the local `output_dir`. Run only scenario files you trust.

## USB host snapshots

Use a known low-power USB device with a known VID:PID. Disconnect charging before connecting USB peripherals. Record snapshots before connection, immediately after connection, after 30 seconds, and after disconnection. Replace `1234:abcd` with the peripheral VID:PID.

```bash
muos-device-lab usb-snapshot --target 1234:abcd --phase before
muos-device-lab usb-snapshot --target 1234:abcd --phase connected
muos-device-lab usb-snapshot --target 1234:abcd --phase connected
muos-device-lab usb-snapshot --target 1234:abcd --phase after
```

Compare the JSON reports. The target should be absent, present in both connected snapshots, then absent. `not_enumerated` means the target was not observed, and `no_active_host_bus`, `source_unavailable`, or `transport_error` means the observation is incomplete. A snapshot does not decide whether a test passed. USB roles and UDC state are included when exposed by sysfs. Device serial numbers and storage contents are not read. This inventory does not diagnose descriptor errors or verify the device function.

## Development

```bash
pip install -e ".[dev]"
pytest
ruff check src tests
mypy src
```

## Related projects

Use [muos-theme-lint](https://github.com/websanya/muos-theme-lint) to catch theme and PlutoSVG errors before testing on hardware. For runtime telemetry and sleep battery tracking, see [muos-observer](https://websanya.github.io/muos-observer/). For a theme tested with this CLI, see [NeoRetro for muOS](https://websanya.github.io/muos-neoretro/). All active projects are indexed at [websanya.github.io](https://websanya.github.io/).

[Support muos-device-lab on Boosty](https://boosty.to/websanya)

## License

MIT. See [LICENSE](LICENSE).
