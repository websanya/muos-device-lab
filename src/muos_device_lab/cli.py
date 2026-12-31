"""muos-device-lab CLI: remote E2E QA for muOS Linux handhelds.

Stdlib-only transport (system ssh/scp + evemu-event on the device).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Sequence
from pathlib import Path

from .profiles import DeviceProfile, get_profile, list_profiles, load_profile_file
from .runner import ScenarioRunner, load_scenario
from .ssh import SafeSSHClient, SSHError
from .usb import usb_snapshot

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_USAGE = 2

_VERSION_PREFIX_RE = re.compile(r"^([0-9]{4})")

# Read-only /dev/fb0 holder probe: one "pid:comm" line per distinct holder.
_FB0_HOLDERS_SH = r"""for fd in /proc/[0-9]*/fd/*; do
  tgt=$(readlink "$fd" 2>/dev/null) || continue
  [ "$tgt" = "/dev/fb0" ] || continue
  pid=${fd#/proc/}
  pid=${pid%%/*}
  comm=$(cat "/proc/$pid/comm" 2>/dev/null) || comm='?'
  printf '%s:%s\n' "$pid" "$comm"
done"""

# Read-only idle/blank probe: exit 0 when idle or blanked, exit 1 otherwise.
_IDLE_BLANK_SH = r"""if [ -e /tmp/mux_blank ]; then exit 0; fi
state=$(cat /run/muos/idle_state 2>/dev/null)
if [ "$state" = "1" ]; then exit 0; fi
exit 1"""


def _common_parser(*, suppress_defaults: bool = False) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(add_help=False)
    d_host = argparse.SUPPRESS if suppress_defaults else os.environ.get("MUOS_LAB_HOST")
    d_user = argparse.SUPPRESS if suppress_defaults else (os.environ.get("MUOS_LAB_USER") or "root")
    d_port = argparse.SUPPRESS if suppress_defaults else 22
    d_key = argparse.SUPPRESS if suppress_defaults else None
    d_prof = argparse.SUPPRESS if suppress_defaults else (os.environ.get("MUOS_LAB_PROFILE") or "rg40xx-h")
    d_time = argparse.SUPPRESS if suppress_defaults else 30
    parser.add_argument(
        "--host",
        default=d_host,
        help="device hostname or IP (or set MUOS_LAB_HOST)",
    )
    parser.add_argument("--user", default=d_user, help="SSH user (default: root)")
    parser.add_argument("--port", type=int, default=d_port, help="SSH port (default: 22)")
    parser.add_argument("--key", default=d_key, help="path to SSH private key (optional)")
    parser.add_argument(
        "--profile",
        default=d_prof,
        help="device profile name or path to a custom JSON profile (default: rg40xx-h)",
    )
    parser.add_argument(
        "--timeout", type=int, default=d_time, help="per-command timeout in seconds"
    )
    parser.add_argument(
        "--skip-version-check",
        action="store_true",
        default=argparse.SUPPRESS if suppress_defaults else False,
        help="skip muOS version vs A/B button mapping check before sending input or running scenarios",
    )
    return parser


def build_parser() -> argparse.ArgumentParser:
    common_root = _common_parser(suppress_defaults=False)
    common_sub = _common_parser(suppress_defaults=True)
    parser = argparse.ArgumentParser(
        prog="muos-device-lab",
        description=(
            "Remote E2E QA harness for muOS Linux handhelds "
            "(SSH + evemu-event + screen.sh)."
        ),
        parents=[common_root],
    )
    sub = parser.add_subparsers(dest="command", required=True)

    prof_cmd = sub.add_parser("profiles", parents=[common_sub], help="list built-in device profiles")
    prof_fmt = prof_cmd.add_mutually_exclusive_group()
    prof_fmt.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="print built-in profiles as JSON",
    )
    prof_fmt.add_argument(
        "--format",
        choices=("text", "json"),
        default=None,
        dest="fmt",
        help="output format (json is equivalent to --json)",
    )
    sub.add_parser(
        "doctor",
        parents=[common_sub],
        help="check SSH reachability and device prerequisites",
    )
    sub.add_parser(
        "preflight",
        parents=[common_sub],
        help="alias for doctor (check SSH reachability and device prerequisites)",
    )

    press = sub.add_parser("press", parents=[common_sub], help="press one logical button")
    press.add_argument("button", help="logical button name, e.g. A, UP, START")

    combo = sub.add_parser(
        "combo", parents=[common_sub], help="press buttons simultaneously"
    )
    combo.add_argument("buttons", nargs="+", help="logical button names")

    shot = sub.add_parser("screenshot", parents=[common_sub], help="grab a screenshot")
    shot.add_argument(
        "output",
        nargs="?",
        default="muos-screenshot.png",
        help="local output path (default: muos-screenshot.png)",
    )

    run = sub.add_parser("run", parents=[common_sub], help="run a JSON scenario file")
    run.add_argument("scenario", help="path to scenario JSON")
    run_fmt = run.add_mutually_exclusive_group()
    run_fmt.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="print the full report as JSON",
    )
    run_fmt.add_argument(
        "--format",
        choices=("text", "json"),
        default=None,
        dest="fmt",
        help="output format (json is equivalent to --json)",
    )
    usb = sub.add_parser("usb-snapshot", parents=[common_sub], help="read USB sysfs state")
    usb.add_argument("--target", required=True, help="expected USB VID:PID, four hex digits each")
    usb.add_argument("--phase", required=True, choices=("before", "connected", "after"))
    return parser


def _fail(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return EXIT_USAGE


def _resolve_profile(value: str) -> DeviceProfile:
    if value.endswith(".json") or "/" in value:
        return load_profile_file(value)
    return get_profile(value)


def _client_from_args(args: argparse.Namespace) -> SafeSSHClient:
    if not args.host:
        raise ValueError("--host is required")
    return SafeSSHClient(
        host=args.host,
        user=args.user,
        port=args.port,
        identity=args.key,
        connect_timeout=min(args.timeout, 30),
        command_timeout=args.timeout,
    )


def _read_remote_text(client: SafeSSHClient, path: str) -> str | None:
    """Read one remote file; ``None`` when absent, SSHError on transport loss."""
    result = client.run(["cat", path])
    if result.exit_code in (124, 255):
        raise SSHError(f"transport failure reading {path} (exit {result.exit_code})")
    if result.ok:
        return (result.stdout or "").strip()
    return None


def _check_profile_firmware_compat(
    client: SafeSSHClient, profile: DeviceProfile, version: str | None = None
) -> str | None:
    """Return a mismatch message when the profile A/B mapping disagrees with muOS."""
    a_specs = profile.buttons.get("A")
    b_specs = profile.buttons.get("B")
    a_code = a_specs[0].code if a_specs else None
    b_code = b_specs[0].code if b_specs else None
    alias = {"BTN_A": "BTN_SOUTH", "BTN_B": "BTN_EAST"}
    a_norm = alias.get(a_code, a_code) if a_code else None
    b_norm = alias.get(b_code, b_code) if b_code else None
    legacy = (a_norm, b_norm) == ("BTN_EAST", "BTN_SOUTH")
    supernova = (a_norm, b_norm) == ("BTN_SOUTH", "BTN_EAST")
    if version is None:
        version = _read_remote_text(client, "/opt/muos/config/system/version")
    if not version:
        return None
    match = _VERSION_PREFIX_RE.match(version)
    if not match:
        return None
    prefix = int(match.group(1))
    is_rg40xx_h = profile.name.lower().startswith("rg40xx-h")
    if prefix >= 2612 and legacy:
        if is_rg40xx_h:
            return (
                f"device reports muOS {version} (prefix {prefix}); "
                "A/B mapping: --profile rg40xx-h-supernova-2612 "
                "(or pass --skip-version-check to override)"
            )
        return (
            f"device reports muOS {version} (prefix {prefix}); "
            "use a custom profile with A=BTN_SOUTH, B=BTN_EAST "
            "(or pass --skip-version-check to override)"
        )
    if prefix in (2601, 2606) and supernova:

        if is_rg40xx_h:
            return (
                f"device reports muOS {version} (prefix {prefix}); "
                "legacy A/B mapping: --profile rg40xx-h-andromeda-2606 "
                "or --profile rg40xx-h (pass --skip-version-check to override)"
            )
        return (
            f"device reports muOS {version} (prefix {prefix}); "
            "legacy A/B mapping: use a custom profile with A=BTN_EAST, B=BTN_SOUTH "
            "(or pass --skip-version-check to override)"
        )
    return None


def _guard_firmware_compat(client: SafeSSHClient, profile: DeviceProfile) -> int | None:
    """Check firmware compat; returns EXIT_FAILURE on mismatch, None to proceed."""
    version = _read_remote_text(client, "/opt/muos/config/system/version")
    if not version:
        print("warning: muOS version unknown; A/B mapping check skipped", file=sys.stderr)
        return None
    match = _VERSION_PREFIX_RE.match(version)
    if not match:
        print("warning: muOS version unknown; A/B mapping check skipped", file=sys.stderr)
        return None
    mismatch = _check_profile_firmware_compat(client, profile, version=version)
    if mismatch:
        print(f"error: {mismatch}", file=sys.stderr)
        return EXIT_FAILURE
    return None


def _parse_fb0_holders(stdout: str) -> dict[str, str]:
    """Parse ``pid:comm`` lines into a pid -> comm mapping (pid-keyed)."""
    holders: dict[str, str] = {}
    for line in stdout.splitlines():
        pid, sep, comm = line.partition(":")
        if sep and pid.isdigit():
            holders.setdefault(pid, comm or "?")
    return holders


# -- subcommand implementations -------------------------------------------------


def cmd_profiles(args: argparse.Namespace) -> int:
    as_json = bool(getattr(args, "as_json", False) or getattr(args, "fmt", None) == "json")
    if as_json:
        payload = [
            {
                "name": profile.name,
                "input_device": profile.input_device,
                "resolution": list(profile.resolution),
                "screen_cmd": profile.screen_cmd,
                "buttons": sorted(profile.buttons.keys()),
            }
            for profile in list_profiles().values()
        ]
        print(json.dumps(payload, indent=2))
        return EXIT_OK
    for profile in list_profiles().values():
        print(profile.describe())
        rendered = ", ".join(
            f"{name}={specs[0].describe()}"
            for name, specs in sorted(profile.buttons.items())
        )
        print(f"  buttons: {rendered}")
    return EXIT_OK


def cmd_doctor(args: argparse.Namespace) -> int:
    try:
        profile = _resolve_profile(args.profile)
        client = _client_from_args(args)
    except (KeyError, ValueError, OSError, json.JSONDecodeError) as exc:
        return _fail(str(exc))

    checks: list[tuple[str, str | list[str]]] = [
        ("ssh reachability (uname)", "uname -a"),
        ("evemu-event present", "command -v evemu-event"),
        (
            f"input node {profile.input_device}",
            ["test", "-e", profile.input_device],
        ),
        (
            f"screen.sh executable ({profile.screen_cmd})",
            ["test", "-x", profile.screen_cmd],
        ),
        ("os-release present", ["test", "-e", "/etc/os-release"]),
    ]

    failures = 0
    try:
        for position, (label, remote_cmd) in enumerate(checks):
            result = client.run(remote_cmd)
            if result.ok:
                print(f"[ ok ] {label}")
            else:
                failures += 1
                print(f"[FAIL] {label} (exit {result.exit_code}: {result.tail(200)})")
                if position == 0:
                    print("doctor: device unreachable; skipping remaining checks")
                    print(f"doctor: {failures} check(s) failed")
                    return EXIT_FAILURE

        version = _read_remote_text(client, "/opt/muos/config/system/version")
        board = _read_remote_text(client, "/opt/muos/device/config/board/name")
        if version:
            print(f"[ ok ] muOS version: {version}")
        if board:
            print(f"[ ok ] board: {board}")
        if getattr(args, "skip_version_check", False):
            print("[WARN] version/profile check skipped (--skip-version-check)")
        else:
            mismatch = _check_profile_firmware_compat(client, profile, version=version or "")
            if mismatch:
                failures += 1
                print(f"[FAIL] {mismatch}")

        fb = client.run(_FB0_HOLDERS_SH)
        if fb.exit_code in (124, 255):
            print(f"[WARN] /dev/fb0 holder probe unavailable (exit {fb.exit_code})")
        else:
            holders = _parse_fb0_holders(fb.stdout or "")
            comms = {comm for comm in holders.values()}
            pid_list = ", ".join(f"{pid} ({holders[pid]})" for pid in sorted(holders))
            frontend = any(
                comm.startswith("mux") and comm != "muxmessage" for comm in comms
            )
            if "muxmessage" in comms and frontend:
                failures += 1
                print(f"[FAIL] muxmessage holds /dev/fb0 alongside mux frontend: {pid_list}")
            elif len(holders) > 1:
                print(f"[WARN] /dev/fb0 held by multiple processes: {pid_list}")
            else:
                print(f"[ ok ] /dev/fb0 holders: {pid_list or 'none'}")

        idle = client.run(_IDLE_BLANK_SH)
        if idle.exit_code in (124, 255):
            print(f"[WARN] idle/blank probe unavailable (exit {idle.exit_code})")
        elif idle.ok:
            print("[WARN] device idle or screen blank (/run/muos/idle_state=1 or /tmp/mux_blank)")
        else:
            print("[ ok ] device not idle/blank")
    except SSHError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAILURE

    if failures:
        print(f"doctor: {failures} check(s) failed")
        return EXIT_FAILURE
    print(f"doctor: all checks passed for profile {profile.name}")
    return EXIT_OK


def cmd_press(args: argparse.Namespace) -> int:
    try:
        profile = _resolve_profile(args.profile)
        profile.resolve_button(args.button)
        client = _client_from_args(args)
        if not getattr(args, "skip_version_check", False):
            rc = _guard_firmware_compat(client, profile)
            if rc is not None:
                return rc
        result = client.send_evemu_sequence(profile, [args.button])
    except (KeyError, ValueError, OSError, json.JSONDecodeError) as exc:
        return _fail(str(exc))
    except SSHError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAILURE
    if result.ok:
        print(f"pressed {args.button.upper()} on {profile.name}")
        return EXIT_OK
    print(f"press failed (exit {result.exit_code}): {result.tail()}", file=sys.stderr)
    return EXIT_FAILURE


def cmd_combo(args: argparse.Namespace) -> int:
    try:
        profile = _resolve_profile(args.profile)
        [profile.resolve_button(b) for b in args.buttons]
        client = _client_from_args(args)
        if not getattr(args, "skip_version_check", False):
            rc = _guard_firmware_compat(client, profile)
            if rc is not None:
                return rc
        result = client.send_evemu_sequence(profile, [args.buttons])
    except (KeyError, ValueError, OSError, json.JSONDecodeError) as exc:
        return _fail(str(exc))
    except SSHError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAILURE
    if result.ok:
        names = "+".join(button.upper() for button in args.buttons)
        print(f"combo {names} sent to {profile.name}")
        return EXIT_OK
    print(f"combo failed (exit {result.exit_code}): {result.tail()}", file=sys.stderr)
    return EXIT_FAILURE


def cmd_screenshot(args: argparse.Namespace) -> int:
    try:
        profile = _resolve_profile(args.profile)
        client = _client_from_args(args)
        path = client.capture_screenshot(profile, args.output)
    except (KeyError, ValueError, OSError, json.JSONDecodeError) as exc:
        return _fail(str(exc))
    except SSHError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_FAILURE
    print(f"screenshot saved: {path}")
    return EXIT_OK


def cmd_run(args: argparse.Namespace) -> int:
    try:
        profile = _resolve_profile(args.profile)
        client = _client_from_args(args)
        scenario = load_scenario(args.scenario)
    except (KeyError, ValueError, OSError, json.JSONDecodeError) as exc:
        return _fail(str(exc))

    if not getattr(args, "skip_version_check", False):
        try:
            rc = _guard_firmware_compat(client, profile)
            if rc is not None:
                return rc
        except SSHError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return EXIT_FAILURE

    output_dir = Path(scenario["output_dir"]) if scenario.get("output_dir") else None
    runner = ScenarioRunner(client, profile, output_dir=output_dir)
    try:
        report = runner.run_scenario(scenario)
    finally:
        if output_dir is not None:
            runner.cleanup()

    as_json = bool(getattr(args, "as_json", False) or getattr(args, "fmt", None) == "json")
    if as_json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(
            f"scenario {report['name']!r} on {report['host']} "
            f"({report['profile']}), {report['duration_s']}s"
        )
        for step in report["steps"]:
            mark = "ok  " if step["ok"] else "FAIL"
            print(f"  [{mark}] #{step['index']} {step['type']}: {step['detail']}")
        print("RESULT:", "PASSED" if report["passed"] else "FAILED")
    return EXIT_OK if report["passed"] else EXIT_FAILURE


def cmd_usb_snapshot(args: argparse.Namespace) -> int:
    try:
        report = usb_snapshot(_client_from_args(args), args.target, args.phase)
    except (ValueError, SSHError) as exc:
        return _fail(str(exc))
    print(json.dumps(report, indent=2))
    return EXIT_OK if report["status"] in ("present", "not_enumerated") else EXIT_FAILURE


_HANDLERS = {
    "usb-snapshot": cmd_usb_snapshot,
    "profiles": cmd_profiles,
    "doctor": cmd_doctor,
    "preflight": cmd_doctor,
    "press": cmd_press,
    "combo": cmd_combo,
    "screenshot": cmd_screenshot,
    "run": cmd_run,
}


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return _HANDLERS[args.command](args)
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return EXIT_FAILURE
    except SSHError as exc:
        return _fail(str(exc))


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
