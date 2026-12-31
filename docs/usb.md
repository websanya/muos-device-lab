# USB host snapshots

`usb-snapshot` records a point-in-time inventory of the USB host state on the handheld over SSH. It tells you which devices the host bus saw at capture time. It does not run tests, and a snapshot does not decide whether a test passed.

## Disconnect charging first

When the handheld draws charging power through the OTG port, the host bus can stay unpowered or enumerate unstably, and a working peripheral can look missing. Disconnect the charger before attaching a USB peripheral to the OTG port, and keep it disconnected for the whole capture sequence.

## Capture phases

Use a known low-power USB device with a known VID:PID, and replace `1234:abcd` with the peripheral VID:PID in every command.

```bash
muos-device-lab usb-snapshot --target 1234:abcd --phase before
# attach the peripheral to the OTG port now
muos-device-lab usb-snapshot --target 1234:abcd --phase connected
# wait 30 seconds, then run the connected phase again
muos-device-lab usb-snapshot --target 1234:abcd --phase connected
# detach the peripheral now
muos-device-lab usb-snapshot --target 1234:abcd --phase after
```

| Phase | When to run | Meaning |
| :--- | :--- | :--- |
| `before` | Before attaching | Baseline without the peripheral |
| `connected` | Immediately after attaching | First look at enumeration |
| `connected` | After 30 seconds | Catches slow enumeration or re-enumeration |
| `after` | After detaching | Bus returned to baseline |

Compare the JSON reports. The target should be absent in `before`, present in both `connected` snapshots, and absent again in `after`.

## Reading the statuses

- `present`: the target VID:PID was observed on the host bus.
- `not_enumerated`: the observation completed, but the target was not observed.
- `no_active_host_bus`: no host bus was active at capture time, so nothing could be observed.
- `source_unavailable`: the sysfs source was missing or incomplete.
- `transport_error`: the SSH transport failed, so the observation is incomplete.

`not_enumerated` means the target was not observed. `no_active_host_bus`, `source_unavailable`, and `transport_error` mean the observation is incomplete.

## What is read

The snapshot reads sysfs host controller state, UDC state, and role when sysfs exposes them. Device serial numbers and storage contents are not read.

## Boundaries

- A snapshot does not diagnose descriptor errors and does not verify the device function.
- `usb-snapshot` is a point-in-time host inventory taken over SSH around a connection event. [muos-observer](https://github.com/websanya/muos-observer) is the other side of the boundary: runtime telemetry such as playtime, Wrapped cards, and Battery Lab sleep tracking collected over time. Use snapshots to confirm bus-level presence, and muos-observer for long-term runtime data.
