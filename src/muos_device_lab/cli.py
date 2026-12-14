"""muos-device-lab CLI: remote E2E QA for muOS Linux handhelds.

Stdlib-only transport (system ssh/scp + evemu-event on the device).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from .profiles import DeviceProfile, get_profile, list_profiles, load_profile_file
from .runner import ScenarioRunner, load_scenario
from .ssh import SafeSSHClient, SSHError

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_USAGE = 2


def _common_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument(
        "--host",
        default=os.environ.get("MUOS_LAB_HOST"),
        help="device hostname or IP (or set MUOS_LAB_HOST)",
    )
    parser.add_argument("--user", default="root", help="SSH user (default: root)")
    parser.add_argument("--port", type=int, default=22, help="SSH port (default: 22)")
    parser.add_argument("--key", help="path to SSH private key (optional)")
    parser.add_argument(
        "--profile",
        default="rg40xx-h",
        help="device profile name or path to a custom JSON profile (default: rg40xx-h)",
    )
    parser.add_argument(
        "--timeout", type=int, default=30, help="per-command timeout in seconds"
    )
    return parser


def build_parser() -> argparse.ArgumentParser:
    common = _common_parser()
    parser = argparse.ArgumentParser(
        prog="muos-device-lab",
        description=(
            "Remote E2E QA harness for muOS Linux handhelds "
            "(SSH + evemu-event + screen.sh)."
        ),
        parents=[common],
    )
    sub = parser.add_subparsers(dest="command", required=True)

    prof_cmd = sub.add_parser("profiles", parents=[common], help="list built-in device profiles")
    prof_cmd.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="print built-in profiles as JSON",
    )
    sub.add_parser(
        "doctor",
        parents=[common],
        help="check SSH reachability and device prerequisites",
    )

    press = sub.add_parser("press", parents=[common], help="press one logical button")
    press.add_argument("button", help="logical button name, e.g. A, UP, START")

    combo = sub.add_parser(
        "combo", parents=[common], help="press buttons simultaneously"
    )
    combo.add_argument("buttons", nargs="+", help="logical button names")

    shot = sub.add_parser("screenshot", parents=[common], help="grab a screenshot")
    shot.add_argument(
        "output",
        nargs="?",
        default="muos-screenshot.png",
        help="local output path (default: muos-screenshot.png)",
    )

    run = sub.add_parser("run", parents=[common], help="run a JSON scenario file")
    run.add_argument("scenario", help="path to scenario JSON")
    run.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="print the full report as JSON",
    )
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


# -- subcommand implementations -------------------------------------------------


def cmd_profiles(args: argparse.Namespace) -> int:
    if getattr(args, "as_json", False):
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
    except (KeyError, ValueError) as exc:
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
    for label, remote_cmd in checks:
        result = client.run(remote_cmd)
        if result.ok:
            print(f"[ ok ] {label}")
        else:
            failures += 1
            print(f"[FAIL] {label} (exit {result.exit_code}: {result.tail(200)})")

    if failures:
        print(f"doctor: {failures} check(s) failed")
        return EXIT_FAILURE
    print(f"doctor: all checks passed for profile {profile.name}")
    return EXIT_OK


def cmd_press(args: argparse.Namespace) -> int:
    try:
        profile = _resolve_profile(args.profile)
        client = _client_from_args(args)
        result = client.send_evemu_sequence(profile, [args.button])
    except (KeyError, ValueError, SSHError) as exc:
        return _fail(str(exc))
    if result.ok:
        print(f"pressed {args.button.upper()} on {profile.name}")
        return EXIT_OK
    print(f"press failed (exit {result.exit_code}): {result.tail()}", file=sys.stderr)
    return EXIT_FAILURE


def cmd_combo(args: argparse.Namespace) -> int:
    try:
        profile = _resolve_profile(args.profile)
        client = _client_from_args(args)
        result = client.send_evemu_sequence(profile, [args.buttons])
    except (KeyError, ValueError, SSHError) as exc:
        return _fail(str(exc))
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
    except (KeyError, ValueError, SSHError) as exc:
        return _fail(str(exc))
    print(f"screenshot saved: {path}")
    return EXIT_OK


def cmd_run(args: argparse.Namespace) -> int:
    try:
        profile = _resolve_profile(args.profile)
        client = _client_from_args(args)
        scenario = load_scenario(args.scenario)
    except (KeyError, ValueError, OSError, json.JSONDecodeError) as exc:
        return _fail(str(exc))

    output_dir = Path(scenario["output_dir"]) if scenario.get("output_dir") else None
    runner = ScenarioRunner(client, profile, output_dir=output_dir)
    report = runner.run_scenario(scenario)

    if args.as_json:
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


_HANDLERS = {
    "profiles": cmd_profiles,
    "doctor": cmd_doctor,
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
