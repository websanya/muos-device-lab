# Engineering & QA Rules (`muos-device-lab`)

## Core Testing Rule (No Test, No Merge)

1. **Bug fixes:** Every bug fix must ship with a regression test in `tests/` that fails before the fix and passes after.
2. **New features:** Every feature must ship with deterministic stub-SSH unit tests (`pytest`), `ruff check`, and `bandit -q -ll`.
3. **Scenario schema stability:** Treat the JSON scenario format as a versioned contract (`muos-neoretro` depends on it). Do not make breaking schema changes in patch releases.
4. **Pre-release hardware smoke:** Run at least one live scenario (`doctor` + `scenarios/menu-smoke.json`) on a real muOS handheld before tagging a release.

## RG40XX H on Supernova

Use `rg40xx-h-supernova-2612` on 2612. Keep the older A and B mapping in `rg40xx-h`. Start `menu-smoke.json` awake with Content selected. Check both foreground modules across the transition. The volume scenario observes the built-in `audiocodec` mixer. USB snapshots describe the controller at capture time and cannot prove that a peripheral works.

## Security Invariants

- Never use `shell=True`; always pass argv lists with `--` before SSH/SCP operands and `shlex.quote` for remote commands.
- Always validate host/user/button/screenshot inputs strictly and clean up remote `/tmp` files in `finally`.
