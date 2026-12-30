# muos-device-lab

[![CI](https://github.com/websanya/muos-device-lab/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/websanya/muos-device-lab/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/websanya/muos-device-lab)](https://github.com/websanya/muos-device-lab/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-green)](LICENSE)
[![Python: 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB)](pyproject.toml)

CLI for remote E2E testing of muOS Linux handhelds over SSH, `evemu-event`, and `screen.sh`.

Built for theme authors, port maintainers, and muOS developers who want repeatable UI navigation, real-hardware screenshot checks, and automated launch and exit checks without manually tapping through menus on every change.

## Features

- Pure Python 3.12+ standard library, no external runtime dependencies. Pillow is optional and only makes PNG inspection faster.
- Built-in device profiles, including `rg40xx-h`, hardware-verified on muOS 2606.0 Andromeda via `/dev/muinput/h700-source`, plus the `rg35xx-plus` template and custom JSON profiles.
- Safe SSH transport through local `ssh` and `scp` with `BatchMode=yes`, `ConnectTimeout`, strict `shlex.quote` escaping, no `shell=True`, and temporary file cleanup under `/tmp` after each run.
- Declarative JSON scenarios that chain `press`, `combo`, `sleep`, `screenshot`, `assert_cmd`, and `assert_nonblank` steps, with machine-readable `--json` reports.

## Quick start

```bash
pip install -e .
```

Verify SSH connectivity, `evemu-event`, input node, and `screen.sh` on your handheld.

```bash
export MUOS_LAB_HOST=192.0.2.50
muos-device-lab doctor --profile rg40xx-h
```

Inject input or grab a screenshot.

```bash
muos-device-lab press A --profile rg40xx-h
muos-device-lab combo MENU START --profile rg40xx-h
muos-device-lab screenshot artifacts/main-menu.png --profile rg40xx-h
```

Run a declarative E2E scenario.

```bash
muos-device-lab run scenarios/menu-smoke.json --profile rg40xx-h --json
```

## Built-in profiles

| Profile | Input node | Resolution | Status |
|---|---|---|---|
| `rg40xx-h` | `/dev/muinput/h700-source` | `640x480` | Verified on muOS 2606.0 |
| `rg40xx-h-supernova-2612` | `/dev/muinput/h700-source` | `640x480` | Verified on muOS 2612 (A=BTN_SOUTH, B=BTN_EAST) |
| `rg35xx-plus` | `/dev/input/event0` | `640x480` | Template |

Pass `--profile /path/to/custom-profile.json` to define other handhelds or custom button maps.

## Example scenarios

- [`scenarios/menu-smoke.json`](scenarios/menu-smoke.json) checks the `muxlaunch` to `muxplore` transition and back, with screenshots. Wake the device, open the main menu and select Explore Content before starting. On RG40XX H with Supernova 2612 use `--profile rg40xx-h-supernova-2612`.
- [`scenarios/volume-observe.json`](scenarios/volume-observe.json) reads the muOS reported and saved volume alongside ALSA `audiocodec` mixer state three times on RG40XX H with Supernova 2612. This reads the built-in output, not external audio outputs. Run it explicitly with `--json` after boot, with playback stopped and headphones disconnected. It does not reboot or change settings. Compare the output with the expected setting manually; an unavailable mixer, an unavailable `audiocodec` card, or truncated output cannot establish the volume.
- [`scenarios/explore-navigation.json`](scenarios/explore-navigation.json) steps through Explore Content systems and captures comparison screenshots.
- [`scenarios/retroarch-launch-exit.json`](scenarios/retroarch-launch-exit.json) launches a title, verifies `retroarch` is active, exits via `MENU+START` twice, and verifies return to frontend.

For `assert_cmd`, `stdout_limit` can be an integer from 1 to 16384; the default is 200 characters. Reports flag truncated output.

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

---

[Support muos-device-lab on Boosty](https://boosty.to/websanya)

## License

MIT. See [LICENSE](LICENSE).
