"""Whether a device has gone quiet.

Lives in `devices/` because it reads only the `Device` and is needed by anything that
judges liveness (the HA publisher's offline watchdog today), not by Home Assistant.
"""
from __future__ import annotations

from localpaw.devices.base import Device


def device_is_stale(device: Device, now: float, timeout: int) -> bool:
    """True if the device hasn't been heard from within `timeout` seconds.

    A freshly-created device that has never reported (last_seen == 0) is not
    considered stale until it has been seen at least once.

    `last_mqtt` counts as contact, and has to: a device that gets onto the
    broker stops polling the HTTP heartbeat altogether, so judging it on HTTP
    alone marks the healthiest devices offline and — worse — clears
    `mqtt_connected` below, sending their commands to a queue that is never
    drained again.
    """
    last_seen = max(device.last_heartbeat, device.last_state_report,
                    device.last_seen, device.last_mqtt)
    if last_seen <= 0:
        return False
    return (now - last_seen) > timeout
