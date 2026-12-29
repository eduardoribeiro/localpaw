"""Petlibro devices in Home Assistant, as plain MQTT discovery: read-only sensors for now.

Everything here is derived from `PetlibroRuntime.devices()`; nothing is stored, and no entity is announced for a
reading the device has not sent. Controls (pump, light) come later, behind command receipts. The topics live under
`localpaw/petlibro/<serial>/`, which the PetKit command subscription (`localpaw/+/cmd/+`) never matches.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from localpaw.manufacturers.petlibro import clock, display, dockstream, families, feeder, luma, maintenance, plans, polar

log = logging.getLogger(__name__)

#: key in the readings -> (component, name, extra discovery fields). A key the device never sent gets no entity.
#: The first group is what every Petlibro device gets; each family adds its own below, in the order they are announced.
Entity = tuple[str, str, dict[str, Any]]
_CLOCK: dict[str, Entity] = {
    "clock_offset_s": ("sensor", "Clock offset", {"unit_of_measurement": "s", "entity_category": "diagnostic",
                                                  "state_class": "measurement", "icon": "mdi:clock-outline"}),
}
#: A feeder's own clock threshold (LPW-224): kept here, never sent; 0 means the default of 30 s.
_CLOCK_SETTING: dict[str, Entity] = {
    "clock_threshold_secs": ("number", "Clock correction threshold", {"min": 0, "max": 300, "step": 1, "mode": "box",
                                                                      "unit_of_measurement": "s",
                                                                      "entity_category": "config",
                                                                      "icon": "mdi:clock-alert-outline"}),
}
_SIGNAL: dict[str, Entity] = {
    "rssi": ("sensor", "Signal", {"device_class": "signal_strength", "unit_of_measurement": "dBm",
                                   "entity_category": "diagnostic", "state_class": "measurement"}),
}
_UPKEEP = (("desiccant", "Desiccant", "mdi:air-filter"), ("bowl", "Bowl cleaning", "mdi:bowl-outline"),
           ("food", "Food refill", "mdi:food-variant"),
           ("housing", "Housing cleaning", "mdi:spray-bottle"))
_UPKEEP_DONE = (("desiccant", "Desiccant replaced", "mdi:air-filter"), ("bowl", "Bowl cleaned", "mdi:bowl-outline"),
                ("food", "Food tank filled", "mdi:food-variant"),
                ("housing", "Housing cleaned", "mdi:spray-bottle"))
_FEEDER: dict[str, Entity] = {
    "battery_percent": ("sensor", "Battery", {"device_class": "battery", "unit_of_measurement": "%",
                                               "state_class": "measurement"}),
    "low_food": ("binary_sensor", "Low food", {"device_class": "problem", "icon": "mdi:food-off-outline"}),
    "door_open": ("binary_sensor", "Food door", {"device_class": "door"}),
    "door_jammed": ("binary_sensor", "Food door jammed", {"device_class": "problem", "icon": "mdi:door-closed-lock"}),
    "battery_low": ("binary_sensor", "Backup battery low", {"device_class": "battery"}),
    "on_ac_power": ("binary_sensor", "On AC power", {"device_class": "plug", "entity_category": "diagnostic"}),
    "on_battery": ("binary_sensor", "On battery power", {"device_class": "problem", "icon": "mdi:battery-alert"}),
    "next_meal": ("sensor", "Next meal", {"device_class": "timestamp", "icon": "mdi:clock-start"}),
    "last_fed": ("sensor", "Last fed", {"device_class": "timestamp", "icon": "mdi:food-drumstick"}),
    "last_feed_portions": ("sensor", "Last feed portions", {"state_class": "measurement", "icon": "mdi:scale"}),
    "last_feed_result": ("sensor", "Last feed result", {"icon": "mdi:check-circle-outline"}),
    "last_feed_source": ("sensor", "Last feed source", {"icon": "mdi:account-clock"}),
    "feed_step": ("sensor", "Feed step", {"icon": "mdi:progress-clock"}),
    "last_feed_plate": ("sensor", "Last feed plate", {"icon": "mdi:numeric"}),
    "feed_portions": ("number", "Feed portions", {"min": 1, "max": 12, "step": 1, "mode": "box",
                                                   "entity_category": "config", "icon": "mdi:food-drumstick"}),
    "feed_now": ("button", "Feed now", {"icon": "mdi:food-drumstick"}),
    # The Polar (early beta, LPW-109): plates and a lid, no portions. Every one is a deliberate press; see `polar.py`.
    "polar_serve_1": ("button", "Serve plate 1", {"icon": "mdi:numeric-1-box"}),
    "polar_serve_2": ("button", "Serve plate 2", {"icon": "mdi:numeric-2-box"}),
    "polar_serve_3": ("button", "Serve plate 3", {"icon": "mdi:numeric-3-box"}),
    "polar_stop": ("button", "Stop feed", {"icon": "mdi:stop-circle-outline"}),
    "polar_open": ("button", "Open lid", {"icon": "mdi:door-open"}),
    "polar_close": ("button", "Close lid", {"icon": "mdi:door-closed"}),
    "polar_plate": ("select", "Plate position", {"options": ["1", "2", "3", "unknown"], "icon": "mdi:rotate-3d-variant"}),
    "polar_unit": ("select", "Serve duration unit", {"options": ["not set", "seconds", "minutes"],
                                                     "entity_category": "config", "icon": "mdi:timer-cog-outline"}),
    "polar_duration": ("number", "Serve duration", {"min": 1, "max": 600, "step": 1, "mode": "box",
                                                    "entity_category": "config", "icon": "mdi:timer-outline"}),
    "send_plan": ("button", "Send feeding plan", {"entity_category": "config", "icon": "mdi:calendar-sync"}),
    # Both need a plan stored here, so they appear once there is one: pausing sends the feeder an empty plan, and only
    # a plan LocalPaw holds can be sent back.
    "schedules_on": ("switch", "Run schedules", {"icon": "mdi:calendar-check"}),
    "skip_next": ("switch", "Skip next feeding", {"icon": "mdi:calendar-remove"}),
    "volume": ("number", "Volume", {"min": 0, "max": 100, "step": 1, "mode": "slider", "icon": "mdi:volume-high",
                                    "entity_category": "config"}),
    "indicator_on": ("switch", "Indicator light", {"icon": "mdi:lightbulb"}),
    "display_on": ("switch", "Display", {"icon": "mdi:monitor"}),
    # The feeder never says what is on its display, so these show the last thing LocalPaw sent.
    "display_text": ("text", "Display text", {"min": 0, "max": display.MAX_TEXT, "icon": "mdi:text"}),
    "display_mode": ("select", "Display hours", {"options": list(feeder.HOURS_MODES), "entity_category": "config",
                                                 "icon": "mdi:clock-outline"}),
    "display_start": ("text", "Display on time", {"entity_category": "config", "min": 5, "max": 5,
                                                  "pattern": "^([01][0-9]|2[0-3]):[0-5][0-9]$", "icon": "mdi:weather-sunset-up"}),
    "display_end": ("text", "Display off time", {"entity_category": "config", "min": 5, "max": 5,
                                                 "pattern": "^([01][0-9]|2[0-3]):[0-5][0-9]$", "icon": "mdi:weather-sunset-down"}),
    "display_icon": ("select", "Display icon", {"options": [display.NO_ICON, *display.ICON_NAMES],
                                                "icon": "mdi:emoticon-outline"}),
    "display_animation": ("select", "Display animation", {"options": [display.NO_ANIMATION, *display.ANIMATION_NAMES],
                                                          "icon": "mdi:movie-open-outline"}),
    "sound_mode": ("select", "Sound hours", {"options": list(feeder.HOURS_MODES), "entity_category": "config",
                                             "icon": "mdi:volume-medium"}),
    "sound_start": ("text", "Sound on time", {"entity_category": "config", "min": 5, "max": 5,
                                               "pattern": "^([01][0-9]|2[0-3]):[0-5][0-9]$", "icon": "mdi:weather-sunset-up"}),
    "sound_end": ("text", "Sound off time", {"entity_category": "config", "min": 5, "max": 5,
                                              "pattern": "^([01][0-9]|2[0-3]):[0-5][0-9]$", "icon": "mdi:weather-sunset-down"}),
    "buttons_locked": ("switch", "Buttons lock", {"icon": "mdi:lock", "entity_category": "config"}),
    # Upkeep (the One RFID and the Granary): kept here, see `maintenance.FEEDER_ITEMS`.
    **{f"{item}_days": ("sensor", f"{label} days remaining",
                        {"unit_of_measurement": "d", "state_class": "measurement", "entity_category": "diagnostic",
                         "icon": icon})
       for item, label, icon in _UPKEEP},
    **{f"{item}_due": ("binary_sensor", f"{label} due", {"device_class": "problem", "icon": icon})
       for item, label, icon in _UPKEEP},
    **{f"mark_{item}": ("button", f"{done}", {"entity_category": "config", "icon": icon})
       for item, done, icon in _UPKEEP_DONE},
    **{f"{item}_interval_days": ("number", f"{label} interval",
                                 {"min": 1, "max": 365, "step": 1, "mode": "box", "unit_of_measurement": "d",
                                  "entity_category": "config", "icon": icon})
       for item, label, icon in _UPKEEP},
}
FOUNTAIN_ENTITIES: dict[str, Entity] = {
    "water_grams": ("sensor", "Water", {"device_class": "weight", "unit_of_measurement": "g",
                                         "state_class": "measurement", "icon": "mdi:water"}),
    "water_percent": ("sensor", "Water level", {"unit_of_measurement": "%", "state_class": "measurement",
                                                  "icon": "mdi:water-percent"}),
    "battery_percent": ("sensor", "Battery", {"device_class": "battery", "unit_of_measurement": "%",
                                               "state_class": "measurement"}),
    "water_today_ml": ("sensor", "Water today", {"unit_of_measurement": "mL", "state_class": "total_increasing",
                                                  "icon": "mdi:cup-water"}),
    "water_yesterday_ml": ("sensor", "Water yesterday", {"unit_of_measurement": "mL", "state_class": "measurement",
                                                          "icon": "mdi:cup-water"}),
    "drinks_today": ("sensor", "Drinks today", {"state_class": "total_increasing", "icon": "mdi:counter"}),
    "last_drink": ("sensor", "Last drink", {"device_class": "timestamp", "icon": "mdi:clock-outline"}),
    "last_drink_by": ("sensor", "Last drink by", {"icon": "mdi:cat"}),
    "last_drink_tag": ("sensor", "Last drink tag", {"entity_category": "diagnostic", "icon": "mdi:tag"}),
    "last_drink_s": ("sensor", "Last drink duration", {"device_class": "duration", "unit_of_measurement": "s",
                                                       "state_class": "measurement", "icon": "mdi:timer-outline"}),
    "last_drink_ml": ("sensor", "Last drink amount", {"unit_of_measurement": "mL", "state_class": "measurement",
                                                       "icon": "mdi:cup-water"}),
    "filter_days": ("sensor", "Filter days remaining", {"unit_of_measurement": "d", "state_class": "measurement",
                                                          "entity_category": "diagnostic", "icon": "mdi:air-filter"}),
    "filter_due_soon": ("binary_sensor", "Filter due soon", {"device_class": "problem", "icon": "mdi:air-filter"}),
    "cleaning_days": ("sensor", "Cleaning days remaining", {"unit_of_measurement": "d", "state_class": "measurement",
                                                              "entity_category": "diagnostic", "icon": "mdi:spray-bottle"}),
    "cleaning_overdue": ("binary_sensor", "Cleaning overdue", {"device_class": "problem", "icon": "mdi:spray-bottle"}),
    "mark_cleaned": ("button", "Mark cleaned", {"entity_category": "config", "icon": "mdi:spray-bottle"}),
    "reset_filter": ("button", "Reset filter", {"entity_category": "config", "icon": "mdi:air-filter"}),
    # Owner figures (LPW-228), kept here and never sent: 0 means the default applies.
    "water_ml": ("sensor", "Water remaining", {"unit_of_measurement": "mL", "state_class": "measurement",
                                               "icon": "mdi:water"}),
    "empty_weight_grams": ("number", "Empty container weight", {"min": 0, "max": 1500, "step": 1, "mode": "box",
                                                                "unit_of_measurement": "g", "entity_category": "config",
                                                                "icon": "mdi:scale"}),
    "low_water_grams": ("number", "Low water level", {"min": 0, "max": 5000, "step": 1, "mode": "box",
                                                      "unit_of_measurement": "g", "entity_category": "config",
                                                      "icon": "mdi:water-alert"}),
    "min_drink_grams": ("number", "Smallest drink counted", {"min": 0, "max": 100, "step": 1, "mode": "box",
                                                             "unit_of_measurement": "g", "entity_category": "config",
                                                             "icon": "mdi:cup-water"}),
    # Early beta (LPW-227): remove the water container first. The device's own answer is shown beside it.
    "calibrate_scale": ("button", "Calibrate scale", {"entity_category": "config", "icon": "mdi:scale-balance"}),
    "scale_calibration": ("sensor", "Scale calibration", {"entity_category": "diagnostic", "icon": "mdi:scale-balance"}),
    "filter_life_days": ("number", "Filter life", {"min": 1, "max": 365, "step": 1, "mode": "box",
                                                   "unit_of_measurement": "d", "entity_category": "config",
                                                   "icon": "mdi:air-filter"}),
    "cleaning_interval_days": ("number", "Cleaning interval", {"min": 1, "max": 365, "step": 1, "mode": "box",
                                                                "unit_of_measurement": "d",
                                                                "entity_category": "config",
                                                                "icon": "mdi:spray-bottle"}),
    "charging": ("binary_sensor", "Charging", {"device_class": "battery_charging"}),
    "on_ac_power": ("binary_sensor", "On AC power", {"device_class": "plug", "entity_category": "diagnostic"}),
    "pet_detected": ("binary_sensor", "Pet detected", {"device_class": "occupancy", "icon": "mdi:cat"}),
    "pump_on": ("switch", "Pump", {"icon": "mdi:pump"}),
    "light_on": ("switch", "Light", {"icon": "mdi:led-on"}),
    "flow_mode": ("select", "Flow mode", {"options": ["continuous", "intermittent"], "icon": "mdi:water-sync"}),  # `smart` is added where it exists, see `flow_options`
    "flow_on_min": ("number", "Flow on minutes", {"min": 1, "max": 1440, "step": 1, "mode": "box",
                                                  "unit_of_measurement": "min", "icon": "mdi:timer-play-outline"}),
    "flow_off_min": ("number", "Flow off minutes", {"min": 1, "max": 1440, "step": 1, "mode": "box",
                                                    "unit_of_measurement": "min", "icon": "mdi:timer-pause-outline"}),
    # 3.10.0 announced this as a read-only binary sensor; it is a switch now (like the pump and the light).
    "light_scheduled": ("switch", "Light schedule", {"icon": "mdi:lightbulb-clock"}),
    "light_start": ("text", "Light on time", {"entity_category": "config", "min": 5, "max": 5, "pattern": "^([01][0-9]|2[0-3]):[0-5][0-9]$",
                                              "icon": "mdi:weather-sunset-up"}),
    "light_end": ("text", "Light off time", {"entity_category": "config", "min": 5, "max": 5, "pattern": "^([01][0-9]|2[0-3]):[0-5][0-9]$",
                                             "icon": "mdi:weather-sunset-down"}),
    "low_water": ("binary_sensor", "Low water", {"device_class": "problem", "icon": "mdi:water-alert"}),
    "filter_due": ("sensor", "Filter due", {"device_class": "timestamp", "entity_category": "diagnostic",
                                             "icon": "mdi:air-filter"}),
    **_CLOCK, **_SIGNAL,
}
# The Luma litter box (early beta, status only, LPW-219). Nothing here can be written: there is no control.
_LITTERBOX: dict[str, Entity] = {
    "activity": ("sensor", "Activity", {"device_class": "enum", "options": list(luma.ACTIVITIES),
                                        "icon": "mdi:state-machine"}),
    "cat_inside": ("binary_sensor", "Cat inside", {"device_class": "occupancy", "icon": "mdi:cat"}),
    # It flickers several times a second while something is in front of it, so Home Assistant waits before switching off.
    "cat_nearby": ("binary_sensor", "Cat nearby", {"device_class": "motion", "off_delay": 5}),
    "door_open": ("binary_sensor", "Door", {"device_class": "door"}),
    "auto_clean_waiting": ("binary_sensor", "Auto clean waiting", {"icon": "mdi:timer-sand"}),
    "cleaning_interrupted": ("binary_sensor", "Cleaning interrupted", {"device_class": "problem"}),
    "waste_bin_full": ("binary_sensor", "Waste bin full", {"device_class": "problem", "icon": "mdi:delete-alert"}),
    "waste_bin_missing": ("binary_sensor", "Waste bin missing", {"device_class": "problem", "icon": "mdi:delete-off"}),
    "litter_low": ("binary_sensor", "Litter low", {"device_class": "problem", "icon": "mdi:grain"}),
    "fault": ("binary_sensor", "Fault", {"device_class": "problem"}),
    "filter_due_soon": ("binary_sensor", "Filter due soon", {"device_class": "problem", "icon": "mdi:air-filter"}),
    "last_visit": ("sensor", "Last visit", {"device_class": "timestamp", "icon": "mdi:cat"}),
    "last_visit_duration": ("sensor", "Last visit duration", {"device_class": "duration", "unit_of_measurement": "s",
                                                              "state_class": "measurement"}),
    "last_visit_weight": ("sensor", "Last visit weight", {"device_class": "weight", "unit_of_measurement": "kg",
                                                          "state_class": "measurement",
                                                          "suggested_display_precision": 2}),
    "last_visit_findings": ("sensor", "Last visit findings", {"icon": "mdi:clipboard-text-search-outline"}),
    "visits_today": ("sensor", "Visits today", {"state_class": "total_increasing", "icon": "mdi:counter"}),
    "last_clean": ("sensor", "Last cleaning", {"device_class": "timestamp", "icon": "mdi:broom"}),
    "filter_days": ("sensor", "Filter days remaining", {"unit_of_measurement": "d", "state_class": "measurement",
                                                         "entity_category": "diagnostic", "icon": "mdi:air-filter"}),
    **_SIGNAL,
}
#: Family name -> its entities. A family with none still gets the clock offset and the signal.
FAMILY_ENTITIES: dict[str, dict[str, Entity]] = {
    "fountain": FOUNTAIN_ENTITIES,
    "feeder": {**_FEEDER, **_CLOCK, **_CLOCK_SETTING, **_SIGNAL},
    "litterbox": _LITTERBOX,
}
#: Readings copied into the state document as they are, per family (the rest are derived in `state_document`).
FAMILY_STATE_KEYS: dict[str, tuple[str, ...]] = {
    "fountain": ("water_grams", "water_percent", "battery_percent", "charging", "on_ac_power", "pet_detected", "light_start", "light_end",
                 "water_today_ml", "water_yesterday_ml", "drinks_today", "last_drink_ml", "last_drink_s", "last_drink_tag", "last_drink_by", "filter_days",
                 "filter_due_soon", "cleaning_days", "cleaning_overdue", "filter_life_days",
                 "cleaning_interval_days", "pump_on", "light_on", "low_water", "scale_calibration", "water_ml",
                 "clock_offset_s", "flow_mode", "light_scheduled"),
    "litterbox": ("activity", "cat_inside", "cat_nearby", "door_open", "auto_clean_waiting", "cleaning_interrupted",
                  "waste_bin_full", "waste_bin_missing", "litter_low", "fault", "filter_due_soon", "filter_days",
                  "last_visit_duration", "last_visit_weight", "visits_today"),
    "feeder": ("clock_offset_s", "clock_threshold_secs", "feed_portions", "last_feed_portions", "last_feed_result", "last_feed_source", "feed_step",
               "last_feed_plate", "battery_percent",
               "low_food", "door_open", "door_jammed", "battery_low", "on_ac_power", "on_battery", "volume", "indicator_on", "display_on", "buttons_locked",
               "display_text", "display_icon", "display_animation", "display_mode", "display_start", "display_end",
               "sound_mode", "sound_start", "sound_end",
               "schedules_on", "skip_next",
               *[f"{i}_{k}" for i in maintenance.FEEDER_ITEMS for k in ("days", "due", "interval_days")]),
}

#: The states key a switch is bound to, and the control name its command carries.
CONTROL_OF = {"pump_on": "pump", "light_on": "light", "light_scheduled": "light_schedule",
              "buttons_locked": "buttons_lock", "display_on": "display", "indicator_on": "indicator_light",
              "schedules_on": "run_schedules", "skip_next": "skip_next"}
POLAR_ENTITIES = frozenset({"polar_serve_1", "polar_serve_2", "polar_serve_3", "polar_stop", "polar_open", "polar_close",
                            "polar_plate", "polar_unit", "polar_duration"})
#: Entities that are written to and are not switches: states key -> control name (the same word).
WRITABLE = {"feed_portions": "feed_portions", "volume": "volume", "display_text": "display_text", "display_icon": "display_icon",
            "display_animation": "display_animation", "display_mode": "display_mode", "display_start": "display_start",
            "display_end": "display_end", "sound_mode": "sound_mode", "sound_start": "sound_start", "sound_end": "sound_end",
            "flow_mode": "flow_mode", "flow_on_min": "flow_on_min", "flow_off_min": "flow_off_min",
            "polar_plate": "polar_plate", "polar_unit": "polar_unit", "polar_duration": "polar_duration",
            "clock_threshold_secs": "clock_threshold",
            "empty_weight_grams": "empty_weight", "low_water_grams": "low_water_level", "min_drink_grams": "min_drink",
            "light_start": "light_start", "light_end": "light_end", "filter_life_days": "filter_life", "cleaning_interval_days": "cleaning_interval",
            **{f"{i}_interval_days": f"{i}_interval" for i in maintenance.FEEDER_ITEMS}}
#: Buttons: states key -> control name. They have no state, so they are announced for every fountain.
BUTTONS = {"mark_cleaned": "mark_cleaned", "reset_filter": "reset_filter", "calibrate_scale": "calibrate_scale", "feed_now": "feed_press",
           "send_plan": "send_plan_press",
           **{key: key for key in ("polar_serve_1", "polar_serve_2", "polar_serve_3", "polar_stop", "polar_open", "polar_close")},
           **{f"mark_{i}": f"mark_{i}" for i in maintenance.FEEDER_ITEMS}}


def _press(word: str) -> Any:
    return True if word == "PRESS" else None


def _on_off(word: str) -> Any:
    return {"ON": True, "OFF": False}.get(word.upper())


def _portions(word: str) -> Any:
    return families.parse_portions(word)


#: Feeding controls: control name -> parser of the payload. `feed_press` is the only way to feed from Home Assistant:
#: it dispenses the portions last chosen, once per press, and is never retried or queued (see `Runtime.command`).
def _unit(word: str) -> Any:
    return word.strip() if word.strip() in ("not set", "seconds", "minutes") else None


def _threshold(word: str) -> Any:
    """Whole seconds from 5 to 300, or 0 for the default (what clears the setting)."""
    try:
        number = float(word.strip())
    except ValueError:
        return None
    ok = number == 0 or clock.MIN_THRESHOLD <= number <= clock.MAX_THRESHOLD
    return int(number) if ok and number == int(number) else None


def _grams_setting(high: int) -> Any:
    """A whole number of grams from 0 (the default applies) to `high`, from a Home Assistant number payload."""
    def parse(word: str) -> Any:
        try:
            number = float(word.strip())
        except ValueError:
            return None
        return int(number) if 0 <= number <= high and number == int(number) else None
    return parse


def _duration(word: str) -> Any:
    try:
        number = float(word.strip())
    except ValueError:
        return None
    return int(number) if 1 <= number <= 600 and number == int(number) else None


ACTIONS = {"clock_threshold": _threshold, "empty_weight": _grams_setting(1500), "low_water_level": _grams_setting(5000),
           "min_drink": _grams_setting(100), "calibrate_scale": _press, "feed_portions": _portions, "feed_press": _press,
           "send_plan_press": _press,
           "run_schedules": _on_off, "skip_next": _on_off,
           **{name: _press for name in polar.ALIASES}, "polar_plate": polar.parse_plate,
           "polar_unit": _unit, "polar_duration": _duration}
#: Where 3.10.0 announced these two as read-only sensors; their retained configs are cleared once.
OLD_BINARY_SENSORS = ("pump_on", "light_on", "light_scheduled")


def parse_control(control: str, word: str) -> Any:
    """The value a control's own parser takes from `word` (the payload Home Assistant sends: ON/OFF, a mode name, a
    number, PRESS), or None for anything it does not accept. A control that moves something physical is not
    reachable this way (it has its own press button), exactly as from a topic."""
    if control in ACTIONS:
        return ACTIONS[control](word)
    if (local := maintenance.LOCAL_CONTROLS.get(control)) is not None:
        return local(word)
    spec = families.control_named(control)
    return None if spec is None or spec.actuator else spec.parse(word)


def control_for(key: str) -> str:
    """The control name an entity key is written through; "" for a read-only entity."""
    return CONTROL_OF.get(key) or WRITABLE.get(key) or BUTTONS.get(key) or ""


def flow_options(dev: dict[str, Any]) -> list[str]:
    """The flow modes a fountain offers: smart only on the cordless model, or on one that already reports it, so its state
    is always one of the options (Home Assistant drops a select state that is not)."""
    options = ["continuous", "intermittent"]
    if dev.get("model") in dockstream.SMART_MODELS or (dev.get("readings") or {}).get("flow_mode") == "smart":
        options.append("smart")
    return options


def panel_entities(dev: dict[str, Any]) -> list[dict[str, Any]]:
    """The entities of a device with their current values, for the panel: the same table and the same state document
    Home Assistant is announced from, so the two cannot list different things. An entity with no value yet is left
    out (a button is always ready). `writable` says whether `POST /api/petlibro/entity` accepts it."""
    state = state_document(dev)
    out = []
    for key, (component, name, config) in entities_for(dev.get("model", "")).items():
        if key not in state:
            continue
        item: dict[str, Any] = {"key": key, "component": component, "name": name, "value": state[key],
                                "writable": bool(control_for(key)), "category": config.get("entity_category", ""),
                                "device_class": config.get("device_class", ""),
                                "unit": config.get("unit_of_measurement", "")}
        for field in ("min", "max", "step", "options"):
            if field in config:
                item[field] = config[field]
        if key == "feed_portions":
            item["max"] = plans.PORTION_LIMITS.get(dev.get("model", ""), item.get("max", 12))
        if key == "flow_mode":
            item["options"] = flow_options(dev)
        if key == "display_icon":
            item["options"] = [*item["options"], *dev.get("display_icons", [])]
        if key == "display_animation":
            item["options"] = [*item["options"], *dev.get("display_animations", [])]
        out.append(item)
    return out


def entities_for(model: str) -> dict[str, Entity]:
    """The entity table of a model's family (the fountain's for a model nobody has described, the shape every
    device had before there were families)."""
    family = families.family_of(model)
    table = FAMILY_ENTITIES.get(family.name if family else "fountain", FOUNTAIN_ENTITIES)
    lacking = family.unsupported.get(model, ()) if family else ()
    gone = {key for key, name in {**CONTROL_OF, **WRITABLE}.items() if name in lacking}
    if model != polar.MODEL:  # the Polar's plates and lid are its own
        gone |= POLAR_ENTITIES
    if family is not None and not family.corrects_clock(model):  # a clock nobody sets has no threshold to choose
        gone.add("clock_threshold_secs")
    return {k: v for k, v in table.items() if k not in gone}


NAMES = {"PLWF105": "Dockstream (2.5 L)", "PLWF106": "Dockstream 2", "PLWF116": "Dockstream 2 Cordless", "PLWF305": "Dockstream RFID"}


def state_document(dev: dict[str, Any]) -> dict[str, Any]:
    """The one state document the entities read."""
    readings = dev.get("readings") or {}
    family = families.family_of(dev.get("model", ""))
    out: dict[str, Any] = {k: readings[k] for k in FAMILY_STATE_KEYS.get(family.name if family else "fountain", ())
                           if k in readings}
    if isinstance(readings.get("light_scheduled"), bool):  # the window is shown as the fountain last set it, or the app's default
        out.setdefault("light_start", readings.get("light_start") or "08:00")
        out.setdefault("light_end", readings.get("light_end") or "20:00")
    if readings and (family.name if family else "fountain") == "fountain":
        out.update({key: "ready" for key in ("mark_cleaned", "reset_filter", "calibrate_scale")})  # no state of their own, but announced from the first report
        mine = dev.get("settings") or {}
        out.update({key: mine.get(key) or 0 for key in ("empty_weight_grams", "low_water_grams", "min_drink_grams")})
    if readings and family is not None and family.corrects_clock(dev.get("model", "")):
        out["clock_threshold_secs"] = (dev.get("settings") or {}).get("clock_threshold_secs") or 0
    if readings and family is not None and family.category == "feeder" and dev.get("model") in plans.PORTION_LIMITS:
        out.update({"feed_now": "ready", "send_plan": "ready"})  # a model with no portion range (the Polar) gets none
        out.setdefault("feed_portions", readings.get("feed_portions", 1))
    if readings and dev.get("model") == polar.MODEL:  # the buttons are ready from the first report; the rest say what is known
        mine = dev.get("settings") or {}
        out.update({key: "ready" for key in ("polar_serve_1", "polar_serve_2", "polar_serve_3", "polar_stop",
                                             "polar_open", "polar_close")})
        out["polar_plate"] = str(readings["polar_plate"]) if readings.get("polar_plate") in polar.PLATES else "unknown"
        out["polar_unit"] = mine.get("polar_duration_unit") or "not set"
        out["polar_duration"] = mine.get("polar_serve_duration")
    if readings and "display_text" in feeder.CONTROLS_OF.get(dev.get("model", ""), ()):  # shown from the first report
        out.setdefault("display_text", "")
        out.setdefault("display_icon", display.NO_ICON)
        out.setdefault("display_animation", display.NO_ANIMATION)
        out["display_mode"] = feeder.CUSTOM_HOURS if readings.get("display_aging") == 2 else feeder.ALL_DAY
        out["display_start"] = readings.get("display_start") or feeder.DEFAULT_DISPLAY_START
        out["display_end"] = readings.get("display_end") or feeder.DEFAULT_DISPLAY_END
    if readings and "sound_mode" in feeder.CONTROLS_OF.get(dev.get("model", ""), ()):  # shown from the first report
        out["sound_mode"] = feeder.CUSTOM_HOURS if readings.get("sound_aging") == 2 else feeder.ALL_DAY
        out["sound_start"] = readings.get("sound_start") or feeder.DEFAULT_DISPLAY_START
        out["sound_end"] = readings.get("sound_end") or feeder.DEFAULT_DISPLAY_END
    if readings and dev.get("model") in maintenance.FEEDER_UPKEEP_MODELS:
        out.update({f"mark_{i}": "ready" for i in maintenance.FEEDER_ITEMS})
    if "flow_mode" in readings:  # the minutes are entities as soon as the mode is known, with no value until reported
        out["flow_on_min"], out["flow_off_min"] = readings.get("flow_on_min"), readings.get("flow_off_min")
    if isinstance(readings.get("filter_due_ms"), int) and readings["filter_due_ms"] > 0:
        try:
            out["filter_due"] = datetime.fromtimestamp(readings["filter_due_ms"] / 1000, timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError):
            pass
    for source, key in (("last_visit_at", "last_visit"), ("last_clean_at", "last_clean")):
        if isinstance(readings.get(source), (int, float)) and not isinstance(readings[source], bool):
            try:
                out[key] = datetime.fromtimestamp(readings[source], timezone.utc).isoformat()
            except (OverflowError, OSError, ValueError):
                pass
    if isinstance(readings.get("last_visit_findings"), list):
        out["last_visit_findings"] = ", ".join(str(f) for f in readings["last_visit_findings"]) or "none"
    if isinstance(readings.get("last_fed_at"), (int, float)) and not isinstance(readings["last_fed_at"], bool):
        try:
            out["last_fed"] = datetime.fromtimestamp(readings["last_fed_at"], timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError):
            pass
    if isinstance(readings.get("last_drink_at"), (int, float)) and not isinstance(readings["last_drink_at"], bool):
        try:
            out["last_drink"] = datetime.fromtimestamp(readings["last_drink_at"], timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError):
            pass
    if isinstance(readings.get("next_meal_at"), (int, float)) and not isinstance(readings["next_meal_at"], bool):
        try:
            out["next_meal"] = datetime.fromtimestamp(readings["next_meal_at"], timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError):
            pass
    if isinstance(dev.get("rssi"), int):
        out["rssi"] = dev["rssi"]
    return out


def discovery(dev: dict[str, Any], keys: list[str], prefix: str) -> list[tuple[str, dict[str, Any]]]:
    """`(topic, payload)` for each entity of `keys`."""
    serial, model = dev["serial"], dev.get("model", "")
    root = f"localpaw/petlibro/{serial}"
    mine = dev.get("settings") or {}
    device = {"identifiers": [f"petlibro_{serial}"],
              "name": mine.get("name") or f"Petlibro {NAMES.get(model, model or 'device')}",
              "manufacturer": "Petlibro", "model": model, "serial_number": serial}
    if mine.get("room"):
        device["suggested_area"] = mine["room"]
    if dev.get("software"):
        device["sw_version"] = dev["software"]
    if dev.get("hardware"):
        device["hw_version"] = dev["hardware"]
    table = entities_for(model)
    out = []
    for key in keys:
        component, name, extra = table[key]
        uid = f"petlibro_{serial}_{key}"
        payload: dict[str, Any] = {
            "name": name, "unique_id": uid, "object_id": uid, "device": device,
            "state_topic": f"{root}/state",
            "availability": {"topic": f"{root}/availability", "payload_available": "online",
                             "payload_not_available": "offline"},
            **extra,
        }
        if component == "switch":
            uid = f"petlibro_{serial}_{CONTROL_OF[key]}"
            payload["unique_id"] = payload["object_id"] = uid
            payload["value_template"] = f"{{{{ 'ON' if value_json.{key} else 'OFF' }}}}"
            payload["state_on"], payload["state_off"] = "ON", "OFF"
            payload["payload_on"], payload["payload_off"] = "ON", "OFF"
            payload["command_topic"] = f"{root}/cmd/{CONTROL_OF[key]}"
            out.append((f"{prefix}/switch/{uid}/config", payload))
            continue
        if key == "feed_portions":
            payload["max"] = plans.PORTION_LIMITS.get(model, payload["max"])
        if component == "button":
            payload.pop("state_topic", None)
            payload["command_topic"] = f"{root}/cmd/{BUTTONS[key]}"
            payload["payload_press"] = "PRESS"
            out.append((f"{prefix}/button/{uid}/config", payload))
            continue
        if key == "flow_mode":
            payload["options"] = flow_options(dev)
        if key == "display_icon":  # the owner's saved icons follow the built-in ones
            payload["options"] = [*payload["options"], *dev.get("display_icons", [])]
        if key == "display_animation":
            payload["options"] = [*payload["options"], *dev.get("display_animations", [])]
        if key in WRITABLE:
            payload["command_topic"] = f"{root}/cmd/{WRITABLE[key]}"
            payload["value_template"] = f"{{{{ value_json.{key} }}}}"
            out.append((f"{prefix}/{component}/{uid}/config", payload))
            continue
        if component == "binary_sensor":
            payload["value_template"] = f"{{{{ 'ON' if value_json.{key} else 'OFF' }}}}"
            payload["payload_on"], payload["payload_off"] = "ON", "OFF"
        else:
            payload["value_template"] = f"{{{{ value_json.{key} }}}}"
        out.append((f"{prefix}/{component}/{uid}/config", payload))
    return out


def removal_topics(serial: str, model: str, prefix: str) -> list[str]:
    """Every retained topic LocalPaw may have published for one device: the discovery config of each entity its model's
    family can have (not only the ones announced since this start, which is empty after a restart), the retired 3.10.0
    binary sensors, and the state and availability documents."""
    dev = {"serial": serial, "model": model}
    topics = [topic for topic, _ in discovery(dev, list(entities_for(model)), prefix)]
    topics += [f"{prefix}/binary_sensor/petlibro_{serial}_{old}/config" for old in OLD_BINARY_SENSORS]
    root = f"localpaw/petlibro/{serial}"
    return list(dict.fromkeys(topics + [f"{root}/state", f"{root}/availability"]))


class PetlibroHA:
    """Publishes Petlibro devices through the existing Home Assistant publisher's MQTT connection, and carries
    the pump and light switches' commands back (`handle_command`)."""

    def __init__(self, publisher: Any, prefix: str = "homeassistant") -> None:
        self._pub = publisher
        self._prefix = prefix
        self._announced: dict[str, list[str]] = {}
        self._state: dict[str, str] = {}
        self._availability: dict[str, str] = {}
        self._cleared: set[str] = set()

    async def handle_command(self, topic: str, payload: bytes, command: Any) -> None:
        """One message on `localpaw/petlibro/<serial>/cmd/<control>`. `command(serial, control, on)` does it.

        Only a payload the control's own parser accepts is obeyed (`ON`/`OFF`, a mode name, whole minutes); anything
        else is logged and dropped. A refusal is
        logged with its reason (the receipt keeps it), because from Home Assistant it only looks like a switch
        that flips back.
        """
        parts = topic.split("/")
        if len(parts) != 5 or parts[:2] != ["localpaw", "petlibro"] or parts[3] != "cmd":
            return
        serial, control = parts[2], parts[4]
        word = payload.decode("utf-8", "replace").strip() if isinstance(payload, (bytes, bytearray)) else ""
        if control in ACTIONS:  # feeding: a number to choose the portions, and two buttons
            value = ACTIONS[control](word)
            if value is None:
                log.warning("Petlibro: ignored command %r on %s", word[:20], topic)
                return
            try:
                receipt = await command(serial, control, value)
            except ValueError as exc:
                log.warning("Petlibro: %s %s refused: %s", serial, control, exc)
                return
            log.info("Petlibro %s %s: %s (%s)", serial, control, receipt["state"], receipt.get("detail", ""))
            return
        local = maintenance.LOCAL_CONTROLS.get(control)
        if local is not None:  # filter and cleaning upkeep: kept in LocalPaw, nothing is sent to the fountain
            value = local(word)
            if value is None:
                log.warning("Petlibro: ignored command %r on %s", word[:20], topic)
                return
            try:
                receipt = await command(serial, control, value)
            except ValueError as exc:
                log.warning("Petlibro: %s %s refused: %s", serial, control, exc)
                return
            log.info("Petlibro %s %s: %s (%s)", serial, control, receipt["state"], receipt.get("detail", ""))
            return
        spec = families.control_named(control)
        if spec is not None and spec.actuator:
            # Never from a topic: a message left retained there would feed again at every reconnect.
            log.warning("Petlibro: %s is not available from Home Assistant, ignored on %s", control, topic)
            return
        value = spec.parse(word) if spec else None
        if value is None:  # not a control of any family, or a payload that is not one of its values
            log.warning("Petlibro: ignored command %r on %s", word[:20], topic)
            return
        try:
            receipt = await command(serial, control, value)
        except ValueError as exc:
            log.warning("Petlibro: %s %s refused: %s", serial, control, exc)
            return
        log.info("Petlibro %s %s %s: %s (%s)", serial, control, word.lower()[:20], receipt["state"], receipt.get("detail", ""))
        # The switch shows what the device last reported, so a refused or unanswered command flips back by itself.

    def reset(self) -> None:
        """Forget what was published (Home Assistant dropped its registry): the next `sync` announces it all."""
        self._announced.clear()
        self._state.clear()
        self._availability.clear()

    async def remove(self, serial: str, model: str) -> bool:
        """Take a device out of Home Assistant: an empty retained payload on each of its topics removes the entities
        (discovery) and the last state and availability. Returns False, having removed nothing it can name, when the
        broker is not connected. Never raises."""
        try:
            if not getattr(self._pub, "connected", False):
                log.warning("Petlibro %s: Home Assistant is not connected, so its entities were not removed", serial)
                return False
            done = True
            for topic in removal_topics(serial, model, self._prefix):
                done = await self._pub.publish_raw(topic, "", retain=True) is not False and done
            self._announced.pop(serial, None)
            self._state.pop(serial, None)
            self._availability.pop(serial, None)
            self._cleared.discard(serial)
            log.info("Removed the Home Assistant entities of Petlibro %s", serial)
            return done
        except Exception as exc:  # noqa: BLE001
            log.warning("Petlibro %s: its Home Assistant entities could not be removed: %s", serial, exc)
            return False

    async def mark_offline(self, serials: list[str]) -> None:
        """Say `offline` for devices LocalPaw is not serving (Petlibro switched off), so Home Assistant shows them
        unavailable and not frozen at their last value. Their entities stay until the device is forgotten."""
        try:
            if not getattr(self._pub, "connected", False):
                return
            for serial in serials:
                if self._availability.get(serial) != "offline" and await self._pub.publish_raw(
                        f"localpaw/petlibro/{serial}/availability", "offline", retain=True):
                    self._availability[serial] = "offline"
        except Exception as exc:  # noqa: BLE001
            log.warning("Petlibro availability could not be published: %s", exc)

    async def sync(self, devices: list[dict[str, Any]]) -> None:
        """Bring Home Assistant up to date with `devices` (the runtime's own view). Never raises."""
        try:
            if not getattr(self._pub, "connected", False):
                return
            for dev in devices:
                if not dev.get("enrolled", True):
                    continue
                await self._one(dev)
        except Exception as exc:  # noqa: BLE001 - Home Assistant being unreachable must not end the Petlibro service
            log.warning("Petlibro entities could not be published: %s", exc)

    async def _one(self, dev: dict[str, Any]) -> None:
        serial = dev["serial"]
        root = f"localpaw/petlibro/{serial}"
        doc = state_document(dev)
        keys = [k for k in entities_for(dev.get("model", "")) if k in doc]
        # The device name and room, and the options of the two display selects, are in the entity configs;
        # changing any of them announces the entities again.
        mine = dev.get("settings") or {}
        signature = [*keys, f"settings:{mine.get('name', '')}|{mine.get('room', '')}",
                     "icons:" + "|".join(dev.get("display_icons", [])),
                     "animations:" + "|".join(dev.get("display_animations", []))]
        if keys and signature != self._announced.get(serial):
            if serial not in self._cleared:
                # 3.10.0 published the pump and light as binary sensors; an empty retained config removes them.
                for old in OLD_BINARY_SENSORS:
                    await self._pub.publish_raw(
                        f"{self._prefix}/binary_sensor/petlibro_{serial}_{old}/config", "", retain=True)
                self._cleared.add(serial)
            for topic, payload in discovery(dev, keys, self._prefix):
                if not await self._pub.publish_raw(topic, json.dumps(payload), retain=True):
                    return
            self._announced[serial] = signature
            log.info("Published %d Home Assistant entities for Petlibro %s", len(keys), serial)
        if not keys:
            return
        text = json.dumps(doc, sort_keys=True)
        if self._state.get(serial) != text and await self._pub.publish_raw(f"{root}/state", text, retain=True):
            self._state[serial] = text
        word = "online" if dev.get("online") else "offline"
        if self._availability.get(serial) != word and await self._pub.publish_raw(
                f"{root}/availability", word, retain=True):
            self._availability[serial] = word
