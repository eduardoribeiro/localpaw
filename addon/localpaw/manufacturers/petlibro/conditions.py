"""Petlibro readings, as the notification layer's conditions (ADR-0019).

Every condition the device can be in is reported either way (`active` True or False) so the layer can tell
"cleared" from "never seen". A reading that is absent yields nothing: unknown is not "fine" and not "alert".
"""
from __future__ import annotations

from typing import Any

from localpaw.notifications.conditions import Condition, Severity

#: reading key -> (kind, severity, title, message)
_READINGS: tuple[tuple[str, str, Severity, str, str], ...] = (
    ("low_food", "low_food", Severity.WARNING, "Low food", "needs food"),
    ("low_water", "low_water", Severity.WARNING, "Low water", "needs water"),
    ("filter_due_soon", "filter_due", Severity.WARNING, "Filter due", "filter needs replacing soon"),
    ("cleaning_overdue", "cleaning_overdue", Severity.WARNING, "Cleaning overdue", "is due a clean"),
    ("desiccant_due", "desiccant_due", Severity.INFO, "Desiccant due", "desiccant pack needs replacing"),
    ("bowl_due", "bowl_due", Severity.INFO, "Bowl cleaning due", "food bowl needs cleaning"),
    ("housing_due", "housing_due", Severity.INFO, "Housing cleaning due", "housing needs cleaning"),
    ("food_due", "food_refill_due", Severity.INFO, "Food refill due", "food tank has not been refilled in a while"),
    ("door_open", "door_open", Severity.INFO, "Food door open", "food door is open"),
    ("door_jammed", "door_jammed", Severity.PROBLEM, "Food door jammed", "food door is jammed, something may be blocking it"),
    ("battery_low", "battery_low", Severity.WARNING, "Backup battery low", "backup battery is low"),
    ("waste_bin_full", "waste_full", Severity.WARNING, "Waste bin full", "waste bin is full"),
    ("waste_bin_missing", "waste_missing", Severity.WARNING, "Waste bin missing", "waste bin is missing"),
    ("litter_low", "litter_low", Severity.WARNING, "Litter low", "litter is low"),
    ("fault", "litter_fault", Severity.PROBLEM, "Fault", "reports a fault"),
    ("on_battery", "on_battery", Severity.INFO, "On battery power", "has lost mains power and runs on its backup battery"),
)


def conditions(dev: dict[str, Any]) -> list[Condition]:
    serial = str(dev.get("serial") or "")
    if not serial or not dev.get("enrolled", True):
        return []
    name = str((dev.get("settings") or {}).get("name") or dev.get("name")
               or f"{dev.get('model') or 'Petlibro'} {serial[-4:]}")
    out: list[Condition] = []
    readings = dev.get("readings") or {}
    for key, kind, severity, title, text in _READINGS:
        value = readings.get(key)
        if isinstance(value, bool):
            out.append(Condition("petlibro", serial, name, kind, value, severity, f"{name}: {title}",
                                 f"{name} {text}."))
    if dev.get("last_seen"):  # a device never heard from is not "offline", it is not here yet
        online = bool(dev.get("online"))
        out.append(Condition("petlibro", serial, name, "offline", not online, Severity.PROBLEM,
                             f"{name}: offline", f"{name} has stopped reporting."))
    return out
