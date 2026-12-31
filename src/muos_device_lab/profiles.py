"""Device profiles: map logical button names to muOS evemu event sequences.

Each logical button (``A``, ``B``, ``UP``, ...) maps to the ordered list of
``EventSpec`` objects that presses and releases it on the device input node:

* ``EV_KEY`` buttons  -> ``[value 1, value 0]`` (press, release)
* ``EV_ABS`` hat axes -> ``[axis value, 0]``    (deflect, re-centre)

Custom profiles can also describe buttons as strings (see
``parse_button_spec``)::

    "BTN_EAST"           -> EV_KEY press/release
    "ABS_HAT0X:-1"       -> EV_ABS hat axis pressed, then re-centred
    "EV_ABS:ABS_HAT0Y:1" -> same, with explicit event type
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace

EV_KEY = "EV_KEY"
EV_ABS = "EV_ABS"


@dataclass(frozen=True)
class EventSpec:
    """A single evemu event: event type, code and value."""

    ev_type: str
    code: str
    value: int

    def __post_init__(self) -> None:
        if self.ev_type not in (EV_KEY, EV_ABS):
            raise ValueError(f"ev_type must be {EV_KEY} or {EV_ABS}, got {self.ev_type!r}")
        if not self.code:
            raise ValueError("event code must not be empty")

    def to_argv(self, device: str) -> list[str]:
        """Return the ``evemu-event`` argv that emits this event."""
        return [
            "evemu-event",
            device,
            "--type",
            self.ev_type,
            "--code",
            self.code,
            "--value",
            str(self.value),
            "--sync",
        ]

    def describe(self) -> str:
        return f"{self.ev_type}:{self.code}={self.value}"


def key_button(code: str) -> list[EventSpec]:
    """Press/release sequence for an EV_KEY button."""
    return [EventSpec(EV_KEY, code, 1), EventSpec(EV_KEY, code, 0)]


def hat_button(axis: str, pressed_value: int) -> list[EventSpec]:
    """Deflect/re-centre sequence for an EV_ABS hat axis."""
    return [EventSpec(EV_ABS, axis, pressed_value), EventSpec(EV_ABS, axis, 0)]


def parse_button_spec(spec: str) -> list[EventSpec]:
    """Parse a textual button spec into an EventSpec list.

    Accepted forms::

        "BTN_EAST"            -> EV_KEY BTN_EAST press/release
        "ABS_HAT0X:-1"        -> EV_ABS ABS_HAT0X -1 then 0
        "EV_ABS:ABS_HAT0Y:1"  -> explicit event type
    """
    parts = [p.strip() for p in spec.split(":") if p.strip()]
    if not parts:
        raise ValueError(f"empty button spec in {spec!r}")

    if len(parts) == 1:
        return key_button(parts[0])

    if len(parts) == 2:
        first, second = parts
        if first.upper() in ("KEY", "EV_KEY"):
            return key_button(second)
        if first.upper().startswith("ABS_"):
            return hat_button(first, int(second))
        raise ValueError(f"unknown event type {first!r} in spec {spec!r}")

    if len(parts) == 3:
        ev_type, code, value = parts
        if ev_type.upper() in ("KEY", "EV_KEY"):
            val = int(value)
            return [EventSpec(EV_KEY, code, val), EventSpec(EV_KEY, code, 0)]
        if ev_type.upper() in ("ABS", "EV_ABS"):
            return hat_button(code, int(value))
        raise ValueError(f"unknown event type {ev_type!r} in spec {spec!r}")

    raise ValueError(f"too many fields in button spec {spec!r}")


@dataclass(frozen=True)
class DeviceProfile:
    """Everything the harness needs to drive one muOS handheld over SSH."""

    name: str
    input_device: str
    resolution: tuple[int, int]
    screen_cmd: str
    buttons: Mapping[str, list[EventSpec]]

    @property
    def width(self) -> int:
        return self.resolution[0]

    @property
    def height(self) -> int:
        return self.resolution[1]

    def resolve_button(self, name: str) -> list[EventSpec]:
        """Resolve a logical button name (case-insensitive) to its spec list."""
        key = name.strip().upper()
        if key not in self.buttons:
            available = ", ".join(sorted(self.buttons))
            raise KeyError(
                f"unknown button {name!r} for profile {self.name!r} "
                f"(available: {available})"
            )
        return self.buttons[key]

    def known_buttons(self) -> list[str]:
        return sorted(self.buttons)

    def describe(self) -> str:
        return (
            f"{self.name}: {self.width}x{self.height} "
            f"input={self.input_device} screen={self.screen_cmd}"
        )


def _rg40xx_h() -> DeviceProfile:
    """Anbernic RG40XX H (Allwinner H700) - verified profile."""
    return DeviceProfile(
        name="rg40xx-h",
        input_device="/dev/muinput/h700-source",
        resolution=(640, 480),
        screen_cmd="/opt/muos/script/web/screen.sh",
        buttons={
            "A": key_button("BTN_EAST"),
            "B": key_button("BTN_SOUTH"),
            "X": key_button("BTN_NORTH"),
            "Y": key_button("BTN_WEST"),
            "START": key_button("BTN_START"),
            "SELECT": key_button("BTN_SELECT"),
            "MENU": key_button("BTN_MODE"),
            "L1": key_button("BTN_TL"),
            "R1": key_button("BTN_TR"),
            "UP": hat_button("ABS_HAT0Y", -1),
            "DOWN": hat_button("ABS_HAT0Y", 1),
            "LEFT": hat_button("ABS_HAT0X", -1),
            "RIGHT": hat_button("ABS_HAT0X", 1),
        },
    )


def _rg35xx_plus() -> DeviceProfile:
    """Anbernic RG35XX Plus - starting template; verify the input node on
    device (``evemu-device`` / ``ls /dev/input/``) before relying on it."""
    return DeviceProfile(
        name="rg35xx-plus",
        input_device="/dev/input/event0",
        resolution=(640, 480),
        screen_cmd="/opt/muos/script/web/screen.sh",
        buttons={
            "A": key_button("BTN_EAST"),
            "B": key_button("BTN_SOUTH"),
            "X": key_button("BTN_NORTH"),
            "Y": key_button("BTN_WEST"),
            "START": key_button("BTN_START"),
            "SELECT": key_button("BTN_SELECT"),
            "MENU": key_button("BTN_MODE"),
            "L1": key_button("BTN_TL"),
            "R1": key_button("BTN_TR"),
            "UP": hat_button("ABS_HAT0Y", -1),
            "DOWN": hat_button("ABS_HAT0Y", 1),
            "LEFT": hat_button("ABS_HAT0X", -1),
            "RIGHT": hat_button("ABS_HAT0X", 1),
        },
    )


_BUILTIN_PROFILES: dict[str, DeviceProfile] = {}


def _register(profile: DeviceProfile) -> None:
    _BUILTIN_PROFILES[profile.name] = profile


_register(_rg40xx_h())
_legacy = _rg40xx_h()
_register(replace(
    _legacy,
    name="rg40xx-h-supernova-2612",
    buttons={**_legacy.buttons, "A": key_button("BTN_SOUTH"), "B": key_button("BTN_EAST")},
))
_register(replace(
    _legacy,
    name="rg40xx-h-andromeda-2606",
    buttons={
        **_legacy.buttons,
        "A": key_button("BTN_EAST"),
        "B": key_button("BTN_SOUTH"),
    },
))
_register(_rg35xx_plus())


def list_profiles() -> dict[str, DeviceProfile]:
    """All built-in profiles, keyed by name."""
    return dict(_BUILTIN_PROFILES)


def get_profile(name: str) -> DeviceProfile:
    """Look up a built-in profile by name (case-insensitive)."""
    key = name.strip().lower()
    for profile in _BUILTIN_PROFILES.values():
        if profile.name.lower() == key:
            return profile
    available = ", ".join(sorted(_BUILTIN_PROFILES))
    raise KeyError(f"unknown profile {name!r} (built-ins: {available})")


def load_profile_file(path: str, fallback_name: str | None = None) -> DeviceProfile:
    """Load a custom profile from a JSON file.

    Schema::

        {
          "name": "my-device",
          "input_device": "/dev/input/event1",
          "resolution": [640, 480],
          "screen_cmd": "/opt/muos/script/web/screen.sh",
          "buttons": {"A": "BTN_EAST", "UP": "ABS_HAT0Y:-1", ...}
        }
    """
    import json
    from pathlib import Path

    data = json.loads(Path(path).read_text(encoding="utf-8"))
    buttons = {
        str(btn).upper(): parse_button_spec(str(spec))
        for btn, spec in (data.get("buttons") or {}).items()
    }
    resolution = data.get("resolution") or [640, 480]
    return DeviceProfile(
        name=data.get("name") or fallback_name or Path(path).stem,
        input_device=data["input_device"],
        resolution=(int(resolution[0]), int(resolution[1])),
        screen_cmd=data.get("screen_cmd", "/opt/muos/script/web/screen.sh"),
        buttons=buttons,
    )
