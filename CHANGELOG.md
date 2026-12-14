# Changelog

All notable changes to `muos-device-lab` are documented in this file.

## [0.1.0], 2026-12-14

### Added
- Built-in device profiles (`rg40xx-h` hardware-verified on muOS 2606.0 Andromeda, plus `rg35xx-plus` template) and custom JSON profile loader.
- Safe SSH/SCP transport (`SafeSSHClient`) using `BatchMode=yes`, `ConnectTimeout`, `shlex.quote`, and guaranteed remote `/tmp` screenshot cleanup.
- Declarative JSON E2E scenario runner (`press`, `combo`, `sleep`, `screenshot`, `assert_cmd`, `assert_nonblank`) with pure-Python PNG validation fallback.
- CLI subcommands: `profiles`, `doctor`, `press`, `combo`, `screenshot`, and `run --json`.
- Ready-to-run example scenarios (`menu-smoke.json`, `explore-navigation.json`, `retroarch-launch-exit.json`).
