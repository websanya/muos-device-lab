# Changelog

All notable changes to `muos-device-lab` are documented in this file.

## [Unreleased]

### Added
- Built-in device profile `rg40xx-h-andromeda-2606` (A maps to BTN_EAST, B maps to BTN_SOUTH) for muOS 2601/2606 Andromeda.
- `preflight` as an alias for `doctor`.
- `MUOS_LAB_PROFILE` and `MUOS_LAB_USER` environment variables for the device profile and SSH user.
- `--format json` as an alias for `--json`.
- `docs/usb.md` with a full `usb-snapshot` walkthrough (charging disconnection, labeled phases, status meanings, and the boundary vs `muos-observer`).
- `README.ru.md` with Russian documentation.

### Changed
- `press`, `combo`, and `run` now read `/opt/muos/config/system/version` and refuse on an A/B mapping mismatch unless `--skip-version-check` is passed.
- `preflight` and `doctor` now check the A/B button mapping declared by the selected profile instead of only hardcoded `rg40xx-h` profile names, so `rg35xx-plus` and custom profiles with legacy mappings fail on 2612 and newer without `--skip-version-check`.
- Documentation safety and onboarding rewrite: new "What it touches" and "Trust boundary" framing, prerequisites with `known_hosts` population, exit codes table, firmware/profile mapping table, and example scenario preconditions and side effects.

## [0.2.1] - 2026-12-30

### Added
- `wait_for` step type: polls a command with the same expectations as `assert_cmd` (`exit_code`, `stdout_regex`, `stdout_not_regex`, `stdout_limit`) until the expectations pass or the deadline expires, with configurable `timeout` (0.1 to 120.0) and `interval` (0.05 to 10.0) (#13).
- `ensure_awake` step type: read-only muOS idle/blank probe (`/run/muos/idle_state`, `/tmp/mux_blank`) that wakes the device with a single button press when needed and polls until awake (#13).
- `doctor` now reads the muOS version and board name and fails when the version prefix and profile mapping disagree (2612 and newer need `rg40xx-h-supernova-2612`, 2601/2606 need `rg40xx-h`), lists `/dev/fb0` holders (failing when `muxmessage` holds it alongside a mux frontend), and warns when the device reports idle or blank state. A failed `uname` stops the remaining checks early (#13).
- Strict scenario validation: unknown top-level keys and unknown per-step keys (for example a misspelled `stdout_regexp`) are rejected at load time (#13).
- Deterministic tests for the exact generated remote `evemu-event` command strings, release-failure exit-code propagation, non-UTF-8 output decoding, doctor profile/fb0/idle checks, `wait_for`, `ensure_awake`, screenshot state reset, workdir ownership, and repo scenario loading (#13).

### Changed
- `send_evemu_sequence` now tracks release exit codes: a failed release propagates a non-zero exit code even when press and sleep succeeded (#13).
- `SafeSSHClient` decodes remote stdout/stderr as UTF-8 with replacement, so non-UTF-8 device bytes never raise `UnicodeDecodeError` (#13).
- `ScenarioRunner.cleanup()` only removes workdirs it created; caller-supplied workdirs are preserved (#13).
- Screenshot steps report the persistent `output_dir` copy path in the report when an output dir is configured (#13).
- `menu-smoke.json`, `explore-navigation.json`, and `retroarch-launch-exit.json` start with `ensure_awake` and replace fixed sleeps with `wait_for` wherever process transitions are expected (#13).

## [0.2.0] - 2026-12-30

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

## [0.1.1] - 2026-12-14

### Fixed
- Fixed `argparse` subparsers overwriting root-level flags (`muos-device-lab --host X press A`) by suppressing subparser defaults.
- Hardened `SafeSSHClient`: strict regex validation for `host` and `user`, IPv6 bracket handling in `scp`, `-o LogLevel=ERROR`, and strict float range validation (`0..10s`, `f"{x:.3f}"`) for `hold_delay`/`inter_delay`.
- Fixed `assert_cmd` to treat SSH transport (`255`) and timeout (`124`) as failures instead of matching `exit_code` or `stderr`.
- Fixed 3-part `EV_KEY:CODE:1` button specs to always emit a paired release event (`0`).
- Hardened PNG IHDR length checks, caught `re.error`/`TypeError`/`AttributeError`/`struct.error` in scenario steps, and ensured `cmd_run` cleans up temporary workdirs when `output_dir` is set.

## [0.1.0] - 2026-12-14

### Added
- Built-in device profiles (`rg40xx-h` hardware-verified on muOS 2606.0 Andromeda, plus `rg35xx-plus` template) and custom JSON profile loader.
- Safe SSH/SCP transport (`SafeSSHClient`) using `BatchMode=yes`, `ConnectTimeout`, `shlex.quote`, and guaranteed remote `/tmp` screenshot cleanup.
- Declarative JSON E2E scenario runner (`press`, `combo`, `sleep`, `screenshot`, `assert_cmd`, `assert_nonblank`) with pure-Python PNG validation fallback.
- CLI subcommands: `profiles`, `doctor`, `press`, `combo`, `screenshot`, and `run --json`.
- Ready-to-run example scenarios (`menu-smoke.json`, `explore-navigation.json`, `retroarch-launch-exit.json`).
