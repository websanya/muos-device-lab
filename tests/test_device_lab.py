from __future__ import annotations

import json
import struct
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

    monkeypatch.setattr("muos_device_lab.runner.time.sleep", lambda _: None)
    scenario = load_scenario(Path(__file__).parents[1] / "scenarios/menu-smoke.json")

    class MenuClient(FakeSSHClient):
        def __init__(self, transitions: bool) -> None:
            super().__init__()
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
