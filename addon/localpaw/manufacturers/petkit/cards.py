"""What a device card shows: the urgent thing, the facts, and the actions that answer it.

The panel's Devices page is a grid of cards. A card leads with whatever needs the
owner's attention (a full waste bin, an empty hopper) and offers the one or two
actions that answer it (Scoop; Feed 1 and Feed 2), with a couple of facts below.

Everything here is a pure function over entity dicts (the shape `/api/devices/{id}`
already returns, resolved `value` included), so it is testable without a server and
the panel carries no PetKit knowledge of its own. Each rule names an entity key that
exists today; a key a model does not publish is skipped, never guessed.

Only readings whose meaning is stated by their own entity definition raise an alert.
`food_low` is left out on purpose: its raw `state.food` is not documented as low-when-set
anywhere we can check, and an alert that fires the wrong way round is worse than none.
"""
from __future__ import annotations

from typing import Any

from localpaw.utils.const import (
    DEVICE_TYPES_FEEDER,
    DEVICE_TYPES_LITTER,
    DEVICE_TYPES_PURIFIER,
    DEVICE_TYPES_WATER_FOUNTAIN,
)

LEVEL_OK, LEVEL_WARN, LEVEL_BAD = "ok", "warn", "bad"


def category_of(device_type: str) -> str:
    """`litter`, `feeder`, `fountain`, `purifier`, or `other` for a codename nobody claims."""
    if device_type in DEVICE_TYPES_LITTER:
        return "litter"
    if device_type in DEVICE_TYPES_FEEDER:
        return "feeder"
    if device_type in DEVICE_TYPES_WATER_FOUNTAIN:
        return "fountain"
    if device_type in DEVICE_TYPES_PURIFIER:
        return "purifier"
    return "other"


#: (entity key, when it fires, level, text). `set` fires on a truthy reading, `zero`
#: on an enum reading of 0, which the hopper entities define as "Empty".
ALERT_RULES: tuple[tuple[str, str, str, str], ...] = (
    ("waste_bin", "set", LEVEL_BAD, "Waste bin full"),
    ("hopper1_level", "zero", LEVEL_WARN, "Hopper 1 is empty"),
    ("hopper2_level", "zero", LEVEL_WARN, "Hopper 2 is empty"),
    ("hopper_level", "zero", LEVEL_WARN, "Hopper is empty"),
    ("water_lack", "set", LEVEL_BAD, "Water is low"),
    ("replace_filter", "set", LEVEL_WARN, "Replace the filter"),
    ("low_battery", "set", LEVEL_WARN, "Battery is low"),
    ("liquid_lack", "set", LEVEL_WARN, "Liquid is low"),
    # The Bluetooth fountains (CTW3, W5) publish their own entity keys for the same facts; without these a CTW3 never
    # showed "Needs attention" and never produced a notification (LPW-241).
    ("ctw3_water_lack", "set", LEVEL_BAD, "Water is low"),
    ("w5_water_missing", "set", LEVEL_BAD, "Water is low"),
    ("ctw3_filter_warn", "set", LEVEL_WARN, "Replace the filter"),
    ("w5_filter_warn", "set", LEVEL_WARN, "Replace the filter"),
    ("ctw3_low_battery", "set", LEVEL_WARN, "Battery is low"),
    ("ctw3_breakdown", "set", LEVEL_BAD, "Fountain reports a breakdown"),
    ("w5_breakdown", "set", LEVEL_BAD, "Fountain reports a breakdown"),
)

#: The actions a card offers per category, most useful first. The first two that the
#: device really has (a button entity the command table knows) are shown.
ACTION_PRIORITY: dict[str, tuple[str, ...]] = {
    "litter": ("cleaning_start", "deodorize", "dump_litter"),
    "feeder": ("feed_hopper_1", "feed_hopper_2", "feed"),
    "fountain": ("reset_filter", "pause_fountain", "resume_fountain"),
    "purifier": (),
}
#: Shorter labels than the entity name, for a card's two buttons.
ACTION_LABELS = {"feed_hopper_1": "Feed 1", "feed_hopper_2": "Feed 2", "cleaning_start": "Scoop"}

#: The facts a card shows, per category, in order; the first two present are used.
FACT_PRIORITY: dict[str, tuple[str, ...]] = {
    "litter": ("last_visit", "litter_percent", "used_times"),
    "feeder": ("last_feed", "times_dispensed", "food_bowl_pct"),
    "fountain": ("filter_percent", "battery", "drink_times"),
    "purifier": ("humidity", "liquid", "battery"),
}


def _truthy(value: Any) -> bool:
    return value not in (None, "", 0, "0", False, "false", "off", "OFF")


def fired(mode: str, value: Any) -> bool:
    """Whether a reading trips a rule: `set` on a truthy value, `zero` on an enum reading of exactly 0."""
    return _truthy(value) if mode == "set" else (value is not None and str(value) in ("0", "0.0"))


def alerts_for(entities: list[dict[str, Any]]) -> list[dict[str, str]]:
    """The urgent things, worst first. A key the device does not publish never fires."""
    by_key = {e["key"]: e for e in entities}
    out: list[dict[str, str]] = []
    for key, mode, level, text in ALERT_RULES:
        ent = by_key.get(key)
        if ent is None:
            continue
        value = ent.get("value")
        if fired(mode, value):
            out.append({"level": level, "text": text, "key": key})
    out.sort(key=lambda a: a["level"] != LEVEL_BAD)
    return out


def facts_for(category: str, entities: list[dict[str, Any]], limit: int = 2) -> list[dict[str, Any]]:
    """Up to `limit` readings, entity-shaped so the panel renders them like any other value."""
    by_key = {e["key"]: e for e in entities}
    picked = [by_key[k] for k in FACT_PRIORITY.get(category, ()) if k in by_key]
    return [{k: e.get(k) for k in ("key", "name", "value", "unit", "device_class", "component",
                                   "options", "option_values")} for e in picked[:limit]]


def actions_for(category: str, entities: list[dict[str, Any]], known_actions: set[str] | frozenset[str],
                destructive: set[str] | frozenset[str] = frozenset(),
                prompts: dict[str, str] | None = None, limit: int = 2) -> list[dict[str, Any]]:
    """The first `limit` quick actions this device really has, with the confirmation it needs."""
    buttons = {e["key"]: e for e in entities if e.get("component") == "button"}
    out: list[dict[str, Any]] = []
    for key in ACTION_PRIORITY.get(category, ()):
        if key in buttons and key in known_actions:
            out.append({"key": key, "label": ACTION_LABELS.get(key, buttons[key]["name"]),
                        "destructive": key in destructive, "prompt": (prompts or {}).get(key)})
        if len(out) >= limit:
            break
    return out


def status_for(online: bool, alerts: list[dict[str, str]]) -> dict[str, str]:
    """One badge: offline beats everything, then attention, then fine."""
    if not online:
        return {"level": LEVEL_BAD, "text": "Offline"}
    if alerts:
        return {"level": alerts[0]["level"], "text": "Needs attention"}
    return {"level": LEVEL_OK, "text": "Online"}
