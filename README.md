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
| `rg35xx-plus` | `/dev/muinput/h700-source` | `640x480` | Template |

Pass `--profile /path/to/custom-profile.json` to define other handhelds or custom button maps.

## Example scenarios

- [`scenarios/menu-smoke.json`](scenarios/menu-smoke.json) captures the main menu, opens Explore Content, verifies a non-blank screen, and returns cleanly.
- [`scenarios/explore-navigation.json`](scenarios/explore-navigation.json) steps through Explore Content systems and captures comparison screenshots.
- [`scenarios/retroarch-launch-exit.json`](scenarios/retroarch-launch-exit.json) launches a title, verifies `retroarch` is active, exits via `MENU+START` twice, and verifies return to frontend.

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
