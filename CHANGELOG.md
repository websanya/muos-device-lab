# Changelog

All notable changes to `muos-device-lab` are documented in this file.

## [0.2.0], 2026-12-30

### Added
- Built-in device profile `rg40xx-h-supernova-2612`. A maps to BTN_SOUTH and B maps to BTN_EAST. The legacy A/B mapping in `rg40xx-h` remains unchanged.
- Built-in audiocodec mixer volume observation scenario in `scenarios/volume-observe.json`. It captures built-in output only and relies on manual comparison.
- USB controller state snapshot command `usb-snapshot` in `usb.py`. Snapshots describe controller state at capture time and cannot prove peripheral operation.

### Changed
- `scenarios/menu-smoke.json` now asserts foreground module transitions for Home (`muxlaunch`) and Explore (`muxplore`).
- `assert_cmd` now supports a configurable `stdout_limit` (1 to 16384 characters, default 200) and marks truncated output in reports.
- Updated the `rg35xx-plus` template profile input node to `/dev/input/event0` in `README.md`.

### Fixed
- `SafeSSHClient.capture_screenshot()` now removes temporary remote `.png.state` files alongside screenshots on both success and failure.

## [0.1.1], 2026-12-14

### Fixed
- Fixed `argparse` subparsers overwriting root-level flags (`muos-device-lab --host X press A`) by suppressing subparser defaults.
- Hardened `SafeSSHClient`: strict regex validation for `host` and `user`, IPv6 bracket handling in `scp`, `-o LogLevel=ERROR`, and strict float range validation (`0..10s`, `f"{x:.3f}"`) for `hold_delay`/`inter_delay`.
- Fixed `assert_cmd` to treat SSH transport (`255`) and timeout (`124`) as failures instead of matching `exit_code` or `stderr`.
- Fixed 3-part `EV_KEY:CODE:1` button specs to always emit a paired release event (`0`).
- Hardened PNG IHDR length checks, caught `re.error`/`TypeError`/`AttributeError`/`struct.error` in scenario steps, and ensured `cmd_run` cleans up temporary workdirs when `output_dir` is set.

## [0.1.0], 2026-12-14

### Added
- Built-in device profiles (`rg40xx-h` hardware-verified on muOS 2606.0 Andromeda, plus `rg35xx-plus` template) and custom JSON profile loader.
- Safe SSH/SCP transport (`SafeSSHClient`) using `BatchMode=yes`, `ConnectTimeout`, `shlex.quote`, and guaranteed remote `/tmp` screenshot cleanup.
- Declarative JSON E2E scenario runner (`press`, `combo`, `sleep`, `screenshot`, `assert_cmd`, `assert_nonblank`) with pure-Python PNG validation fallback.
- CLI subcommands: `profiles`, `doctor`, `press`, `combo`, `screenshot`, and `run --json`.
- Ready-to-run example scenarios (`menu-smoke.json`, `explore-navigation.json`, `retroarch-launch-exit.json`).
