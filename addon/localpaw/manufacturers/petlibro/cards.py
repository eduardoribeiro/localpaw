"""A Petlibro device as a card for the Devices page (the shape `web/api/cards.py` returns for the others)."""
from __future__ import annotations

from typing import Any

from localpaw.manufacturers.petlibro import families, plans, protocol

#: The model code to the product's name, as far as the reference names it.
NAMES = {
    "PLWF106": "Dockstream 2 fountain", "PLWF116": "Dockstream 2 Cordless", "PLWF305": "Dockstream RFID fountain",
    "PLAF301": "One RFID feeder", "PLAF103": "Granary feeder", "PLAF109": "Polar wet-food feeder",
    "PLAF203": "Granary camera feeder", "PLAF108": "Air feeder",
}

#: The readings a card shows, in order: key, label, unit. Each is shown only when the device has reported it.
FACTS = [("water_grams", "Water", "g"), ("battery_percent", "Battery", "%"), ("pump_on", "Pump", ""),
         ("light_on", "Light", "")]


def _fact(key: str, label: str, unit: str, value: Any) -> dict[str, Any]:
    if isinstance(value, bool):
        return {"key": key, "name": label, "value": "on" if value else "off", "unit": "",
                "component": "sensor"}
    return {"key": key, "name": label, "value": round(value) if isinstance(value, float) else value,
            "unit": unit, "component": "sensor"}


def card(dev: dict[str, Any]) -> dict[str, Any]:
    """`dev` is one entry of `PetlibroRuntime.devices()`."""
    model = dev["model"] or protocol.model_for_serial(dev["serial"]) or ""
    readings = dev.get("readings") or {}
    alerts: list[dict[str, str]] = []
    if readings.get("low_water"):  # derived: the scale is below the device's own level (inferred)
        alerts.append({"level": "warn", "text": "Low water", "key": "low_water"})
    online = bool(dev["online"])
    if not online:
        status = {"level": "bad", "text": "Offline" if dev.get("last_seen") else "Waiting for it to connect"}
    elif alerts:
        status = {"level": alerts[0]["level"], "text": "Needs attention"}
    else:
        status = {"level": "ok", "text": "Online"}
    facts = [_fact(k, label, unit, readings[k]) for k, label, unit in FACTS if k in readings][:2]
    return {
        "id": dev["serial"], "kind": "petlibro", "type": model.lower(),
        "category": family.category if (family := families.family_of(model)) else "feeder",
        "name": NAMES.get(model, "Petlibro device"), "online": online, "status": status, "alerts": alerts,
        "facts": facts, "actions": [], "via": "Local, through LocalPaw's Petlibro broker (experimental)",
        "last_seen": dev.get("last_seen"), "children": [],
        "petlibro": {"software": dev.get("software", ""), "hardware": dev.get("hardware", ""),
                     "rssi": dev.get("rssi"), "readings": readings, "history_id": dev.get("history_id"), "enrolled": dev.get("enrolled", False),
                     # How many portions Feed Now may ask for; 0 when the model has no known range (no button).
                     "feed_limit": plans.PORTION_LIMITS.get(model, 0)},
    }
