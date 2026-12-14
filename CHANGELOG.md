# Changelog

All notable changes to `muos-device-lab` are documented in this file.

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
