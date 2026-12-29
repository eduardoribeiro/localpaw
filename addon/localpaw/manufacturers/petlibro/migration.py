"""Moving from Petlibro Local (smcneece/petlibro-local) to LocalPaw (LPW-113).

It reads the one file that project keeps, `/data/petlibro_local.json` (`devices`, `pets`, `settings`, `_feeding_plans`,
`_feeding_plans_tz`), and turns what is useful into what LocalPaw already stores: feeding plans (`PlanStore`), upkeep
intervals and dates (`MaintenanceStore`) and a pet's collar tag (a `petlibro` link). Nothing is sent to a device.

What it never copies: the MQTT login (`mqtt_user`/`mqtt_pass`; a device is enrolled again here and the login is learned
then), the notification settings (LocalPaw's own layer is ADR-0019), the Home Assistant settings and any URL. The file is
untrusted input and holds secrets, so the report names what was found and never echoes a value of a secret key.

The key names, their Home Assistant components and the shape of a plan are Petlibro Local's (MIT, credited in
THIRD_PARTY.md); how each lands here is ours. Everything is `reported`: nobody here ran both.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from localpaw.manufacturers.petlibro import families, maintenance, plans, protocol
from localpaw.manufacturers.petlibro import ha as plha
from localpaw.utils.coerce import to_float, to_int

MAX_BYTES = 8 * 1024 * 1024
MAX_DEVICES = 50
MAX_PETS = 200

#: Petlibro Local's entities: its key -> (component, what ours is called, or None). `ours` may differ by family. The
#: key is the tail of its `unique_id` (`petlibro_<serial>_<key>`), which is why a same-named key keeps its entity in
#: Home Assistant and a renamed one does not.
THEIR_ENTITIES: dict[str, tuple[str, str | dict[str, str] | None]] = {
    "rssi": ("sensor", "rssi"), "firmware": ("sensor", None), "hardware": ("sensor", None),
    "clock_offset": ("sensor", "clock_offset_s"), "water_level": ("sensor", "water_percent"),
    "last_drink": ("sensor", "last_drink"), "filter_days": ("sensor", "filter_days"), "pump": ("switch", "pump"),
    "light": ("switch", {"fountain": "light", "feeder": "indicator_light"}), "battery": ("sensor", "battery_percent"),
    "intake_today": ("sensor", "water_today_ml"), "intake_yesterday": ("sensor", "water_yesterday_ml"),
    "cleaning_days": ("sensor", "cleaning_days"), "mark_cleaned": ("button", "mark_cleaned"),
    "reset_filter": ("button", "reset_filter"), "filter_life": ("number", "filter_life_days"),
    "light_schedule": ("switch", "light_schedule"), "flow_mode": ("select", "flow_mode"),
    "last_drinker": ("sensor", "last_drink_by"), "last_fed": ("sensor", "last_fed"),
    "last_eating_duration": ("sensor", None), "next_meal": ("sensor", "next_meal"),
    "desiccant_days": ("sensor", "desiccant_days"), "feed_now": ("button", "feed_now"),
    "feed_portions": ("number", "feed_portions"), "open_door": ("button", None), "volume": ("number", "volume"),
    "display_text": ("text", "display_text"), "display_icon": ("select", "display_icon"),
    "display_switch": ("switch", "display"), "display_animation": ("select", "display_animation"),
    "plate_position": ("select", None), "serve_duration": ("number", None), "feed_status": ("sensor", "feed_step"),
    "temperature": ("sensor", None), "last_door_open": ("sensor", None), "buttons_lock": ("switch", "buttons_lock"),
    "last_feed_result": ("sensor", "last_feed_result"),
}
#: Their device fields that are secrets or settings of another system: never read into the report.
NOT_CARRIED = ("mqtt_user", "mqtt_pass", "notifications", "notify_bell", "notify_email", "notify_email_address",
               "notify_mobile", "notify_mobile_service", "notify_push", "battery_low_pct", "min_eating_secs", "display_hours_mode", "sound_hours_mode", "calibrated_grams_per_portion",
               "feed_unit", "schedules_paused", "image_url")
#: Upkeep: their field -> (our item, kind). Dates are milliseconds there, seconds here.
_FILTER = {"filter_life_days": "filter_life", "cleaning_interval_days": "cleaning_interval",
           "last_cleaned_ts": "last_cleaned"}
_ITEMS = {"desiccant": ("desiccant_life_days", "last_desiccant_ts"),
          "bowl": ("bowl_cleaning_interval_days", "last_bowl_cleaned_ts"),
          "housing": ("housing_cleaning_interval_days", "last_housing_cleaned_ts"),
          "food": ("food_refill_interval_days", "last_food_refill_ts")}


class MigrationError(ValueError):
    """The file is not a Petlibro Local data file."""


@dataclass
class Export:
    devices: dict[str, dict[str, Any]] = field(default_factory=dict)
    pets: dict[str, dict[str, Any]] = field(default_factory=dict)
    plans: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    plan_tz: dict[str, dict[str, Any]] = field(default_factory=dict)
    timezone: str = ""


def parse(raw: bytes | str | dict) -> Export:
    """Read Petlibro Local's file. Raises `MigrationError` for anything that is not it; keeps only what it understands."""
    if isinstance(raw, (bytes, bytearray)):
        if len(raw) > MAX_BYTES:
            raise MigrationError("that file is too large to be Petlibro Local's data file")
        raw = bytes(raw).decode("utf-8", "replace")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as exc:
            raise MigrationError("that is not JSON") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("devices"), dict):
        raise MigrationError("this is not Petlibro Local's data file: it has no `devices`")
    out = Export()
    for serial, dev in list(raw["devices"].items())[:MAX_DEVICES]:
        if isinstance(serial, str) and isinstance(dev, dict) and protocol.model_for_serial(serial):
            out.devices[serial.strip().upper()] = dev
    for pet_id, pet in list(raw.get("pets", {}).items() if isinstance(raw.get("pets"), dict) else [])[:MAX_PETS]:
        if isinstance(pet, dict) and str(pet.get("name") or "").strip():
            out.pets[str(pet_id)] = pet
    stored = raw.get("_feeding_plans") if isinstance(raw.get("_feeding_plans"), dict) else {}
    for serial, items in stored.items():
        if isinstance(items, list) and str(serial).upper() in out.devices:
            out.plans[str(serial).upper()] = [p for p in items if isinstance(p, dict)]
    tzs = raw.get("_feeding_plans_tz") if isinstance(raw.get("_feeding_plans_tz"), dict) else {}
    out.plan_tz = {str(s).upper(): b for s, b in tzs.items() if isinstance(b, dict)}
    settings = raw.get("settings") if isinstance(raw.get("settings"), dict) else {}
    out.timezone = str(settings.get("feeder_timezone") or "")
    return out


def _zone(name: Any, fallback: tzinfo) -> tuple[tzinfo, str]:
    if isinstance(name, str) and name:
        try:
            return ZoneInfo(name), name
        except (ZoneInfoNotFoundError, ValueError, OSError):
            pass
    return fallback, "LocalPaw's own timezone"


def convert_plan(model: str, items: list[dict[str, Any]], tz: tzinfo, today: date) -> tuple[list[plans.Meal], list[str]]:
    """Petlibro Local's plans (`executionTime` and `repeatDay` in UTC, 1 = Monday, `grainNum` portions) as local meals.

    A meal on a UTC day is moved to the local weekday and time it falls on at today's offset, so a plan made for another
    zone lands where it ran. Meals with more portions than the model allows are left out, each with a reason."""
    limit = plans.PORTION_LIMITS.get(model)
    notes: list[str] = []
    if limit is None:
        return [], [f"a {model} has no known portion range, so no plan is kept for it here"]
    grouped: dict[tuple[str, int], set[int]] = {}
    monday = today - timedelta(days=today.weekday())
    for item in items:
        stamp, portions = str(item.get("executionTime") or ""), to_int(item.get("grainNum"), 0)
        try:
            hour, minute = (int(part) for part in stamp.split(":"))
            assert 0 <= hour < 24 and 0 <= minute < 60
        except (ValueError, AssertionError):
            notes.append(f"skipped a meal with the time {stamp[:10]!r}")
            continue
        if not 1 <= portions <= limit:
            notes.append(f"skipped the {stamp} meal: {portions} portions is outside 1 to {limit}")
            continue
        raw_days = item.get("repeatDay")
        utc_days = ([d - 1 for d in raw_days if isinstance(d, int) and not isinstance(d, bool) and 1 <= d <= 7]
                    if isinstance(raw_days, list) and raw_days else list(range(7)))
        for utc_day in utc_days:
            moment = datetime.combine(monday + timedelta(days=utc_day), datetime.min.time(), timezone.utc).replace(
                hour=hour, minute=minute).astimezone(tz)
            grouped.setdefault((f"{moment.hour:02d}:{moment.minute:02d}", portions), set()).add(moment.weekday())
    meals = [plans.Meal(at, tuple(sorted(days)), portions) for (at, portions), days in grouped.items()]
    return sorted(meals, key=lambda m: (m.at, m.days)), notes


def _ours(theirs: str, family: str) -> str | None:
    target = THEIR_ENTITIES[theirs][1]
    return target.get(family) if isinstance(target, dict) else target


def continuity(serial: str, model: str) -> list[dict[str, Any]]:
    """For each entity Petlibro Local could have made for this device: whether Home Assistant keeps it (the same
    `unique_id` and component, so its entity id and history stay), whether LocalPaw has an equivalent under another
    id (rename the new entity to the old id to keep automations), or whether there is none."""
    family = families.family_of(model)
    if family is None:
        return []
    dev = {"serial": serial, "model": model}
    ours = {p["unique_id"]: topic.split("/")[1] for topic, p in
            plha.discovery(dev, list(plha.entities_for(model)), "homeassistant")}
    out = []
    for key, (component, _) in THEIR_ENTITIES.items():
        target = _ours(key, family.category)
        new_uid = f"petlibro_{serial}_{target}" if target else None
        if new_uid in ours and ours[new_uid] == component and target == key:
            status = "kept"
        elif new_uid in ours:
            status = "renamed"
        else:
            status = "none"
        out.append({"key": key, "component": component, "status": status, "ours": target if status != "none" else None,
                    "old_entity_id": f"{component}.petlibro_{serial.lower()}_{key}",
                    "new_entity_id": f"{ours[new_uid]}.petlibro_{serial.lower()}_{target}" if status != "none" else None})
    return out


def _ms_to_s(value: Any) -> float | None:
    number = to_float(value, None)
    return number / 1000 if number is not None and math.isfinite(number) and number > 0 else None


def report(export: Export, *, tz: tzinfo, today: date, known_pets: list[dict[str, Any]] | None = None,
           has_plan: Any = None) -> dict[str, Any]:
    """What importing would do, per device and per pet. Pure: nothing is written, and no secret appears in it."""
    devices = []
    for serial, dev in export.devices.items():
        model = protocol.model_for_serial(serial) or ""
        zone, zone_label = _zone((export.plan_tz.get(serial) or {}).get("tz") or export.timezone, tz)
        meals, notes = convert_plan(model, export.plans.get(serial, []), zone, today) if serial in export.plans else ([], [])
        item: dict[str, Any] = {
            "serial": serial, "model": model, "name": str(dev.get("name") or "")[:60],
            "plan": [m.as_dict() for m in meals], "plan_zone": zone_label if serial in export.plans else "",
            "plan_notes": notes, "plan_exists": bool(has_plan(serial)) if has_plan else False,
            "upkeep": {}, "not_carried": [k for k in NOT_CARRIED if dev.get(k) not in (None, "", [], {})],
            "entities": continuity(serial, model)}
        for field_name in _FILTER:
            if (value := dev.get(field_name)) is not None:
                item["upkeep"][field_name] = _ms_to_s(value) if field_name.endswith("_ts") else to_int(value, None)
        if model in maintenance.FEEDER_UPKEEP_MODELS:
            for name, (interval, last) in _ITEMS.items():
                item["upkeep"][f"{name}_interval_days"] = to_int(dev.get(interval), None)
                item["upkeep"][f"{name}_last_s"] = _ms_to_s(dev.get(last))
        item["upkeep"] = {k: v for k, v in item["upkeep"].items() if v is not None}
        devices.append(item)
    by_name = {str(p.get("name") or "").strip().lower(): p for p in known_pets or []}
    pets = []
    for pet in export.pets.values():
        tag = str(pet.get("rfid_tag") or "").strip()
        match = by_name.get(str(pet["name"]).strip().lower())
        pets.append({"name": str(pet["name"])[:60], "tag": tag, "matched": bool(match),
                     "pet_id": match.get("id") if match else None,
                     "devices": [s for s in (pet.get("device_serials") or []) if isinstance(s, str)][:20]})
    return {"devices": devices, "pets": pets, "timezone": export.timezone}


#: Their fountain figures, carried into the device settings (LPW-228): kept grams, never sent.
_FIGURES = ("empty_weight_grams", "low_water_grams", "min_drink_grams")


def apply(export: Export, serials: list[str], *, tz: tzinfo, today: date, plan_store: plans.PlanStore,
          upkeep: maintenance.MaintenanceStore, overwrite_plans: bool = False,
          settings: Any = None) -> dict[str, Any]:
    """Write the plans and upkeep of `serials` into LocalPaw's stores. A plan that already exists here is kept unless
    `overwrite_plans`; an empty converted plan is never written (it would say the feeder has no meals). Returns what was
    done per serial. Never raises for one device's bad data: that device is reported and the rest go on."""
    results: dict[str, Any] = {}
    for serial in serials:
        serial = str(serial).strip().upper()
        dev = export.devices.get(serial)
        if dev is None:
            results[serial] = {"error": "not in the file"}
            continue
        model = protocol.model_for_serial(serial) or ""
        done: dict[str, Any] = {"plan": "none", "upkeep": []}
        if serial in export.plans:
            zone, _ = _zone((export.plan_tz.get(serial) or {}).get("tz") or export.timezone, tz)
            meals, _notes = convert_plan(model, export.plans[serial], zone, today)
            if not meals:
                done["plan"] = "nothing usable to import"
            elif plan_store.get(serial) is not None and not overwrite_plans:
                done["plan"] = "kept the plan already here"
            else:
                plan_store.set(serial, meals)
                done["plan"] = f"imported {len(meals)} meal(s); send it to the feeder when you are ready"
        family = families.family_of(model)
        try:
            if family is not None and family.category == "fountain":
                if settings is not None:
                    for key in _FIGURES:
                        if dev.get(key) in (None, "", 0):
                            continue
                        try:
                            settings.update(serial, {key: dev[key]})
                            done["upkeep"].append(key.replace("_grams", "").replace("_", " "))
                        except ValueError:  # SettingsError is one: an out-of-range figure is skipped, the rest go on
                            done.setdefault("skipped", []).append(key)
                if (days := to_int(dev.get("filter_life_days"), None)) is not None:
                    upkeep.set_filter_life(serial, days)
                    done["upkeep"].append("filter life")
                if (days := to_int(dev.get("cleaning_interval_days"), None)) is not None:
                    upkeep.set_cleaning_interval(serial, days)
                    done["upkeep"].append("cleaning interval")
                if (last := _ms_to_s(dev.get("last_cleaned_ts"))) is not None:
                    upkeep.mark_cleaned(serial, last)
                    done["upkeep"].append("last cleaned")
            elif model in maintenance.FEEDER_UPKEEP_MODELS:
                for name, (interval, stamp) in _ITEMS.items():
                    if (days := to_int(dev.get(interval), None)) is not None:
                        upkeep.set_item_interval(serial, name, days)
                        done["upkeep"].append(f"{name} interval")
                    if (last := _ms_to_s(dev.get(stamp))) is not None:
                        upkeep.mark_item(serial, name, last)
                        done["upkeep"].append(f"{name} last done")
        except ValueError as exc:
            done["upkeep_error"] = str(exc)
        results[serial] = done
    return results
