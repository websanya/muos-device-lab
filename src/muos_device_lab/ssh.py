"""Safe SSH/SCP transport for muOS devices.

Design rules (hard requirements):

* ``subprocess.run`` with argv lists only - never ``shell=True``.
* Remote arguments quoted with :func:`shlex.quote`.
* ``BatchMode=yes`` everywhere so nothing ever prompts for a password.
* No hardcoded IPs or credentials: host/user/port/key come from the caller.
"""

from __future__ import annotations

import contextlib
import re
import shlex
import subprocess
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .profiles import DeviceProfile, EventSpec

DEFAULT_CONNECT_TIMEOUT = 10
DEFAULT_COMMAND_TIMEOUT = 30
REMOTE_TMP_PREFIX = "muos-device-lab"
_HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._%:-]*$")
_USER_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9._-]*$")


class SSHError(RuntimeError):
    """Raised when the SSH/SCP transport itself fails."""


@dataclass(frozen=True)
class CompletedResult:
    """Outcome of one remote command."""

    exit_code: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.exit_code == 0

    def tail(self, limit: int = 400) -> str:
        text = (self.stderr or self.stdout).strip()
        return text[-limit:] if len(text) > limit else text


def quote_argv(argv: Sequence[str]) -> str:
    """Join argv into a shell-safe remote command line."""
    return " ".join(shlex.quote(str(part)) for part in argv)


class SafeSSHClient:
    """Thin, dependency-free SSH client built on the system ``ssh``/``scp``."""

    def __init__(
        self,
        host: str,
        user: str = "root",
        port: int = 22,
        identity: str | None = None,
        connect_timeout: int = DEFAULT_CONNECT_TIMEOUT,
        command_timeout: int = DEFAULT_COMMAND_TIMEOUT,
        strict_host_key: str = "accept-new",
    ) -> None:
        host_clean = host.strip()
        user_clean = user.strip()
        if not _HOST_RE.fullmatch(host_clean):
            raise ValueError(f"invalid host: {host!r}")
        if not _USER_RE.fullmatch(user_clean):
            raise ValueError(f"invalid user: {user!r}")
        self.host = host_clean
        self.user = user_clean
        self.port = int(port)
        self.identity = identity
        self.connect_timeout = max(1, int(connect_timeout))
        self.command_timeout = max(1, int(command_timeout))
        self.strict_host_key = strict_host_key

    # -- argv builders ----------------------------------------------------

    def _ssh_base(self) -> list[str]:
        base = [
            "ssh",
            "-o", "BatchMode=yes",
            "-o", "LogLevel=ERROR",
            "-o", f"ConnectTimeout={self.connect_timeout}",
            "-o", f"StrictHostKeyChecking={self.strict_host_key}",
            "-p", str(self.port),
        ]
        if self.identity:
            base += ["-i", self.identity]
        return base

    def _scp_base(self) -> list[str]:
        base = [
            "scp",
            "-o", "BatchMode=yes",
            "-o", "LogLevel=ERROR",
            "-o", f"ConnectTimeout={self.connect_timeout}",
            "-o", f"StrictHostKeyChecking={self.strict_host_key}",
            "-P", str(self.port),
        ]
        if self.identity:
            base += ["-i", self.identity]
        return base

    @property
    def target(self) -> str:
        return f"{self.user}@{self.host}"

    @property
    def scp_target(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"{self.user}@{host}"

    @staticmethod
    def _remote_line(cmd: str | Sequence[str]) -> str:
        if isinstance(cmd, str):
            return cmd
        return quote_argv(cmd)

    # -- commands -----------------------------------------------------------

    def run(self, cmd: str | Sequence[str], timeout: int | None = None) -> CompletedResult:
        """Run one remote command.

        ``cmd`` may be an argv list (each element is quoted) or an already
        shell-quoted string. Never uses ``shell=True`` locally. Output is
        decoded as UTF-8 with replacement so non-UTF-8 remote bytes never
        raise ``UnicodeDecodeError``.
        """
        argv = self._ssh_base() + ["--", self.target, self._remote_line(cmd)]
        effective = timeout or self.command_timeout
        try:
            proc = subprocess.run(
                argv,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=effective,
            )
        except subprocess.TimeoutExpired:
            return CompletedResult(124, "", f"ssh command timed out after {effective}s")
        except OSError as exc:
            raise SSHError(f"failed to spawn ssh: {exc}") from exc
        return CompletedResult(proc.returncode, proc.stdout, proc.stderr)

    # -- evemu input ---------------------------------------------------------

    @staticmethod
    def _spec_argv_str(profile: DeviceProfile, spec: EventSpec) -> str:
        return quote_argv(spec.to_argv(profile.input_device))

    def send_evemu_sequence(
        self,
        profile: DeviceProfile,
        events: Sequence[str | Sequence[str]],
        hold_delay: float = 0.05,
        inter_delay: float = 0.05,
        timeout: int | None = None,
    ) -> CompletedResult:
        """Send one or more button events to the device.

        Each entry of ``events`` is either a logical button name (pressed and
        released) or a list of names pressed *simultaneously* (all pressed,
        held for ``hold_delay``, all released). Groups run in order with
        ``inter_delay`` seconds between them.

        Release events are always emitted, and their exit codes are tracked
        alongside the press exit code: a failed release propagates a non-zero
        exit code even when press/sleep succeeded.

        Returns the CompletedResult of the remote command chain.
        """
        groups: list[list[str]] = []
        for entry in events:
            if isinstance(entry, str):
                groups.append([entry])
            elif isinstance(entry, (list, tuple)) and entry:
                groups.append([str(name) for name in entry])
            else:
                raise ValueError(f"invalid event entry: {entry!r}")
        if not groups:
            raise ValueError("events must not be empty")

        hold_s = float(hold_delay)
        inter_s = float(inter_delay)
        if not (0.0 <= hold_s <= 10.0):
            raise ValueError(f"hold_delay out of range 0..10s: {hold_delay!r}")
        if not (0.0 <= inter_s <= 10.0):
            raise ValueError(f"inter_delay out of range 0..10s: {inter_delay!r}")

        segments: list[str] = []
        for group_index, group in enumerate(groups):
            if group_index:
                segments.append(f"sleep {inter_s:.3f}")
            down_parts: list[str] = []
            up_parts: list[str] = []
            for name in group:
                specs = profile.resolve_button(name)
                down_parts.append(self._spec_argv_str(profile, specs[0]))
                up_parts.append(self._spec_argv_str(profile, specs[-1]))
            down_chain = " && ".join(down_parts + [f"sleep {hold_s:.3f}"])
            # Always emit release events even if a press or sleep fails, and
            # track release exit codes so any failed release propagates a
            # non-zero exit code even when press/sleep succeeded.
            release_chain = "; ".join(f"{part} || _rel=1" for part in up_parts)
            segments.append(
                "{ "
                f"{down_chain}; _rc=$?; _rel=0; {release_chain}; "
                "if [ $_rc -ne 0 ]; then (exit $_rc); "
                "elif [ $_rel -ne 0 ]; then (exit 1); fi; }"
            )

        return self.run(" && ".join(segments), timeout=timeout)

    # -- screenshots ------------------------------------------------------------

    def capture_screenshot(self, profile: DeviceProfile, local_path: str | Path, timeout: int | None = None) -> Path:
        """Capture the device screen into ``local_path``.

        Runs ``profile.screen_cmd <remote-tmp>`` (unique ``/tmp`` path),
        pulls the file via ``scp`` and always removes the remote temp file.
        """
        local_path = Path(local_path)
        local_path.parent.mkdir(parents=True, exist_ok=True)
        # Remote handheld tmpfs path with unique uuid4 filename; always removed in finally.
        remote_tmp = f"/tmp/{REMOTE_TMP_PREFIX}-{uuid.uuid4().hex}.png"  # nosec B108
        remote_cmd = quote_argv([profile.screen_cmd, remote_tmp])
        effective = timeout or self.command_timeout
        try:
            result = self.run(remote_cmd, timeout=effective)
            if not result.ok:
                raise SSHError(
                    f"{profile.screen_cmd} exited {result.exit_code}: {result.tail()}"
                )
            scp_argv = self._scp_base() + [
                "--",
                f"{self.scp_target}:{remote_tmp}",
                str(local_path.resolve()),
            ]
            try:
                proc = subprocess.run(
                    scp_argv,
                    capture_output=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=effective,
                )
            except subprocess.TimeoutExpired as exc:
                raise SSHError(f"scp timed out after {effective}s") from exc
            except OSError as exc:
                raise SSHError(f"failed to spawn scp: {exc}") from exc
            if proc.returncode != 0:
                raise SSHError(
                    f"scp exited {proc.returncode}: {(proc.stderr or proc.stdout).strip()}"
                )
        finally:
            with contextlib.suppress(SSHError, OSError):
                self.run(["rm", "-f", remote_tmp, remote_tmp + ".state"], timeout=10)
        return local_path
