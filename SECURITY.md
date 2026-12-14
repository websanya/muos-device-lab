# Security Policy

## Reporting a Vulnerability

Please do **not** open a public GitHub issue for security vulnerabilities.

Report vulnerabilities privately through **GitHub Private Vulnerability Reporting** in the repository's **Security** tab (`Security -> Advisories -> Report a vulnerability`).

## Scope & Design Principles

- `muos-device-lab` runs local `ssh` and `scp` subprocesses with `BatchMode=yes`, strict `shlex.quote` argument escaping, and no `shell=True`.
- Never commit device IP addresses, SSH private keys, or screenshots containing personal credentials into scenarios or repositories.
- Supply target hosts at runtime via `--host` or the `MUOS_LAB_HOST` environment variable.
