"""Whether a parent can pass a write on to its Bluetooth accessory right now.

One answer, read by every place that writes to an accessory or describes one:
the HA command router, the panel's command API, the relay itself, the card grid
and the availability the controls carry in Home Assistant. Each used to decide on
its own, and they disagreed: the panel refused a write to an accessory whose
parent was off MQTT, while the HA path published it to a topic nobody held,
waited out the link and the resends, and reported it delivered.

The facts behind it:

* A write is a `thing/service/ble` publish to the PARENT, so it reaches the
  accessory only while the parent holds an MQTT session with our broker. A
  publish to a topic with no subscriber raises nothing (AGENTS.md,
  `mqtt_connected`), so this has to be checked, not discovered.
* Readings do not need that. An HTTP-only ESP32 parent relays them by itself as
  `dev_event_report` 53 (confirmed on a D4 with a CTW3, 2026-12-05), so an
  accessory behind one is READ-ONLY rather than unreachable.
* Stock ESP32 firmware never reaches our broker (`DEVICE_TYPES_ESP32`). For
  those parents the read-only state is permanent, and the honest message is
  different from the one for an embedded-Linux parent that is merely between
  sessions.
"""
from __future__ import annotations

from typing import Any

from localpaw.utils.const import DEVICE_TYPES_ESP32, device_display_name

#: The parent holds an MQTT session: readings and writes both work.
RELAY_FULL = "full"
#: An ESP32 parent on HTTP: it relays readings by itself, and no write can reach
#: the accessory through it.
RELAY_READINGS_ONLY = "readings_only"
#: An MQTT-capable parent that holds no session right now: writes resume when it
#: reconnects.
RELAY_NOT_ON_MQTT = "not_on_mqtt"
#: No registered parent at all.
RELAY_NO_PARENT = "no_parent"

#: The way forward for an accessory a parent cannot control. Kept in one place so
#: the panel, the logs and the docs say the same thing until ADR-0012 ships.
DIRECT_BLE_NOTE = ("To control it, reach it through a Bluetooth proxy instead: set the proxy "
                   "address in the add-on's Configuration, then Add device, Bluetooth proxy.")


def is_esp32_parent(parent: Any) -> bool:
    """Whether the parent is a plain-HTTP ESP32 model (see `DEVICE_TYPES_ESP32`)."""
    return bool(parent is not None
                and str(getattr(parent, "device_type", "") or "").lower() in DEVICE_TYPES_ESP32)


def relay_capability(parent: Any) -> str:
    """What this parent can do for its accessory right now; one of the RELAY_* values.

    Keyed on the live session rather than the model, so an ESP32 that someone
    has put on MQTT with modified firmware is treated as a full relay: that is
    the path localkit's "Bluetooth Proxy" for the T4 and D4 relies on.
    """
    if parent is None:
        return RELAY_NO_PARENT
    if getattr(parent, "mqtt_connected", False):
        return RELAY_FULL
    if is_esp32_parent(parent):
        return RELAY_READINGS_ONLY
    return RELAY_NOT_ON_MQTT


def write_blocked_reason(parent: Any) -> str | None:
    """Why a write to an accessory behind `parent` cannot be sent, or None if it can."""
    capability = relay_capability(parent)
    if capability == RELAY_FULL:
        return None
    if capability == RELAY_NO_PARENT:
        return "no registered device relays for this accessory"
    name = device_display_name(parent.device_type) or str(parent.device_type).upper()
    if capability == RELAY_READINGS_ONLY:
        return (f"{name} is an ESP32 device that talks to this add-on over HTTP only: it "
                f"passes on the accessory's readings, but it cannot pass on a command. "
                f"{DIRECT_BLE_NOTE}")
    return (f"{name} is not on MQTT right now, and an accessory can only be controlled "
            f"while its parent is")
