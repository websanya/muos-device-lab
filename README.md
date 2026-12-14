# muos-device-lab

Remote E2E QA harness for muOS Linux handhelds over SSH, `evemu-event`, and `screen.sh`.

Built for theme authors, port maintainers, and muOS developers who want repeatable UI navigation, real-hardware screenshot checks, and automated launch/exit regressions without manually tapping through menus on every change.

## Features

- **Zero external runtime dependencies:** pure Python 3.12+ standard library (optional Pillow for faster PNG inspection).
- **Device profiles:** built-in `rg40xx-h` profile (hardware-verified on muOS 2606.0 Andromeda via `/dev/muinput/h700-source`), `rg35xx-plus` template, plus custom JSON profiles.
- **Safe SSH transport:** invokes local `ssh` and `scp` with `BatchMode=yes`, `ConnectTimeout`, strict `shlex.quote` escaping, no `shell=True`, and guaranteed remote `/tmp` cleanup.
- **Declarative JSON scenarios:** chain `press`, `combo`, `sleep`, `screenshot`, `assert_cmd`, and `assert_nonblank` steps with machine-readable `--json` reports.

## Quick Start

```bash
pip install -e .
```

Verify SSH connectivity, `evemu-event`, input node, and `screen.sh` on your handheld:

```bash
export MUOS_LAB_HOST=192.0.2.50
muos-device-lab doctor --profile rg40xx-h
```

Inject input or grab a screenshot:

```bash
muos-device-lab press A --profile rg40xx-h
muos-device-lab combo MENU START --profile rg40xx-h
muos-device-lab screenshot artifacts/main-menu.png --profile rg40xx-h
```

Run a declarative E2E scenario:

```bash
muos-device-lab run scenarios/menu-smoke.json --profile rg40xx-h --json
```

## Built-in Profiles

| Profile | Input Node | Resolution | Status |
|---|---|---|---|
| `rg40xx-h` | `/dev/muinput/h700-source` | `640x480` | Verified on muOS 2606.0 |
| `rg35xx-plus` | `/dev/muinput/h700-source` | `640x480` | Template |

Pass `--profile /path/to/custom-profile.json` to define other handhelds or custom button maps.

## Example Scenarios

- [`scenarios/menu-smoke.json`](scenarios/menu-smoke.json): capture main menu, open Explore Content, verify non-blank screen, and return cleanly.
- [`scenarios/explore-navigation.json`](scenarios/explore-navigation.json): step through Explore Content systems and capture comparison screenshots.
- [`scenarios/retroarch-launch-exit.json`](scenarios/retroarch-launch-exit.json): launch a title, verify `retroarch` is active, exit via `MENU+START` twice, and verify return to frontend.

## Development

```bash
pip install -e ".[dev]"
pytest
ruff check src tests
mypy src
```

## Ecosystem

Part of a small muOS developer toolkit:
- [`muos-theme-lint`](https://github.com/websanya/muos-theme-lint): static theme & PlutoSVG glyph validator before installation.
- `muos-device-lab`: automated real-hardware E2E QA on the handheld.
- [`muos-observer`](https://github.com/websanya/muos-observer): runtime telemetry, Battery Lab, and playtime monitoring.

## License

MIT. See [LICENSE](LICENSE).
