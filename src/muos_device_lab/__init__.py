"""muos-device-lab - remote E2E QA harness for muOS Linux handhelds."""

from .profiles import (
    DeviceProfile,
    EventSpec,
    get_profile,
    list_profiles,
    load_profile_file,
    parse_button_spec,
)
from .runner import ScenarioRunner, check_png_nonblank, load_scenario, run_scenario_file
from .ssh import CompletedResult, SafeSSHClient, SSHError

__version__ = "0.1.1"

__all__ = [
    "CompletedResult",
    "DeviceProfile",
    "EventSpec",
    "SafeSSHClient",
    "ScenarioRunner",
    "SSHError",
    "check_png_nonblank",
    "get_profile",
    "list_profiles",
    "load_profile_file",
    "load_scenario",
    "parse_button_spec",
    "run_scenario_file",
    "__version__",
]
