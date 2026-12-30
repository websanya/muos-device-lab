"""Read-only USB inventory with an explicit target and no serial numbers."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from .ssh import SafeSSHClient

# Only fixed sysfs attributes are read. Device names are USB topology paths.
_SNAPSHOT = r'''if [ ! -d /sys/bus/usb/devices ] || [ ! -r /sys/bus/usb/devices ]; then
  printf 'SOURCE\tunavailable\n'; exit 0
fi
printf 'SOURCE\tavailable\n'
for d in /sys/bus/usb/devices/*; do
  [ -L "$d" ] || [ -e "$d" ] || continue
  case "${d##*/}" in *:*) continue ;; esac
  if [ ! -r "$d/idVendor" ] || [ ! -r "$d/idProduct" ]; then
    printf 'ERROR\tdevice-unreadable\n'; continue
  fi
  read -r vendor < "$d/idVendor" || { printf 'ERROR\tdevice-unreadable\n'; continue; }
  read -r product < "$d/idProduct" || { printf 'ERROR\tdevice-unreadable\n'; continue; }
  class=-; speed=-
  [ ! -r "$d/bDeviceClass" ] || read -r class < "$d/bDeviceClass"
  [ ! -r "$d/speed" ] || read -r speed < "$d/speed"
  printf 'DEVICE\t%s\t%s\t%s\t%s\t%s\n' "${d##*/}" "$vendor" "$product" "$class" "$speed"
done
for f in /sys/class/usb_role/*/role; do
  [ -e "$f" ] || continue
  if [ ! -r "$f" ] || ! read -r value < "$f"; then
    printf 'ERROR\trole-unreadable\n'; continue
  fi
  d=${f%/role}; printf 'ROLE\t%s\t%s\n' "${d##*/}" "$value"
done
for f in /sys/class/udc/*/state; do
  [ -e "$f" ] || continue
  if [ ! -r "$f" ] || ! read -r value < "$f"; then
    printf 'ERROR\tudc-unreadable\n'; continue
  fi
  d=${f%/state}; printf 'UDC\t%s\t%s\n' "${d##*/}" "$value"
done'''

_HEX4 = re.compile(r"[0-9a-fA-F]{4}\Z")
_TOPOLOGY = re.compile(r"(?:usb[0-9]+|[0-9]+-[0-9]+(?:\.[0-9]+)*)\Z")
_CONTROLLER = re.compile(r"[A-Za-z0-9_.:-]{1,128}\Z")
_SPEED = re.compile(r"(?:[0-9]{1,7}(?:\.[0-9]{1,3})?|unknown|-)\Z")


def usb_snapshot(client: SafeSSHClient, target: str, phase: str) -> dict[str, Any]:
    """Collect one snapshot. A snapshot alone never marks a USB test as passed."""
    if not re.fullmatch(r"[0-9a-fA-F]{4}:[0-9a-fA-F]{4}", target):
        raise ValueError("USB target must be VID:PID using four hexadecimal digits each")
    if phase not in ("before", "connected", "after"):
        raise ValueError("invalid USB snapshot phase")
    result = client.run(_SNAPSHOT)
    report: dict[str, Any] = {
        "phase": phase, "target": target.lower(), "status": "source_unavailable",
        "observed_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "devices": [], "roles": [], "udc": [], "role_status": "unknown", "udc_status": "unknown",
    }
    if result.exit_code in (124, 255):
        report["status"] = "transport_error"
        return report
    if not result.ok or len(result.stdout) > 65536:
        return report
    lines = result.stdout.splitlines()
    if not lines or lines[0] != "SOURCE\tavailable":
        return report
    for line in lines[1:]:
        parts = line.split("\t")
        if len(parts) == 6 and parts[0] == "DEVICE":
            _, port, vendor, product, device_class, speed = parts
            if not (_TOPOLOGY.fullmatch(port) and _HEX4.fullmatch(vendor)
                    and _HEX4.fullmatch(product)
                    and re.fullmatch(r"(?:[0-9a-fA-F]{2}|-)", device_class)
                    and _SPEED.fullmatch(speed)):
                return report
            report["devices"].append({"port": port, "vid": vendor.lower(), "pid": product.lower(),
                                      "class": device_class.lower(), "speed_mbps": speed})
        elif parts == ["ERROR", "role-unreadable"]:
            report["role_status"] = "read_error"
        elif parts == ["ERROR", "udc-unreadable"]:
            report["udc_status"] = "read_error"
        elif len(parts) == 3 and parts[0] in ("ROLE", "UDC"):
            kind, controller, value = parts
            key = "role_status" if kind == "ROLE" else "udc_status"
            if not (_CONTROLLER.fullmatch(controller) and
                    re.fullmatch(r"[a-zA-Z0-9 _-]{1,32}", value)):
                report[key] = "read_error"
                continue
            if report[key] != "read_error":
                report[key] = "available"
            report["roles" if kind == "ROLE" else "udc"].append(
                {"controller": controller, "state": value}
            )
        else:
            return report
    if not any(item["port"].startswith("usb") for item in report["devices"]):
        report["status"] = "no_active_host_bus"
        return report
    target_vid, target_pid = target.lower().split(":")
    matches = [item["port"] for item in report["devices"]
               if item["vid"] == target_vid and item["pid"] == target_pid]
    report["matching_ports"] = matches
    report["status"] = "present" if matches else "not_enumerated"
    return report
