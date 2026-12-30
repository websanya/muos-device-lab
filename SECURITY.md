# Security Policy

## Reporting a Vulnerability

Please do **not** open a public GitHub issue for security vulnerabilities.

Report vulnerabilities privately through **GitHub Private Vulnerability Reporting** in the repository's **Security** tab (`Security -> Advisories -> Report a vulnerability`).

## Trust boundary

- Scenario steps of type `assert_cmd` and `wait_for` run raw `cmd` strings on the remote device, unquoted, as the SSH user. On muOS handhelds this user is typically `root`.
- A scenario file is therefore a remote shell script: anything it can express, it can execute on the device.
- `output_dir` and all screenshot files are written on the local host where the CLI runs, not on the device.
- Run only trusted scenarios. Review scenario JSON and custom profile JSON before pointing the CLI at a device.

## Scope & Design Principles

- `muos-device-lab` runs local `ssh` and `scp` subprocesses with `BatchMode=yes`, strict `shlex.quote` argument escaping for argv-style commands, and no `shell=True`.
- Never commit device IP addresses, SSH private keys, or screenshots containing personal credentials into scenarios or repositories.
- Supply target hosts at runtime via `--host` or the `MUOS_LAB_HOST` environment variable.
