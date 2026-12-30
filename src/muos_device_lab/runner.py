"""Declarative JSON scenario runner.

Scenario file schema::

    {
      "name": "boot-to-home",
      "output_dir": "/tmp/shots",          // optional; screenshots are copied there
      "continue_on_failure": false,        // optional; default stops at first failure
      "steps": [
        {"type": "press", "button": "A"},
        {"type": "combo", "buttons": ["MENU", "START"]},
        {"type": "sleep", "seconds": 1.5},
        {"type": "screenshot", "as": "home"},
        {"type": "assert_cmd", "cmd": ["pgrep", "-f", "emu"], "stdout_regex": "emu", "exit_code": 0},
        {"type": "assert_cmd", "cmd": "cat /proc/mounts | grep -c sdcard", "exit_code": 0, "stdout_regex": "^[1-9]"},
        {"type": "assert_nonblank", "screenshot": "home"},
        {"type": "wait_for", "cmd": ["pgrep", "-x", "muxplore"], "timeout": 15.0},
        {"type": "ensure_awake", "button": "B"}
      ]
    }

``assert_cmd`` checks: ``exit_code`` (int or list of ints), ``stdout_regex``
and/or ``stdout_not_regex``. Both are matched against stdout only (stderr is
never used as a fallback). ``stdout_limit`` bounds the reported tail.
``wait_for`` polls the same expectations until a deadline. ``ensure_awake``
probes muOS idle/blank state read-only and wakes the device with a single
button press when needed. ``assert_nonblank`` validates the PNG structure and
that the image is not a single-colour solid; Pillow is used when available,
otherwise a pure-stdlib chunk/zlib parser does the job.
"""

from __future__ import annotations

import json
import re
import shutil
import struct
import tempfile
import time
import zlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

try:  # optional accelerator; the stdlib fallback below always works
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None  # type: ignore[assignment]

from .profiles import DeviceProfile
from .ssh import CompletedResult, SafeSSHClient, SSHError

STEP_TYPES = (
    "press",
    "combo",
    "sleep",
    "screenshot",
    "assert_cmd",
    "assert_nonblank",
    "wait_for",
    "ensure_awake",
)

_SCENARIO_TOP_KEYS = frozenset(
    {"name", "output_dir", "continue_on_failure", "steps", "description", "version"}
)
_COMMON_STEP_KEYS = frozenset({"type", "name", "comment"})
_STEP_TYPE_KEYS: dict[str, frozenset[str]] = {
    "press": frozenset({"button", "hold_delay"}),
    "combo": frozenset({"buttons", "hold_delay"}),
    "sleep": frozenset({"seconds"}),
    "screenshot": frozenset({"as"}),
    "assert_cmd": frozenset(
        {"cmd", "exit_code", "stdout_regex", "stdout_not_regex", "stdout_limit"}
    ),
    "assert_nonblank": frozenset({"screenshot", "path"}),
    "wait_for": frozenset(
        {"cmd", "exit_code", "stdout_regex", "stdout_not_regex", "stdout_limit",
         "timeout", "interval"}
    ),
    "ensure_awake": frozenset({"button", "timeout", "settle"}),
}

# Read-only muOS awake probe: prints AWAKE or BLANK, always exit 0.
_MUOS_AWAKE_PROBE = (
    r'''if [ -e /tmp/mux_blank ] || [ "$(cat /run/muos/idle_state 2>/dev/null)" = 1 ]; '''
    r'''then printf 'BLANK\n'; else printf 'AWAKE\n'; fi'''
)
_AWAKE_POLL_INTERVAL = 0.25

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_MAX_PNG_RAW_BYTES = 32 * 1024 * 1024
_SHOT_NAME_RE = re.compile(r"^[A-Za-z0-9_-]+$")

# bytes-per-pixel for PNG colour types (bit depth 8 assumed for stride math)
_COLOR_TYPE_BPP = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}


def load_scenario(path: str | Path) -> dict[str, Any]:
    """Read and structurally validate a scenario JSON file."""
    scenario = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(scenario, dict):
        raise ValueError("scenario must be a JSON object")
    unknown_top = sorted(set(scenario) - _SCENARIO_TOP_KEYS)
    if unknown_top:
        raise ValueError(
            f"scenario has unknown top-level key(s): {', '.join(unknown_top)} "
            f"(allowed: {', '.join(sorted(_SCENARIO_TOP_KEYS))})"
        )
    steps = scenario.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ValueError("scenario 'steps' must be a non-empty list")
    for index, step in enumerate(steps):
        if not isinstance(step, dict) or "type" not in step:
            raise ValueError(f"step {index}: must be an object with a 'type'")
        step_type = step["type"]
        if step_type not in STEP_TYPES:
            raise ValueError(
                f"step {index}: unknown step type {step_type!r} "
                f"(known: {', '.join(STEP_TYPES)})"
            )
        allowed = _COMMON_STEP_KEYS | _STEP_TYPE_KEYS[step_type]
        unknown = sorted(set(step) - allowed)
        if unknown:
            raise ValueError(
                f"step {index} ({step_type}): unknown key(s): {', '.join(unknown)} "
                f"(allowed: {', '.join(sorted(allowed))})"
            )
    scenario.setdefault("name", Path(path).stem)
    return scenario


def check_png_nonblank(path: str | Path) -> tuple[bool, str]:
    """Return ``(is_nonblank, detail)`` for a PNG file.

    Validates the PNG structure (signature, IHDR, inflatable IDAT, IEND) and
    checks the pixel data is not a solid single colour. Uses Pillow when
    installed; otherwise a pure-stdlib parser (struct + zlib) applies a
    byte-variance heuristic on the decompressed scanlines.
    """
    path = Path(path)
    if not path.exists():
        return False, f"file not found: {path}"
    if path.stat().st_size == 0:
        return False, "file is empty"

    if Image is not None:
        return _check_png_pillow(path)
    return _check_png_stdlib(path)


def _check_png_pillow(path: Path) -> tuple[bool, str]:
    try:
        with Image.open(path) as image:
            image.load()
            width, height = image.size
            if width < 2 or height < 2:
                return False, f"image too small: {width}x{height}"
            rgb = image.convert("RGB")
            sample = rgb.resize((min(width, 48), min(height, 48)))
            pixels = sample.load()
            seen: set[tuple[int, int, int]] = set()
            for y in range(sample.height):
                for x in range(sample.width):
                    seen.add(pixels[x, y])
                    if len(seen) > 1:
                        return True, f"{width}x{height}, multi-colour (Pillow)"
            return False, f"{width}x{height}, solid single colour"
    except Exception as exc:
        return False, f"Pillow could not decode PNG: {exc}"


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _unfilter_scanlines(raw: bytes, width: int, height: int, bpp: int) -> list[bytes]:
    stride = width * bpp
    row_bytes = stride + 1
    rows: list[bytes] = []
    prev = bytes(stride)
    offset = 0
    for _ in range(height):
        if offset + row_bytes > len(raw):
            break
        ftype = raw[offset]
        src = raw[offset + 1:offset + 1 + stride]
        offset += row_bytes
        if ftype == 0:
            cur = bytearray(src)
        elif ftype == 1:
            cur = bytearray(stride)
            for i in range(stride):
                left = cur[i - bpp] if i >= bpp else 0
                cur[i] = (src[i] + left) & 0xFF
        elif ftype == 2:
            cur = bytearray((src[i] + prev[i]) & 0xFF for i in range(stride))
        elif ftype == 3:
            cur = bytearray(stride)
            for i in range(stride):
                left = cur[i - bpp] if i >= bpp else 0
                cur[i] = (src[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            cur = bytearray(stride)
            for i in range(stride):
                left = cur[i - bpp] if i >= bpp else 0
                up_left = prev[i - bpp] if i >= bpp else 0
                cur[i] = (src[i] + _paeth(left, prev[i], up_left)) & 0xFF
        else:
            return []
        prev = bytes(cur)
        rows.append(prev)
    return rows


def _check_png_stdlib(path: Path) -> tuple[bool, str]:
    data = path.read_bytes()
    if data[:8] != _PNG_SIGNATURE:
        return False, "not a PNG (bad signature)"

    position = 8
    ihdr: tuple[int, ...] | None = None
    idat = bytearray()
    saw_iend = False
    while position + 8 <= len(data):
        length = struct.unpack(">I", data[position:position + 4])[0]
        chunk_type = data[position + 4:position + 8]
        chunk = data[position + 8:position + 8 + length]
        position += 12 + length
        if chunk_type == b"IHDR":
            if length != 13 or len(chunk) != 13:
                return False, "invalid IHDR chunk"
            ihdr = struct.unpack(">IIBBBBB", chunk)
        elif chunk_type == b"IDAT":
            idat.extend(chunk)
        elif chunk_type == b"IEND":
            saw_iend = True
            break

    if ihdr is None:
        return False, "missing IHDR chunk"
    if not saw_iend:
        return False, "truncated PNG (no IEND chunk)"
    if not idat:
        return False, "no pixel data (empty IDAT)"

    width, height, bit_depth, color_type = ihdr[0], ihdr[1], ihdr[2], ihdr[3]
    try:
        dec = zlib.decompressobj()
        raw = dec.decompress(bytes(idat), _MAX_PNG_RAW_BYTES)
        if dec.unconsumed_tail:
            return False, "PNG decompressed payload exceeds memory limit"
    except zlib.error as exc:
        return False, f"IDAT inflate failed: {exc}"
    if not raw:
        return False, "empty decompressed pixel data"

    bpp = _COLOR_TYPE_BPP.get(color_type)
    if bit_depth == 8 and bpp and width > 0 and height > 0:
        rows = _unfilter_scanlines(raw, width, height, bpp)
        if rows:
            first_pixel: bytes | None = None
            for row in rows:
                for off in range(0, width * bpp, bpp):
                    px = row[off:off + bpp]
                    if first_pixel is None:
                        first_pixel = px
                    elif px != first_pixel:
                        return True, f"{width}x{height}, multi-colour (stdlib check)"
            return False, f"{width}x{height}, solid single colour (stdlib check)"
        payload = raw
        detail_unique = None
    else:
        payload = raw
        detail_unique = None

    sample = payload[:65536]
    unique = set(sample)
    if len(unique) <= 1:
        return False, f"{width}x{height}, solid single colour (stdlib check)"
    mean = sum(sample) / len(sample)
    variance = sum((byte - mean) ** 2 for byte in sample) / len(sample)
    if detail_unique is None and variance < 1.0:
        return False, f"{width}x{height}, near-solid image (variance {variance:.2f})"
    colours = f"{detail_unique} distinct colours, " if detail_unique else ""
    return True, f"{width}x{height}, {colours}variance {variance:.1f}"


class ScenarioRunner:
    """Executes a validated scenario against a device and builds a report."""

    def __init__(
        self,
        client: SafeSSHClient,
        profile: DeviceProfile,
        hold_delay: float = 0.05,
        workdir: str | Path | None = None,
        output_dir: str | Path | None = None,
    ) -> None:
        self.client = client
        self.profile = profile
        self.hold_delay = hold_delay
        self._workdir = Path(workdir) if workdir else Path(
            tempfile.mkdtemp(prefix="muos-device-lab-")
        )
        self._owns_workdir = workdir is None
        self._output_dir = Path(output_dir) if output_dir else None
        self._shots: dict[str, Path] = {}

    @property
    def workdir(self) -> Path:
        return self._workdir

    def cleanup(self) -> None:
        if self._owns_workdir:
            shutil.rmtree(self._workdir, ignore_errors=True)

    def run_scenario(self, scenario: dict[str, Any]) -> dict[str, Any]:
        """Run every step; fail fast unless ``continue_on_failure`` is true."""
        self._shots.clear()
        continue_on_failure = bool(scenario.get("continue_on_failure", False))
        report: dict[str, Any] = {
            "name": scenario.get("name", "scenario"),
            "host": self.client.host,
            "profile": self.profile.name,
            "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "workdir": str(self._workdir),
            "continue_on_failure": continue_on_failure,
            "steps": [],
            "passed": True,
            "duration_s": 0.0,
            "error": None,
        }
        started = time.monotonic()
        for index, step in enumerate(scenario["steps"]):
            outcome = self._run_step(index, step)
            report["steps"].append(outcome)
            if not outcome["ok"] and not continue_on_failure:
                break
        report["duration_s"] = round(time.monotonic() - started, 3)
        report["passed"] = all(step["ok"] for step in report["steps"]) and bool(
            report["steps"]
        )
        return report

    # -- step dispatch -------------------------------------------------------

    def _run_step(self, index: int, step: dict[str, Any]) -> dict[str, Any]:
        step_type = step["type"]
        base: dict[str, Any] = {"index": index, "type": step_type}
        handler = {
            "press": self._step_press,
            "combo": self._step_combo,
            "sleep": self._step_sleep,
            "screenshot": self._step_screenshot,
            "assert_cmd": self._step_assert_cmd,
            "assert_nonblank": self._step_assert_nonblank,
            "wait_for": self._step_wait_for,
            "ensure_awake": self._step_ensure_awake,
        }[step_type]
        try:
            extra = handler(step)
            base.update(extra)
            base["ok"] = bool(extra.get("ok", True))
            base["detail"] = extra.get("detail", "")
        except (SSHError, KeyError, ValueError, TypeError, AttributeError, OSError, re.error, struct.error) as exc:
            base["ok"] = False
            base["detail"] = f"{type(exc).__name__}: {exc}"
        return base

    @staticmethod
    def _cmd_problems(
        result: CompletedResult,
        expected_codes: Any,
        stdout_regex: Any,
        stdout_not_regex: Any,
    ) -> list[str]:
        """Shared expectation logic for assert_cmd / wait_for (stdout only)."""
        problems: list[str] = []
        if expected_codes is not None:
            allowed: list[int] = (
                expected_codes if isinstance(expected_codes, list) else [expected_codes]
            )
            allowed = [int(code) for code in allowed]
            if result.exit_code not in allowed:
                problems.append(
                    f"exit_code {result.exit_code}, expected one of {allowed}"
                )

        text = result.stdout
        if stdout_regex and not re.search(stdout_regex, text):
            problems.append(f"stdout does not match /{stdout_regex}/")
        if stdout_not_regex and re.search(stdout_not_regex, text):
            problems.append(f"stdout matches forbidden /{stdout_not_regex}/")
        return problems

    def _step_press(self, step: dict[str, Any]) -> dict[str, Any]:
        button = step.get("button")
        if not button:
            return {"ok": False, "detail": "press step requires 'button'"}
        hold_delay = step.get("hold_delay")
        if hold_delay is None:
            hold = self.hold_delay
        else:
            try:
                hold = float(hold_delay)
            except (TypeError, ValueError):
                return {"ok": False, "detail": f"invalid 'hold_delay': {hold_delay!r}"}
        result = self.client.send_evemu_sequence(
            self.profile, [button], hold_delay=hold
        )
        return {
            "ok": result.ok,
            "button": button,
            "exit_code": result.exit_code,
            "detail": result.tail() if not result.ok else f"pressed {button}",
        }

    def _step_combo(self, step: dict[str, Any]) -> dict[str, Any]:
        buttons = step.get("buttons")
        if not isinstance(buttons, list) or not buttons:
            return {"ok": False, "detail": "combo step requires non-empty 'buttons' list"}
        hold_delay = step.get("hold_delay")
        if hold_delay is None:
            hold = self.hold_delay
        else:
            try:
                hold = float(hold_delay)
            except (TypeError, ValueError):
                return {"ok": False, "detail": f"invalid 'hold_delay': {hold_delay!r}"}
        result = self.client.send_evemu_sequence(
            self.profile, [buttons], hold_delay=hold
        )
        return {
            "ok": result.ok,
            "buttons": buttons,
            "exit_code": result.exit_code,
            "detail": result.tail() if not result.ok else f"combo {buttons} sent",
        }

    def _step_sleep(self, step: dict[str, Any]) -> dict[str, Any]:
        try:
            seconds = float(step.get("seconds", 0))
        except (TypeError, ValueError):
            return {"ok": False, "detail": f"invalid 'seconds': {step.get('seconds')!r}"}
        seconds = max(0.0, min(seconds, 60.0))
        time.sleep(seconds)
        return {"ok": True, "seconds": seconds, "detail": f"slept {seconds}s"}

    def _step_screenshot(self, step: dict[str, Any]) -> dict[str, Any]:
        raw_name = step.get("as")
        name = str(raw_name) if raw_name is not None else f"shot-{len(self._shots):03d}"
        if not _SHOT_NAME_RE.fullmatch(name):
            return {"ok": False, "detail": f"invalid screenshot name {name!r} (use [A-Za-z0-9_-]+)"}
        dest = (self._workdir / f"{name}.png").resolve()
        try:
            dest.relative_to(self._workdir.resolve())
        except ValueError:
            return {"ok": False, "detail": f"screenshot path escapes workdir: {name!r}"}
        self.client.capture_screenshot(self.profile, dest)
        if not dest.exists() or dest.stat().st_size == 0:
            return {"ok": False, "name": name, "detail": f"screenshot missing/empty: {dest}"}
        self._shots[name] = dest
        # When an output dir is configured, the report must point at the
        # persistent copy, never at the temporary workdir path.
        reported_path = str(dest)
        saved_to: str | None = None
        if self._output_dir:
            self._output_dir.mkdir(parents=True, exist_ok=True)
            saved = self._output_dir / dest.name
            shutil.copy2(dest, saved)
            reported_path = str(saved)
            saved_to = str(saved)
        return {
            "ok": True,
            "name": name,
            "path": reported_path,
            "saved_to": saved_to,
            "detail": f"screenshot '{name}' -> {reported_path}",
        }

    def _step_assert_cmd(self, step: dict[str, Any]) -> dict[str, Any]:
        cmd = step.get("cmd")
        if not cmd:
            return {"ok": False, "detail": "assert_cmd step requires 'cmd'"}
        limit = step.get("stdout_limit", 200)
        if type(limit) is not int or not 1 <= limit <= 16384:
            return {"ok": False, "detail": "stdout_limit must be an integer from 1 to 16384"}
        result = self.client.run(cmd)
        if result.exit_code in (124, 255):
            return {
                "ok": False,
                "exit_code": result.exit_code,
                "detail": f"ssh transport/timeout failure (exit {result.exit_code}): {result.tail()}",
            }

        problems = self._cmd_problems(
            result,
            step.get("exit_code", 0),
            step.get("stdout_regex"),
            step.get("stdout_not_regex"),
        )
        return {
            "ok": not problems,
            "cmd": cmd if isinstance(cmd, str) else list(cmd),
            "exit_code": result.exit_code,
            "detail": "; ".join(problems) if problems else "assert_cmd passed",
            "stdout_tail": (result.stdout or "")[-limit:],
            "stdout_truncated": len(result.stdout or "") > limit,
        }

    def _step_wait_for(self, step: dict[str, Any]) -> dict[str, Any]:
        cmd = step.get("cmd")
        if not cmd:
            return {"ok": False, "detail": "wait_for step requires 'cmd'"}
        timeout_raw = step.get("timeout", 10.0)
        try:
            timeout_s = float(timeout_raw)
        except (TypeError, ValueError):
            return {"ok": False, "detail": f"invalid 'timeout': {timeout_raw!r}"}
        if not 0.1 <= timeout_s <= 120.0:
            return {"ok": False, "detail": "timeout must be a number from 0.1 to 120.0"}
        interval_raw = step.get("interval", 0.25)
        try:
            interval_s = float(interval_raw)
        except (TypeError, ValueError):
            return {"ok": False, "detail": f"invalid 'interval': {interval_raw!r}"}
        if not 0.05 <= interval_s <= 10.0:
            return {"ok": False, "detail": "interval must be a number from 0.05 to 10.0"}
        limit = step.get("stdout_limit", 200)
        if type(limit) is not int or not 1 <= limit <= 16384:
            return {"ok": False, "detail": "stdout_limit must be an integer from 1 to 16384"}

        expected_codes = step.get("exit_code", 0)
        stdout_regex = step.get("stdout_regex")
        stdout_not_regex = step.get("stdout_not_regex")
        cmd_report = cmd if isinstance(cmd, str) else list(cmd)

        started = time.monotonic()
        deadline = started + timeout_s
        attempts = 0
        result: CompletedResult | None = None
        last_detail = "no probe completed"
        while True:
            attempts += 1
            result = self.client.run(cmd)
            if result.exit_code in (124, 255):
                last_detail = (
                    f"ssh transport/timeout failure (exit {result.exit_code}): {result.tail()}"
                )
            else:
                problems = self._cmd_problems(
                    result, expected_codes, stdout_regex, stdout_not_regex
                )
                last_detail = "; ".join(problems) if problems else ""
                if not problems:
                    return {
                        "ok": True,
                        "cmd": cmd_report,
                        "attempts": attempts,
                        "elapsed_s": round(time.monotonic() - started, 3),
                        "exit_code": result.exit_code,
                        "stdout_tail": (result.stdout or "")[-limit:],
                        "stdout_truncated": len(result.stdout or "") > limit,
                        "detail": f"wait_for passed after {attempts} attempt(s)",
                    }
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(interval_s, remaining))

        last_exit = result.exit_code if result is not None else 124
        last_stdout = result.stdout if result is not None else ""
        if result is not None and result.exit_code in (124, 255):
            detail = (
                f"wait_for timed out after {timeout_s}s "
                f"(last probe: ssh transport/timeout failure, exit {result.exit_code})"
            )
        else:
            detail = (
                f"wait_for timed out after {timeout_s}s: "
                f"{last_detail or 'expectations not met'}"
            )
        return {
            "ok": False,
            "cmd": cmd_report,
            "attempts": attempts,
            "elapsed_s": round(time.monotonic() - started, 3),
            "exit_code": last_exit,
            "stdout_tail": (last_stdout or "")[-limit:],
            "stdout_truncated": len(last_stdout or "") > limit,
            "detail": detail,
        }

    def _step_ensure_awake(self, step: dict[str, Any]) -> dict[str, Any]:
        button = step.get("button") or "B"
        timeout_raw = step.get("timeout", 3.0)
        try:
            timeout_s = float(timeout_raw)
        except (TypeError, ValueError):
            return {"ok": False, "button": button, "detail": f"invalid 'timeout': {timeout_raw!r}"}
        if not 0.2 <= timeout_s <= 30.0:
            return {"ok": False, "button": button, "detail": "timeout must be a number from 0.2 to 30.0"}
        settle_raw = step.get("settle", 0.2)
        try:
            settle_s = float(settle_raw)
        except (TypeError, ValueError):
            return {"ok": False, "button": button, "detail": f"invalid 'settle': {settle_raw!r}"}
        if not 0.0 <= settle_s <= 5.0:
            return {"ok": False, "button": button, "detail": "settle must be a number from 0.0 to 5.0"}

        started = time.monotonic()

        def probe() -> CompletedResult:
            return self.client.run(_MUOS_AWAKE_PROBE)

        def is_awake(result: CompletedResult) -> bool:
            return result.exit_code == 0 and (result.stdout or "").strip() == "AWAKE"

        attempts = 1
        result = probe()
        if result.exit_code in (124, 255):
            return {
                "ok": False,
                "button": button,
                "woke": False,
                "attempts": attempts,
                "elapsed_s": round(time.monotonic() - started, 3),
                "detail": (
                    f"awake probe transport/timeout failure "
                    f"(exit {result.exit_code}): {result.tail()}"
                ),
            }
        if is_awake(result):
            return {
                "ok": True,
                "button": button,
                "woke": False,
                "attempts": attempts,
                "elapsed_s": round(time.monotonic() - started, 3),
                "detail": "device already awake",
            }

        press = self.client.send_evemu_sequence(
            self.profile, [button], hold_delay=self.hold_delay
        )
        if not press.ok:
            return {
                "ok": False,
                "button": button,
                "woke": False,
                "attempts": attempts,
                "elapsed_s": round(time.monotonic() - started, 3),
                "detail": f"wake press failed (exit {press.exit_code}): {press.tail()}",
            }

        deadline = time.monotonic() + timeout_s
        while True:
            attempts += 1
            result = probe()
            if result.exit_code in (124, 255):
                return {
                    "ok": False,
                    "button": button,
                    "woke": False,
                    "attempts": attempts,
                    "elapsed_s": round(time.monotonic() - started, 3),
                    "detail": (
                        f"awake probe transport/timeout failure "
                        f"(exit {result.exit_code}): {result.tail()}"
                    ),
                }
            if is_awake(result):
                if settle_s > 0.0:
                    time.sleep(settle_s)
                return {
                    "ok": True,
                    "button": button,
                    "woke": True,
                    "attempts": attempts,
                    "elapsed_s": round(time.monotonic() - started, 3),
                    "detail": f"device woke after {attempts} probe attempt(s)",
                }
            remaining = deadline - time.monotonic()
            if remaining <= 0.0:
                break
            time.sleep(min(_AWAKE_POLL_INTERVAL, remaining))

        return {
            "ok": False,
            "button": button,
            "woke": False,
            "attempts": attempts,
            "elapsed_s": round(time.monotonic() - started, 3),
            "detail": f"device still idle/blank after {timeout_s}s",
        }

    def _step_assert_nonblank(self, step: dict[str, Any]) -> dict[str, Any]:
        name = step.get("screenshot")
        if name is not None:
            path = self._shots.get(str(name))
            if path is None:
                return {
                    "ok": False,
                    "detail": f"no screenshot named {name!r}; take one first "
                    f"(known: {', '.join(sorted(self._shots)) or 'none'})",
                }
        elif step.get("path"):
            path = Path(str(step["path"]))
        else:
            return {"ok": False, "detail": "assert_nonblank requires 'screenshot' or 'path'"}

        nonblank, detail = check_png_nonblank(path)
        return {
            "ok": nonblank,
            "screenshot": str(name) if name else str(path),
            "detail": detail,
        }


def run_scenario_file(
    scenario_path: str | Path,
    client: SafeSSHClient,
    profile: DeviceProfile,
    hold_delay: float = 0.05,
) -> dict[str, Any]:
    """Convenience: load a scenario file and run it, cleaning up after."""
    scenario = load_scenario(scenario_path)
    output_dir = Path(scenario["output_dir"]) if scenario.get("output_dir") else None
    runner = ScenarioRunner(
        client, profile, hold_delay=hold_delay, output_dir=output_dir
    )
    try:
        return runner.run_scenario(scenario)
    finally:
        runner.cleanup()
