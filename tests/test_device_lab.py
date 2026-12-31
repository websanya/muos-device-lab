from __future__ import annotations

import argparse
import json
import os
import struct
import subprocess
import zlib
from pathlib import Path
from typing import Any

import pytest

from muos_device_lab import (
    CompletedResult,
    SafeSSHClient,
    ScenarioRunner,
    SSHError,
    check_png_nonblank,
    cli,
    get_profile,
    list_profiles,
    parse_button_spec,
)
from muos_device_lab.cli import main


def _make_png(width: int, height: int, rows: list[bytes]) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    raw = b"".join(b"\x00" + row for row in rows)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def _solid_png() -> bytes:
    row = bytes([12, 34, 56] * 4)
    return _make_png(4, 4, [row] * 4)


def _varied_png() -> bytes:
    row_a = bytes([12, 34, 56, 200, 10, 20, 12, 34, 56, 200, 10, 20])
    row_b = bytes([99, 88, 77, 10, 200, 30, 99, 88, 77, 10, 200, 30])
    return _make_png(4, 4, [row_a, row_b, row_a, row_b])


class _FakeClock:
    """Deterministic monotonic() replacement; advances by step on each call."""

    def __init__(self, step: float = 0.1) -> None:
        self.now = 0.0
        self.step = step

    def monotonic(self) -> float:
        value = self.now
        self.now += self.step
        return value


def _patch_clock(monkeypatch: pytest.MonkeyPatch, step: float = 0.1) -> _FakeClock:
    clock = _FakeClock(step)
    monkeypatch.setattr("muos_device_lab.runner.time.monotonic", clock.monotonic)
    monkeypatch.setattr("muos_device_lab.runner.time.sleep", lambda _: None)
    return clock


class FakeSSHClient(SafeSSHClient):
    def __init__(
        self,
        png_bytes: bytes | None = None,
        cmd_exit: int = 0,
        cmd_stdout: str = "123\n",
    ) -> None:
        super().__init__(host="192.0.2.10", user="root")
        self.calls: list[list[str]] = []
        self.png_bytes = png_bytes if png_bytes is not None else _varied_png()
        self.cmd_exit = cmd_exit
        self.cmd_stdout = cmd_stdout

    def run(self, cmd: Any, timeout: int | None = None) -> CompletedResult:
        self.calls.append([str(cmd)])
        return CompletedResult(exit_code=self.cmd_exit, stdout=self.cmd_stdout, stderr="")

    def send_evemu_sequence(
        self,
        profile: Any,
        events: Any,
        hold_delay: float = 0.05,
        inter_delay: float = 0.05,
        timeout: int | None = None,
    ) -> CompletedResult:
        self.calls.append(["evemu", profile.name, str(list(events))])
        return CompletedResult(exit_code=0, stdout="", stderr="")

    def capture_screenshot(
        self, profile: Any, local_path: str | Path, timeout: int | None = None
    ) -> Path:
        out = Path(local_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(self.png_bytes)
        self.calls.append(["screenshot", str(out)])
        return out


class _SeqClient(SafeSSHClient):
    """Returns a scripted sequence of results, then exit 1 forever."""

    def __init__(self, results: list[CompletedResult]) -> None:
        super().__init__(host="192.0.2.10")
        self.results = list(results)
        self.calls: list[Any] = []
        self.evemu_calls: list[Any] = []

    def run(self, cmd: Any, timeout: int | None = None) -> CompletedResult:
        self.calls.append(cmd)
        if self.results:
            return self.results.pop(0)
        return CompletedResult(1, "", "")

    def send_evemu_sequence(self, profile: Any, events: Any, **kwargs: Any) -> CompletedResult:
        self.evemu_calls.append(events)
        return CompletedResult(0, "", "")


class _DoctorClient(FakeSSHClient):
    def __init__(
        self,
        *,
        uname_ok: bool = True,
        version: str = "2606.0",
        board: str = "rg40xx-h",
        fb0_stdout: str = "123:muxlaunch\n",
        idle_exit: int = 1,
    ) -> None:
        super().__init__()
        self.uname_ok = uname_ok
        self.version = version
        self.board = board
        self.fb0_stdout = fb0_stdout
        self.idle_exit = idle_exit

    def run(self, cmd: Any, timeout: int | None = None) -> CompletedResult:
        self.calls.append(cmd)
        line = str(cmd)
        if line.startswith("for fd in"):
            return CompletedResult(0, self.fb0_stdout, "")
        if line.startswith("if [ -e /tmp/mux_blank ]"):
            return CompletedResult(self.idle_exit, "", "")
        if isinstance(cmd, list) and cmd[:2] == ["cat", "/opt/muos/config/system/version"]:
            return CompletedResult(0, self.version + "\n", "")
        if isinstance(cmd, list) and cmd[:2] == ["cat", "/opt/muos/device/config/board/name"]:
            return CompletedResult(0, self.board + "\n", "")
        if line == "uname -a":
            return CompletedResult(0 if self.uname_ok else 1, "Linux muos", "")
        return CompletedResult(0, "", "")


def _run_doctor(
    monkeypatch: pytest.MonkeyPatch, client: _DoctorClient, profile_name: str
) -> int:
    monkeypatch.setattr(cli, "_client_from_args", lambda args: client)
    return cli.cmd_doctor(argparse.Namespace(profile=profile_name))


def test_builtin_profiles_and_button_specs() -> None:
    names = list_profiles()
    assert "rg40xx-h" in names
    assert "rg35xx-plus" in names

    prof = get_profile("rg40xx-h")
    assert prof.input_device == "/dev/muinput/h700-source"
    assert prof.resolution == (640, 480)
    assert prof.resolve_button("A")[0].code == "BTN_EAST"
    assert prof.resolve_button("RIGHT")[0].ev_type == "EV_ABS"

    parsed3 = parse_button_spec("EV_ABS:ABS_HAT0X:-1")
    assert len(parsed3) == 2
    assert parsed3[0].value == -1 and parsed3[1].value == 0

    parsed2 = parse_button_spec("ABS_HAT0Y:-1")
    assert len(parsed2) == 2
    assert parsed2[0].code == "ABS_HAT0Y" and parsed2[0].value == -1


def test_png_nonblank_checker(tmp_path: Path) -> None:
    solid = tmp_path / "solid.png"
    varied = tmp_path / "varied.png"
    bad = tmp_path / "bad.png"
    solid.write_bytes(_solid_png())
    varied.write_bytes(_varied_png())
    bad.write_bytes(b"not a png")

    assert check_png_nonblank(varied)[0] is True
    assert check_png_nonblank(solid)[0] is False
    assert check_png_nonblank(bad)[0] is False


def test_stdlib_png_unfilter_average_and_paeth(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import struct
    import zlib

    import muos_device_lab.runner as runner_mod

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    monkeypatch.setattr(runner_mod, "Image", None)
    for ftype in (3, 4):
        raw = bytes([ftype, 10, 20, 30, 40, 50, 60, ftype, 5, 6, 7, 8, 9, 10])
        ihdr = struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0)
        png = (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(raw))
            + chunk(b"IEND", b"")
        )
        path = tmp_path / f"filter_{ftype}.png"
        path.write_bytes(png)
        ok, detail = check_png_nonblank(path)
        assert ok is True, f"filter {ftype} failed: {detail}"


def test_scenario_runner_end_to_end(tmp_path: Path) -> None:
    client = FakeSSHClient()
    profile = get_profile("rg40xx-h")
    runner = ScenarioRunner(client, profile, output_dir=tmp_path)
    scenario = {
        "name": "smoke",
        "steps": [
            {"type": "press", "button": "A"},
            {"type": "combo", "buttons": ["MENU", "START"]},
            {"type": "sleep", "seconds": 0.0},
            {"type": "screenshot", "as": "shot"},
            {"type": "assert_nonblank", "screenshot": "shot"},
            {"type": "assert_cmd", "cmd": ["pgrep", "-x", "retroarch"]},
        ],
    }
    report = runner.run_scenario(scenario)
    assert report["passed"] is True
    assert len(report["steps"]) == 6
    assert (tmp_path / "shot.png").is_file()


def test_scenario_runner_blocks_traversal_and_blank_png(tmp_path: Path) -> None:
    client = FakeSSHClient(png_bytes=_solid_png())
    profile = get_profile("rg40xx-h")
    runner = ScenarioRunner(client, profile, output_dir=tmp_path)

    bad_name = runner.run_scenario(
        {"name": "traversal", "steps": [{"type": "screenshot", "as": "../../escape"}]}
    )
    assert bad_name["passed"] is False

    blank_report = runner.run_scenario(
        {
            "name": "blank-fail",
            "steps": [
                {"type": "screenshot"},
                {"type": "assert_nonblank", "screenshot": "shot-000"},
            ],
        }
    )
    assert blank_report["passed"] is False
    assert blank_report["steps"][1]["ok"] is False


def test_assert_cmd_defaults_to_exit_code_zero(tmp_path: Path) -> None:
    client = FakeSSHClient(cmd_exit=255)
    runner = ScenarioRunner(client, get_profile("rg40xx-h"), output_dir=tmp_path)
    report = runner.run_scenario(
        {"name": "ssh-fail", "steps": [{"type": "assert_cmd", "cmd": ["true"]}]}
    )
    assert report["passed"] is False


def test_ssh_rejects_bad_host_user_and_quotes_remote_args(monkeypatch: pytest.MonkeyPatch) -> None:
    for bad_host in ("   ", "-oProxyCommand=id", "192.0.2.1 foo"):
        with pytest.raises(ValueError):
            SafeSSHClient(host=bad_host)
    for bad_user in ("", "-oFoo=bar", "root user"):
        with pytest.raises(ValueError):
            SafeSSHClient(host="192.0.2.50", user=bad_user)

    captured: list[list[str]] = []

    class _CP:
        returncode = 0
        stdout = "ok"
        stderr = ""

    def fake_run(argv: list[str], **kwargs: Any) -> _CP:
        assert kwargs.get("shell") is not True
        captured.append(argv)
        return _CP()

    monkeypatch.setattr("subprocess.run", fake_run)
    client = SafeSSHClient(host="192.0.2.50")
    res = client.run(["echo", "hello; rm -rf /"])
    assert res.ok
    assert "BatchMode=yes" in captured[0]
    assert "--" in captured[0]
    assert "'hello; rm -rf /'" in captured[0][-1]


def test_ssh_decodes_non_utf8_output_safely(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_kwargs: list[dict[str, Any]] = []

    class _CP:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_run(argv: list[str], **kwargs: Any) -> _CP:
        captured_kwargs.append(kwargs)
        raw = b"bad \xff\xfe bytes"
        result = _CP()
        result.stdout = raw.decode(kwargs.get("encoding") or "utf-8", kwargs.get("errors"))
        result.stderr = raw.decode(kwargs.get("encoding") or "utf-8", kwargs.get("errors"))
        return result

    monkeypatch.setattr("subprocess.run", fake_run)
    client = SafeSSHClient(host="192.0.2.50")
    result = client.run("echo hi")
    assert "\ufffd" in result.stdout
    assert "\ufffd" in result.stderr
    assert captured_kwargs[0]["encoding"] == "utf-8"
    assert captured_kwargs[0]["errors"] == "replace"


def test_cli_profiles_json(capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(["profiles", "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert isinstance(data, list)
    assert any(item["name"] == "rg40xx-h" for item in data)


def test_capture_screenshot_cleans_remote_tmp_on_scp_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[list[str]] = []

    class _CP:
        def __init__(self, rc: int) -> None:
            self.returncode = rc
            self.stdout = ""
            self.stderr = "scp boom" if rc else ""

    def fake_run(argv: list[str], **kwargs: Any) -> _CP:
        calls.append(argv)
        if argv[0] == "scp":
            return _CP(1)
        return _CP(0)

    monkeypatch.setattr("subprocess.run", fake_run)
    client = SafeSSHClient(host="192.0.2.50")
    with pytest.raises(SSHError):
        client.capture_screenshot(get_profile("rg40xx-h"), tmp_path / "x.png")
    assert any("rm -f" in c[-1] for c in calls if c[0] == "ssh")


def test_v011_regressions() -> None:
    from muos_device_lab.cli import build_parser

    # Root-level --host before subcommand must not be overwritten by subparser defaults.
    args = build_parser().parse_args(["--host", "192.0.2.99", "press", "A"])
    assert args.host == "192.0.2.99"

    # 3-part EV_KEY spec must emit paired press + release.
    specs = parse_button_spec("EV_KEY:BTN_EAST:1")
    assert len(specs) == 2 and specs[0].value == 1 and specs[1].value == 0

    # Reject non-numeric or out-of-range hold_delay.
    client = SafeSSHClient(host="192.0.2.50")
    with pytest.raises(ValueError):
        client.send_evemu_sequence(get_profile("rg40xx-h"), ["A"], hold_delay="0; reboot")  # type: ignore[arg-type]


def test_supernova_profile_preserves_legacy_mapping() -> None:
    old = get_profile("rg40xx-h")
    new = get_profile("rg40xx-h-supernova-2612")
    assert (old.resolve_button("A")[0].code, old.resolve_button("B")[0].code) == (
        "BTN_EAST", "BTN_SOUTH"
    )
    assert (new.resolve_button("A")[0].code, new.resolve_button("B")[0].code) == (
        "BTN_SOUTH", "BTN_EAST"
    )
    assert new.resolve_button("UP") == old.resolve_button("UP")


def test_menu_smoke_requires_process_transitions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from muos_device_lab.runner import load_scenario

    _patch_clock(monkeypatch, step=0.5)
    scenario = load_scenario(Path(__file__).parents[1] / "scenarios/menu-smoke.json")

    class MenuClient(FakeSSHClient):
        def __init__(self, transitions: bool) -> None:
            super().__init__(cmd_stdout="AWAKE\n")
            self.process = "muxlaunch"
            self.transitions = transitions

        def run(self, cmd: Any, timeout: int | None = None) -> CompletedResult:
            if isinstance(cmd, list) and cmd[:2] == ["pgrep", "-x"]:
                return CompletedResult(int(cmd[2] != self.process), "", "")
            return super().run(cmd, timeout)

        def send_evemu_sequence(self, profile: Any, events: Any, **kwargs: Any) -> CompletedResult:
            if self.transitions:
                self.process = {"A": "muxplore", "B": "muxlaunch"}.get(events[0], self.process)
            return CompletedResult(0, "", "")

    for transitions in (False, True):
        runner = ScenarioRunner(MenuClient(transitions), get_profile("rg40xx-h-supernova-2612"),
                                output_dir=tmp_path)
        assert runner.run_scenario(scenario)["passed"] is transitions
        runner.cleanup()


@pytest.mark.parametrize("scp_exit", [0, 1])
def test_capture_removes_png_and_state_on_success_and_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, scp_exit: int
) -> None:
    import shlex

    calls: list[list[str]] = []

    class CP:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_run(argv: list[str], **kwargs: Any) -> CP:
        calls.append(argv)
        result = CP()
        result.returncode = scp_exit if argv[0] == "scp" else 0
        return result

    monkeypatch.setattr("subprocess.run", fake_run)
    client = SafeSSHClient(host="192.0.2.50")
    if scp_exit:
        with pytest.raises(SSHError):
            client.capture_screenshot(get_profile("rg40xx-h"), tmp_path / "x.png")
    else:
        client.capture_screenshot(get_profile("rg40xx-h"), tmp_path / "x.png")
    cleanup = shlex.split(calls[-1][-1])
    assert cleanup[:2] == ["rm", "-f"]
    assert cleanup[2].startswith("/tmp/muos-device-lab-") and cleanup[2].endswith(".png")
    assert cleanup[3] == cleanup[2] + ".state"


def test_assert_cmd_stdout_limit_is_bounded_and_reports_truncation(tmp_path: Path) -> None:
    client = FakeSSHClient(cmd_stdout="0123456789")
    runner = ScenarioRunner(client, get_profile("rg40xx-h"), output_dir=tmp_path)
    for value in (True, "4", 0, 16385):
        report = runner.run_scenario({"steps": [{"type": "assert_cmd", "cmd": ["true"],
                                                 "stdout_limit": value}]})
        assert not report["passed"]
    assert client.calls == []
    report = runner.run_scenario({"steps": [{"type": "assert_cmd", "cmd": ["true"],
                                             "stdout_limit": 4}]})
    assert report["steps"][0]["stdout_tail"] == "6789"
    assert report["steps"][0]["stdout_truncated"] is True
    runner.cleanup()


def test_evemu_sequence_generates_exact_remote_command(monkeypatch: pytest.MonkeyPatch) -> None:
    profile = get_profile("rg40xx-h")
    dev = profile.input_device
    client = SafeSSHClient(host="192.0.2.50")
    captured: list[str] = []

    def fake_run(cmd: Any, timeout: int | None = None) -> CompletedResult:
        captured.append(str(cmd))
        return CompletedResult(0, "", "")

    monkeypatch.setattr(client, "run", fake_run)

    client.send_evemu_sequence(profile, ["A"])
    assert captured[-1] == (
        "{ "
        f"evemu-event {dev} --type EV_KEY --code BTN_EAST --value 1 --sync && sleep 0.050; "
        "_rc=$?; _rel=0; "
        f"evemu-event {dev} --type EV_KEY --code BTN_EAST --value 0 --sync || _rel=1; "
        "if [ $_rc -ne 0 ]; then (exit $_rc); elif [ $_rel -ne 0 ]; then (exit 1); fi; }"
    )

    client.send_evemu_sequence(profile, [["MENU", "START"]])
    assert captured[-1] == (
        "{ "
        f"evemu-event {dev} --type EV_KEY --code BTN_MODE --value 1 --sync && "
        f"evemu-event {dev} --type EV_KEY --code BTN_START --value 1 --sync && sleep 0.050; "
        "_rc=$?; _rel=0; "
        f"evemu-event {dev} --type EV_KEY --code BTN_MODE --value 0 --sync || _rel=1; "
        f"evemu-event {dev} --type EV_KEY --code BTN_START --value 0 --sync || _rel=1; "
        "if [ $_rc -ne 0 ]; then (exit $_rc); elif [ $_rel -ne 0 ]; then (exit 1); fi; }"
    )


def test_evemu_release_failure_propagates_exit_code(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    profile = get_profile("rg40xx-h")
    client = SafeSSHClient(host="192.0.2.50")
    captured: list[str] = []

    def fake_run(cmd: Any, timeout: int | None = None) -> CompletedResult:
        captured.append(str(cmd))
        return CompletedResult(0, "", "")

    monkeypatch.setattr(client, "run", fake_run)
    client.send_evemu_sequence(profile, ["A"])
    client.send_evemu_sequence(profile, [["MENU", "START"]])

    bindir = tmp_path / "bin"
    bindir.mkdir()
    stub = bindir / "evemu-event"
    env = dict(os.environ)
    env["PATH"] = f"{bindir}{os.pathsep}{env.get('PATH', '')}"

    # Release (value 0) fails: the chain must exit 1 even though press succeeded.
    stub.write_text(
        "#!/bin/sh\nprev=\"\"\nfor arg in \"$@\"; do\n"
        "  if [ \"$prev\" = \"--value\" ] && [ \"$arg\" = \"0\" ]; then exit 3; fi\n"
        "  prev=\"$arg\"\ndone\nexit 0\n"
    )
    stub.chmod(0o755)
    proc = subprocess.run(["sh", "-c", captured[0]], capture_output=True, text=True, env=env)  # noqa: S603
    assert proc.returncode == 1
    proc = subprocess.run(["sh", "-c", captured[1]], capture_output=True, text=True, env=env)  # noqa: S603
    assert proc.returncode == 1

    # Press (value 1) fails: the press exit code propagates unchanged.
    stub.write_text(
        "#!/bin/sh\nprev=\"\"\nfor arg in \"$@\"; do\n"
        "  if [ \"$prev\" = \"--value\" ] && [ \"$arg\" = \"1\" ]; then exit 3; fi\n"
        "  prev=\"$arg\"\ndone\nexit 0\n"
    )
    proc = subprocess.run(["sh", "-c", captured[0]], capture_output=True, text=True, env=env)  # noqa: S603
    assert proc.returncode == 3


def test_load_scenario_rejects_unknown_step_and_top_level_keys(tmp_path: Path) -> None:
    from muos_device_lab.runner import load_scenario

    bad_step = tmp_path / "bad-step.json"
    bad_step.write_text(
        json.dumps({"steps": [{"type": "assert_cmd", "cmd": ["true"], "stdout_regexp": "x"}]})
    )
    with pytest.raises(ValueError, match="unknown key"):
        load_scenario(bad_step)

    bad_top = tmp_path / "bad-top.json"
    bad_top.write_text(
        json.dumps({"steps": [{"type": "press", "button": "A"}], "extra": 1})
    )
    with pytest.raises(ValueError, match="unknown top-level key"):
        load_scenario(bad_top)


def test_load_scenario_accepts_all_repo_scenarios() -> None:
    from muos_device_lab.runner import load_scenario

    base = Path(__file__).parents[1] / "scenarios"
    for name in (
        "menu-smoke.json",
        "explore-navigation.json",
        "retroarch-launch-exit.json",
        "volume-observe.json",
    ):
        scenario = load_scenario(base / name)
        assert scenario["steps"]


def test_wait_for_succeeds_on_second_poll(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _patch_clock(monkeypatch, step=0.3)
    client = _SeqClient([CompletedResult(1, "", ""), CompletedResult(0, "42\n", "")])
    runner = ScenarioRunner(client, get_profile("rg40xx-h"), output_dir=tmp_path)
    report = runner.run_scenario(
        {"steps": [{"type": "wait_for", "cmd": ["pgrep", "-x", "x"], "interval": 0.05}]}
    )
    assert report["passed"] is True
    step = report["steps"][0]
    assert step["attempts"] == 2
    assert step["stdout_tail"] == "42\n"


def test_wait_for_times_out_cleanly(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _patch_clock(monkeypatch, step=0.2)
    client = _SeqClient([CompletedResult(1, "still down\n", "")] * 30)
    runner = ScenarioRunner(client, get_profile("rg40xx-h"), output_dir=tmp_path)
    report = runner.run_scenario(
        {
            "steps": [
                {
                    "type": "wait_for",
                    "cmd": ["pgrep", "-x", "x"],
                    "timeout": 0.5,
                    "interval": 0.05,
                }
            ]
        }
    )
    assert report["passed"] is False
    step = report["steps"][0]
    assert step["ok"] is False
    assert step["attempts"] >= 2
    assert "timed out after 0.5s" in step["detail"]


def test_wait_for_rejects_invalid_timeout_and_interval(tmp_path: Path) -> None:
    client = _SeqClient([])
    runner = ScenarioRunner(client, get_profile("rg40xx-h"), output_dir=tmp_path)
    cases = (
        ({"type": "wait_for", "cmd": ["true"], "timeout": "abc"}, "invalid 'timeout'"),
        ({"type": "wait_for", "cmd": ["true"], "timeout": 0.05}, "timeout must be a number"),
        ({"type": "wait_for", "cmd": ["true"], "interval": "x"}, "invalid 'interval'"),
        ({"type": "wait_for", "cmd": ["true"], "interval": 20}, "interval must be a number"),
    )
    for step, fragment in cases:
        report = runner.run_scenario({"steps": [step]})
        assert report["passed"] is False
        assert fragment in report["steps"][0]["detail"]


def test_ensure_awake_sends_no_press_when_awake(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _patch_clock(monkeypatch)
    client = _SeqClient([CompletedResult(0, "AWAKE\n", "")])
    runner = ScenarioRunner(client, get_profile("rg40xx-h"), output_dir=tmp_path)
    report = runner.run_scenario({"steps": [{"type": "ensure_awake"}]})
    assert report["passed"] is True
    step = report["steps"][0]
    assert step["woke"] is False
    assert step["attempts"] == 1
    assert client.evemu_calls == []


def test_ensure_awake_presses_once_and_polls_until_awake(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _patch_clock(monkeypatch, step=0.1)
    client = _SeqClient([CompletedResult(0, "BLANK\n", ""), CompletedResult(0, "AWAKE\n", "")])
    runner = ScenarioRunner(client, get_profile("rg40xx-h"), output_dir=tmp_path)
    report = runner.run_scenario({"steps": [{"type": "ensure_awake"}]})
    assert report["passed"] is True
    step = report["steps"][0]
    assert step["woke"] is True
    assert step["attempts"] == 2
    assert client.evemu_calls == [["B"]]


def test_ensure_awake_fails_when_stuck_idle(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _patch_clock(monkeypatch, step=0.2)
    client = _SeqClient([CompletedResult(0, "BLANK\n", "")] * 30)
    runner = ScenarioRunner(client, get_profile("rg40xx-h"), output_dir=tmp_path)
    report = runner.run_scenario(
        {"steps": [{"type": "ensure_awake", "timeout": 0.5}]}
    )
    assert report["passed"] is False
    step = report["steps"][0]
    assert step["woke"] is False
    assert "still idle/blank after 0.5s" in step["detail"]
    assert client.evemu_calls == [["B"]]


def test_runner_resets_shots_keeps_caller_workdir_and_reports_output_paths(
    tmp_path: Path,
) -> None:
    client = FakeSSHClient()
    workdir = tmp_path / "wd"
    out = tmp_path / "out"
    runner = ScenarioRunner(client, get_profile("rg40xx-h"), workdir=workdir, output_dir=out)

    first = runner.run_scenario(
        {
            "name": "first",
            "steps": [
                {"type": "screenshot", "as": "a"},
                {"type": "assert_nonblank", "screenshot": "a"},
            ],
        }
    )
    assert first["passed"] is True
    assert first["steps"][0]["path"] == str(out / "a.png")
    assert first["steps"][0]["saved_to"] == str(out / "a.png")

    second = runner.run_scenario(
        {"name": "second", "steps": [{"type": "assert_nonblank", "screenshot": "a"}]}
    )
    assert second["passed"] is False
    assert "no screenshot named" in second["steps"][0]["detail"]

    runner.cleanup()
    assert workdir.exists()

    owned = ScenarioRunner(FakeSSHClient(), get_profile("rg40xx-h"))
    owned_dir = owned.workdir
    owned.run_scenario({"name": "owned", "steps": [{"type": "sleep", "seconds": 0.0}]})
    owned.cleanup()
    assert not owned_dir.exists()


def test_doctor_missing_profile_file_fails_cleanly(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(["doctor", "--host", "192.0.2.50", "--profile", str(tmp_path / "missing.json")])
    assert rc in (cli.EXIT_FAILURE, cli.EXIT_USAGE)
    err = capsys.readouterr().err
    assert "Traceback" not in err
    assert err.startswith("error:")


def test_doctor_stops_early_when_uname_fails(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    client = _DoctorClient(uname_ok=False)
    rc = _run_doctor(monkeypatch, client, "rg40xx-h")
    out = capsys.readouterr().out
    assert rc == cli.EXIT_FAILURE
    assert client.calls == ["uname -a"]
    assert "skipping remaining checks" in out


def test_doctor_profile_version_mismatch_fails(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    client = _DoctorClient(version="2612.0")
    assert _run_doctor(monkeypatch, client, "rg40xx-h") == cli.EXIT_FAILURE
    assert "rg40xx-h-supernova-2612" in capsys.readouterr().out

    client = _DoctorClient(version="2606.0")
    assert _run_doctor(monkeypatch, client, "rg40xx-h-supernova-2612") == cli.EXIT_FAILURE
    assert "legacy A/B mapping" in capsys.readouterr().out


def test_doctor_passes_for_matching_supernova(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    client = _DoctorClient(version="2612.0")
    assert _run_doctor(monkeypatch, client, "rg40xx-h-supernova-2612") == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "all checks passed" in out


def test_doctor_fb0_holder_and_idle_checks(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    both = _DoctorClient(fb0_stdout="10:muxmessage\n20:muxlaunch\n")
    assert _run_doctor(monkeypatch, both, "rg40xx-h") == cli.EXIT_FAILURE
    assert "muxmessage holds /dev/fb0" in capsys.readouterr().out

    warn = _DoctorClient(fb0_stdout="10:muxlaunch\n20:muxplore\n")
    assert _run_doctor(monkeypatch, warn, "rg40xx-h") == cli.EXIT_OK
    assert "held by multiple processes" in capsys.readouterr().out

    idle = _DoctorClient(idle_exit=0)
    assert _run_doctor(monkeypatch, idle, "rg40xx-h") == cli.EXIT_OK
    assert "device idle or screen blank" in capsys.readouterr().out


def test_volume_observation_continues_after_missing_mixer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from muos_device_lab.runner import load_scenario

    monkeypatch.setattr("muos_device_lab.runner.time.sleep", lambda _: None)
    scenario = load_scenario(Path(__file__).parents[1] / "scenarios/volume-observe.json")

    class MissingMixer(FakeSSHClient):
        def run(self, cmd: Any, timeout: int | None = None) -> CompletedResult:
            self.calls.append(cmd)
            if cmd[0] == "amixer":
                return CompletedResult(127, "", "amixer unavailable")
            return CompletedResult(0, "card data", "")

    client = MissingMixer()
    runner = ScenarioRunner(client, get_profile("rg40xx-h"), output_dir=tmp_path)
    report = runner.run_scenario(scenario)
    assert report["passed"] is False
    assert report["steps"][0]["stdout_tail"] == "card data"
    assert report["steps"][-1]["exit_code"] == 127
    assert client.calls.count(["amixer", "-c", "audiocodec", "scontents"]) == 3
    runner.cleanup()


def test_usb_snapshot_distinguishes_target_and_unavailable_source() -> None:
    from muos_device_lab.usb import usb_snapshot

    class USBClient(FakeSSHClient):
        def __init__(self, output: str, code: int = 0) -> None:
            super().__init__()
            self.output = output
            self.code = code

        def run(self, cmd: Any, timeout: int | None = None) -> CompletedResult:
            assert "serial" not in cmd
            return CompletedResult(self.code, self.output, "")

    hub = "SOURCE\tavailable\nDEVICE\tusb1\t1d6b\t0002\t09\t480\nROLE\tcontroller\thost\n"
    target = "DEVICE\t1-1\t1234\tabcd\t00\t12\n"
    assert usb_snapshot(USBClient(hub), "1234:abcd", "before")["status"] == "not_enumerated"
    connected = usb_snapshot(USBClient(hub + target), "1234:abcd", "connected")
    assert connected["status"] == "present"
    assert connected["roles"][0]["state"] == "host"
    partial = usb_snapshot(USBClient(hub + target + "ERROR\tudc-unreadable\n"),
                           "1234:abcd", "connected")
    assert partial["status"] == "present" and partial["udc_status"] == "read_error"
    assert usb_snapshot(USBClient(hub + "ERROR\tdevice-unreadable\n"),
                        "1234:abcd", "connected")["status"] == "source_unavailable"
    assert usb_snapshot(USBClient("SOURCE\tavailable\n"), "1234:abcd", "before")["status"] == "no_active_host_bus"
    assert usb_snapshot(USBClient("SOURCE\tunavailable\n"), "1234:abcd", "before")["status"] == "source_unavailable"
    assert usb_snapshot(USBClient(hub, 255), "1234:abcd", "after")["status"] == "transport_error"
    assert usb_snapshot(USBClient(hub + "DEVICE\tserial-secret\t1234\tabcd\t00\t12\n"),
                        "1234:abcd", "connected")["status"] == "source_unavailable"
    with pytest.raises(ValueError):
        usb_snapshot(USBClient(hub), "1234:abcd;id", "before")


def test_volume_observation_reads_muos_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from muos_device_lab.runner import load_scenario

    monkeypatch.setattr("muos_device_lab.runner.time.sleep", lambda _: None)
    client = FakeSSHClient(cmd_stdout="40%\n")
    runner = ScenarioRunner(client, get_profile("rg40xx-h"), output_dir=tmp_path)
    scenario = load_scenario(Path(__file__).parents[1] / "scenarios/volume-observe.json")
    assert runner.run_scenario(scenario)["passed"]
    assert sum("audio.sh" in call[0] for call in client.calls) == 3
    assert sum("/general/volume" in call[0] for call in client.calls) == 3
    commands = [step.get("cmd") for step in scenario["steps"]]
    assert commands.count(["amixer", "-c", "audiocodec", "scontrols"]) == 1
    assert commands.count(["amixer", "-c", "audiocodec", "scontents"]) == 3
    runner.cleanup()


def test_usb_collector_reads_only_allowlisted_attributes(tmp_path: Path) -> None:
    import subprocess

    from muos_device_lab.usb import _SNAPSHOT, usb_snapshot

    usb = tmp_path / "devices"
    roles = tmp_path / "roles"
    udc = tmp_path / "udc"
    for path in (usb / "usb1", usb / "1-1", roles / "controller", udc / "controller"):
        path.mkdir(parents=True)
    for path, vid, pid, klass, speed in (
        (usb / "usb1", "1d6b", "0002", "09", "480"),
        (usb / "1-1", "1234", "abcd", "00", "12"),
    ):
        for name, value in (("idVendor", vid), ("idProduct", pid),
                            ("bDeviceClass", klass), ("speed", speed),
                            ("serial", "PRIVATE-SERIAL")):
            (path / name).write_text(value + "\n")
    (roles / "controller" / "role").write_text("host\n")
    (udc / "controller" / "state").write_text("not attached\n")
    script = (_SNAPSHOT.replace("/sys/bus/usb/devices", str(usb))
              .replace("/sys/class/usb_role", str(roles))
              .replace("/sys/class/udc", str(udc)))
    result = subprocess.run(["sh", "-c", script], capture_output=True, text=True, check=True)  # noqa: S603
    assert "PRIVATE-SERIAL" not in result.stdout
    report = usb_snapshot(FakeSSHClient(cmd_stdout=result.stdout), "1234:abcd", "connected")
    assert report["status"] == "present"
    assert report["udc"][0]["state"] == "not attached"
    import shutil

    shutil.rmtree(usb / "1-1")
    result = subprocess.run(["sh", "-c", script], capture_output=True, text=True, check=True)  # noqa: S603
    report = usb_snapshot(FakeSSHClient(cmd_stdout=result.stdout), "1234:abcd", "after")
    assert report["status"] == "not_enumerated"


def test_andromeda_profile_alias_matches_legacy() -> None:
    legacy = get_profile("rg40xx-h")
    andromeda = get_profile("rg40xx-h-andromeda-2606")
    assert andromeda.name == "rg40xx-h-andromeda-2606"
    assert andromeda.resolve_button("A") == legacy.resolve_button("A")
    assert andromeda.resolve_button("B") == legacy.resolve_button("B")
    assert andromeda.resolve_button("UP") == legacy.resolve_button("UP")
    assert andromeda.resolve_button("A")[0].code == "BTN_EAST"
    assert andromeda.resolve_button("B")[0].code == "BTN_SOUTH"


def test_press_combo_run_refuse_firmware_mismatch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    client = _DoctorClient(version="2612.0")
    monkeypatch.setattr(cli, "_client_from_args", lambda args: client)
    scenario = tmp_path / "tiny.json"
    scenario.write_text(
        json.dumps({"name": "tiny", "steps": [{"type": "press", "button": "A"}]}),
        encoding="utf-8",
    )

    for profile_name in ("rg40xx-h", "rg35xx-plus"):
        rc = cli.cmd_press(
            argparse.Namespace(profile=profile_name, button="A", skip_version_check=False)
        )
        assert rc == cli.EXIT_FAILURE
        rc = cli.cmd_combo(
            argparse.Namespace(profile=profile_name, buttons=["A", "B"], skip_version_check=False)
        )
        assert rc == cli.EXIT_FAILURE
        rc = cli.cmd_run(
            argparse.Namespace(
                profile=profile_name,
                scenario=str(scenario),
                as_json=False,
                skip_version_check=False,
            )
        )
        assert rc == cli.EXIT_FAILURE

    err = capsys.readouterr().err
    assert err.count("rg40xx-h-supernova-2612") == 3
    assert err.count("custom profile with A=BTN_SOUTH, B=BTN_EAST") == 3
    assert not [c for c in client.calls if isinstance(c, list) and c and c[0] == "evemu"]

    rc = cli.cmd_press(argparse.Namespace(profile="rg40xx-h", button="A", skip_version_check=True))
    assert rc == cli.EXIT_OK
    rc = cli.cmd_combo(
        argparse.Namespace(profile="rg40xx-h", buttons=["A", "B"], skip_version_check=True)
    )
    assert rc == cli.EXIT_OK
    rc = cli.cmd_run(
        argparse.Namespace(
            profile="rg40xx-h", scenario=str(scenario), as_json=False, skip_version_check=True
        )
    )
    assert rc == cli.EXIT_OK
    assert any(isinstance(c, list) and c and c[0] == "evemu" for c in client.calls)


def test_preflight_alias_and_env_profile_and_format_json(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    args = cli.build_parser().parse_args(["preflight"])
    assert args.command == "preflight"
    assert cli._HANDLERS["preflight"] is cli.cmd_doctor
    assert cli._HANDLERS["doctor"] is cli.cmd_doctor

    monkeypatch.setenv("MUOS_LAB_PROFILE", "rg40xx-h-supernova-2612")
    args = cli.build_parser().parse_args(["preflight"])
    assert args.profile == "rg40xx-h-supernova-2612"

    rc = main(["profiles", "--format", "json"])
    assert rc == cli.EXIT_OK
    payload = json.loads(capsys.readouterr().out)
    assert "rg40xx-h-andromeda-2606" in {item["name"] for item in payload}


def test_doctor_skip_version_check_and_no_double_read(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    client = _DoctorClient(version="2612.0")
    monkeypatch.setattr(cli, "_client_from_args", lambda args: client)
    rc = cli.cmd_doctor(
        argparse.Namespace(profile="rg40xx-h", skip_version_check=True)
    )
    assert rc == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "version/profile check skipped" in out
    version_reads = [
        c for c in client.calls
        if isinstance(c, list) and len(c) >= 2 and c[0] == "cat"
        and c[1] == "/opt/muos/config/system/version"
    ]
    assert len(version_reads) == 1


def test_supernova_on_2606_refused_and_btn_aliases_normalized(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    client = _DoctorClient(version="2606.0")
    monkeypatch.setattr(cli, "_client_from_args", lambda args: client)
    scenario = tmp_path / "tiny.json"
    scenario.write_text(
        json.dumps({"name": "tiny", "steps": [{"type": "press", "button": "A"}]}),
        encoding="utf-8",
    )

    for cmd_fn, ns in [
        (cli.cmd_press, argparse.Namespace(
            profile="rg40xx-h-supernova-2612", button="A", skip_version_check=False,
        )),
        (cli.cmd_combo, argparse.Namespace(
            profile="rg40xx-h-supernova-2612", buttons=["A", "B"], skip_version_check=False,
        )),
        (cli.cmd_run, argparse.Namespace(
            profile="rg40xx-h-supernova-2612", scenario=str(scenario),
            as_json=False, skip_version_check=False,
        )),
    ]:
        rc = cmd_fn(ns)
        assert rc == cli.EXIT_FAILURE

    err = capsys.readouterr().err
    assert "legacy A/B mapping" in err
    assert "rg40xx-h-andromeda-2606" in err

    # BTN_B/BTN_A aliases normalize to BTN_EAST/BTN_SOUTH (legacy) on 2612.0
    class _FakeSpec:
        def __init__(self, code: str) -> None:
            self.code = code

    class _FakeProfile:
        name = "custom-alias"
        input_device = "/dev/input/event0"
        screen_cmd = "/usr/bin/screen.sh"
        resolution = (480, 320)
        buttons = {"A": [_FakeSpec("BTN_B")], "B": [_FakeSpec("BTN_A")]}

        def resolve_button(self, name: str) -> list:
            return self.buttons[name]

    monkeypatch.setattr(cli, "_resolve_profile", lambda _v: _FakeProfile())
    client2 = _DoctorClient(version="2612.0")
    monkeypatch.setattr(cli, "_client_from_args", lambda _args: client2)
    rc = cli.cmd_press(
        argparse.Namespace(profile="custom-alias", button="A", skip_version_check=False)
    )
    assert rc == cli.EXIT_FAILURE
    err = capsys.readouterr().err
    assert "custom profile with A=BTN_SOUTH, B=BTN_EAST" in err


def test_invalid_button_fails_before_ssh(monkeypatch: pytest.MonkeyPatch) -> None:
    call_count = 0

    def _tracking(args: argparse.Namespace) -> object:
        nonlocal call_count
        call_count += 1
        return _DoctorClient(version="2612.0")

    monkeypatch.setattr(cli, "_client_from_args", _tracking)

    rc = cli.cmd_press(
        argparse.Namespace(profile="rg40xx-h", button="NOPE", skip_version_check=False)
    )
    assert rc == cli.EXIT_USAGE
    assert call_count == 0

    rc = cli.cmd_combo(
        argparse.Namespace(profile="rg40xx-h", buttons=["NOPE"], skip_version_check=False)
    )
    assert rc == cli.EXIT_USAGE
    assert call_count == 0


def test_unknown_version_warns_and_proceeds(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for version in ("unknown", ""):
        client = _DoctorClient(version=version)
        monkeypatch.setattr(cli, "_client_from_args", lambda _args, c=client: c)

        rc = cli.cmd_press(
            argparse.Namespace(profile="rg40xx-h", button="A", skip_version_check=False)
        )
        assert rc == cli.EXIT_OK
        err = capsys.readouterr().err
        assert "muOS version unknown" in err
        assert "A/B mapping check skipped" in err


def test_env_user_and_format_mutual_exclusion(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("MUOS_LAB_USER", "testuser")
    args = cli.build_parser().parse_args(["profiles"])
    assert args.user == "testuser"

    with pytest.raises(SystemExit) as exc_info:
        cli.main(["profiles", "--json", "--format", "text"])
    assert exc_info.value.code == 2

    monkeypatch.delenv("MUOS_LAB_USER")
    client = _DoctorClient(version="2612.0")
    monkeypatch.setattr(cli, "_client_from_args", lambda _args: client)
    scenario = tmp_path / "tiny.json"
    scenario.write_text(
        json.dumps({"name": "tiny", "steps": [{"type": "press", "button": "A"}]}),
        encoding="utf-8",
    )
    rc = cli.main(["run", str(scenario), "--profile", "rg40xx-h-supernova-2612", "--format", "json"])
    assert rc == cli.EXIT_OK
    out = capsys.readouterr().out
    report = json.loads(out)
    assert report["name"] == "tiny"
