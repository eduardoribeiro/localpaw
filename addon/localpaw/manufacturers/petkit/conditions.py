"""PetKit readings, as the notification layer's conditions (ADR-0019, slice 4).

The rules are the device cards' own (`cards.ALERT_RULES`): the same entities, tripped the same way, so a card that
says "Needs attention" and a message that says why can never disagree, and `food_low` stays out for the reason given
there (its raw `state.food` is not documented as low-when-set). A reading that is absent yields nothing: unknown is
neither "fine" nor "alert". A message holds the device's name, what is wrong and the time, never a payload.
"""
from __future__ import annotations

from typing import Any

from localpaw.manufacturers.petkit.cards import ALERT_RULES, fired
from localpaw.notifications.conditions import Condition, Severity

#: card rule key -> (kind, severity, title, what a message says)
KINDS: dict[str, tuple[str, Severity, str, str]] = {
    "waste_bin": ("waste_full", Severity.WARNING, "Waste bin full", "its waste bin is full"),
    "hopper1_level": ("low_food", Severity.WARNING, "Low food", "hopper 1 is empty"),
    "hopper2_level": ("low_food", Severity.WARNING, "Low food", "hopper 2 is empty"),
    "hopper_level": ("low_food", Severity.WARNING, "Low food", "its hopper is empty"),
    "water_lack": ("low_water", Severity.WARNING, "Low water", "needs water"),
    "replace_filter": ("filter_due", Severity.WARNING, "Filter due", "its filter needs replacing"),
    "low_battery": ("battery_low", Severity.WARNING, "Battery low", "its battery is low"),
    "liquid_lack": ("low_liquid", Severity.WARNING, "Liquid low", "is low on liquid"),
    # The Bluetooth fountains' own keys (LPW-241). A breakdown is a fault: off until chosen, like every kind not listed in
    # ADR-0019 section 3.
    "ctw3_water_lack": ("low_water", Severity.WARNING, "Low water", "needs water"),
    "w5_water_missing": ("low_water", Severity.WARNING, "Low water", "needs water"),
    "ctw3_filter_warn": ("filter_due", Severity.WARNING, "Filter due", "its filter needs replacing"),
    "w5_filter_warn": ("filter_due", Severity.WARNING, "Filter due", "its filter needs replacing"),
    "ctw3_low_battery": ("battery_low", Severity.WARNING, "Battery low", "its battery is low"),
    "ctw3_breakdown": ("fault", Severity.PROBLEM, "Fault", "reports a breakdown"),
    "w5_breakdown": ("fault", Severity.PROBLEM, "Fault", "reports a breakdown"),
}


def conditions(manufacturer_id: str, name: str, entities: list[dict[str, Any]]) -> list[Condition]:
    """One condition per kind the entities can tell (a kind two hoppers share is active if either is)."""
    by_key = {e["key"]: e for e in entities}
    state: dict[str, tuple[bool, list[str]]] = {}
    for key, mode, _level, _text in ALERT_RULES:
        entity, spec = by_key.get(key), KINDS.get(key)
        if entity is None or spec is None or entity.get("value") is None:
            continue
        _, reasons = state.setdefault(spec[0], (False, []))
        if fired(mode, entity.get("value")):
            state[spec[0]] = (True, [*reasons, spec[3]])
    out: list[Condition] = []
    for key, *_rest in ALERT_RULES:
        spec = KINDS.get(key)
        if spec is None or spec[0] not in state:
            continue
        kind = spec[0]
        if any(c.kind == kind for c in out):
            continue
        active, reasons = state[kind]
        out.append(Condition("petkit", manufacturer_id, name, kind, active, spec[1], f"{name}: {spec[2]}",
                             f"{name}: {' and '.join(reasons)}." if active else f"{name}: {spec[2].lower()} cleared."))
    return out


def offline(manufacturer_id: str, name: str, *, seen: bool, stale: bool) -> list[Condition]:
    """Offline, only for a device that has been heard from at least once (`seen`); `stale` is
    `devices.liveness.device_is_stale`, so a device that moved to MQTT is never called offline for it."""
    if not seen:
        return []
    return [Condition("petkit", manufacturer_id, name, "offline", stale, Severity.PROBLEM, f"{name}: offline",
                      f"{name} has stopped reporting.")]
