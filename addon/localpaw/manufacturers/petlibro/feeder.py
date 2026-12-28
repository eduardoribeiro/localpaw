"""The Petlibro feeders (PLAF301 One RFID, PLAF103 Granary, PLAF109 Polar, PLAF203, PLAF108): what they report.

`reported` only (docs/protocols/petlibro.md): written from the reference project's published notes, not yet seen
on a feeder here. LPW-104's first slice is the read side (a dispense event, and what must be acknowledged). Feed Now
is the one thing here that moves food: it is built for a range the model is known to accept, sent once, and never
retried or queued, because a feed that arrives late or twice is a feed nobody asked for.
"""
from __future__ import annotations

from typing import Any

from localpaw.manufacturers.petlibro import display, dockstream, plans, polar, protocol
from localpaw.utils.coerce import to_int

#: What `type` means in a dispense event (`reported`).
FEED_SOURCES = {1: "scheduled", 2: "feed now", 3: "button"}

#: Events a feeder expects acknowledged, and the fields the acknowledgement must repeat (`reported`).
ACKED_EVENTS = {"GRAIN_OUTPUT_EVENT": ("execStep",), "WET_GRAIN_OUTPUT_EVENT": ("execStep",)}


#: Models whose `powerType` is understood: 2 is the backup batteries and 3 the mains, confirmed on a One RFID by cutting
#: its power and on a Granary by unplugging it (Petlibro Local, issues #23). The camera Granary, the Air and the Polar sent
#: values that do not fit (2, then 1, then 3 within one boot), so they get no power reading at all.
POWER_CONFIRMED_MODELS = frozenset({"PLAF301", "PLAF103"})
#: "Backup battery low" is a reading at or under this percent (Petlibro Local's default; 0 reads as unknown there too).
BACKUP_BATTERY_LOW_PERCENT = 20
#: The `errorCode` an `ERROR_EVENT` carried when a pet blocked the food door from closing (`reported`: Petlibro Local
#: issue #7, one capture; the door stayed open for minutes). It is the only code known to mean that, so any other
#: (2048, the camera feeder's exposure data, arrives every half hour) says nothing about the door.
DOOR_JAM_ERROR = 2032

#: The Polar wet-food feeder is only watched (LPW-208): it runs plans LocalPaw cannot see, and its battery and power
#: values (`powerType` 1, `electricQuantity` 0) match nothing understood, so they are not shown.
OBSERVE_ONLY = frozenset({"PLAF109"})
WITHHELD = {"PLAF109": frozenset({"battery_percent", "power_type"})}
#: The steps of a Polar feed, in order (`observed`, a capture of the real cloud, firmware 2.0.32; `GRAIN_END` `reported`).
WET_FEED_STEPS = frozenset({"GRAIN_THAW", "GRAIN_START", "OPEN_DOOR", "GRAIN_END"})

#: The error a Feed Now gets when the feeder is already dispensing (`reported`: seen once, Petlibro Local). Nothing is
#: lost: the running feed carries on.
FEED_BUSY_ERROR = 2002


def _bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _switch(value: Any) -> bool | None:
    """A device switch, which arrives as a bool or as 0/1."""
    if isinstance(value, bool):
        return value
    return bool(value) if value in (0, 1) else None


#: The Granary and the Granary camera feeder (which behaves like it): their settings travel as ONE bundle.
GRANARY_MODELS = frozenset({"PLAF103", "PLAF203"})
#: The Air feeder: no volume, no Buttons Lock; the vendor app only ever sent its light, with the light hours.
AIR_MODELS = frozenset({"PLAF108"})
#: The controls a model has, from Petlibro Local's per-model notes (`reported`). The Polar has none of them, and the Air
#: has only its light, sent with its schedule hours (`_air_light`).
CONTROLS_OF = {"PLAF301": frozenset({"volume", "display", "display_text", "display_icon", "display_animation",
                                     "display_mode", "display_start", "display_end",
                                     "sound_mode", "sound_start", "sound_end", "feed_sound"}),
               "PLAF108": frozenset({"indicator_light"}),
               "PLAF109": polar.CONTROLS,
               "PLAF103": frozenset({"volume", "indicator_light", "buttons_lock", "feed_sound"}),
               "PLAF203": frozenset({"volume", "indicator_light", "buttons_lock", "feed_sound"})}
ALL_CONTROLS = frozenset({"volume", "display", "indicator_light", "buttons_lock", "display_text", "display_icon",
                          "display_animation", "display_mode", "display_start", "display_end",
                          "sound_mode", "sound_start", "sound_end", "feed_sound"}) | polar.CONTROLS


def decode_attributes(attrs: dict[str, Any]) -> dict[str, Any]:
    """A feeder's attribute report (`reported`: Petlibro Local's notes on a One RFID, Granary, Polar and Air).

    `food_present` is `surplusGrain` (true when there is food; the hopper sensor is not always reliable), `door_open` the
    lid (`barnDoorState`, only a feeder with a lid sends it), `battery_percent` the backup battery, and `power_type`
    the raw `powerType`, which `derive` reads only for the models that confirmed it. Absence is not a value: only what
    the report carries is returned, and a malformed value is left out.
    """
    out: dict[str, Any] = {}
    if (food := _bool(attrs.get("surplusGrain"))) is not None:
        out["food_present"] = food
    if (door := _bool(attrs.get("barnDoorState"))) is not None:
        out["door_open"] = door
        if not door:
            out["door_jammed"] = False  # the door is confirmed closed, so whatever blocked it has gone
    if (battery := to_int(attrs.get("electricQuantity"), None)) is not None and 0 <= battery <= 100:
        out["battery_percent"] = battery
    if (power := to_int(attrs.get("powerType"), None)) is not None and not isinstance(attrs.get("powerType"), bool):
        out["power_type"] = power
    # Settings (`reported`). A Granary also carries the three that are only ever sent back with the others
    # (`audio_url`, `enable_audio`, `light_aging`), so they are kept, never shown.
    if isinstance(attrs.get("volume"), (int, float)) and not isinstance(attrs.get("volume"), bool) \
            and 0 <= attrs["volume"] <= 100 and attrs["volume"] == int(attrs["volume"]):
        out["volume"] = int(attrs["volume"])
    for field, name in (("lightSwitch", "indicator_on"), ("screenDisplaySwitch", "display_on"),
                        ("disableHardwareButton", "buttons_locked"), ("enableAudio", "enable_audio")):
        if (flag := _switch(attrs.get(field))) is not None:
            out[name] = flag
    if (aging := to_int(attrs.get("lightAgingType"), None)) is not None and not isinstance(attrs.get("lightAgingType"), bool):
        out["light_aging"] = aging
    if (aging := to_int(attrs.get("screenDisplayAgingType"), None)) in (1, 2) and not isinstance(
            attrs.get("screenDisplayAgingType"), bool):
        out["display_aging"] = aging
    for field, name in (("screenDisplayStartTime", "display_start"), ("screenDisplayEndTime", "display_end")):
        if dockstream._hhmm(attrs.get(field)) is not None:
            out[name] = attrs[field]
    if (aging := to_int(attrs.get("soundAgingType"), None)) in (1, 2) and not isinstance(attrs.get("soundAgingType"), bool):
        out["sound_aging"] = aging
    for field, name in (("soundStartTime", "sound_start"), ("soundEndTime", "sound_end")):
        if dockstream._hhmm(attrs.get(field)) is not None:
            out[name] = attrs[field]
    if (minutes := to_int(attrs.get("soundTimes"), None)) is not None and not isinstance(attrs.get("soundTimes"), bool):
        out["sound_times"] = minutes
    if isinstance(attrs.get("audioUrl"), str):
        out["audio_url"] = attrs["audioUrl"]
    for field, name in (("lightingStartTime", "light_start"), ("lightingEndTime", "light_end")):
        if dockstream._hhmm(attrs.get(field)) is not None:  # only the Air's light bundle sends them back
            out[name] = attrs[field]
    return out


def derive(readings: dict[str, Any]) -> dict[str, Any]:
    """Readings worth deriving: low food, and the power source for a model whose `powerType` is confirmed."""
    out: dict[str, Any] = {}
    if isinstance(readings.get("food_present"), bool):
        out["low_food"] = not readings["food_present"]
    battery = readings.get("battery_percent")
    if isinstance(battery, int) and not isinstance(battery, bool):
        out["battery_low"] = 0 < battery <= BACKUP_BATTERY_LOW_PERCENT
    if isinstance(readings.get("door_open"), bool) and "door_jammed" not in readings:
        out["door_jammed"] = False  # a feeder with a lid has the reading from its first report, not from its first jam
    if readings.get("_model") in POWER_CONFIRMED_MODELS and isinstance(readings.get("power_type"), int):
        out["on_battery"] = readings["power_type"] == 2
        out["on_ac_power"] = readings["power_type"] != 2
    return out


def decode_error_event(event: dict[str, Any]) -> dict[str, Any]:
    """An `ERROR_EVENT` (`reported`): code 2032 is a food door a pet is blocking; any other code is not read as one."""
    return {"door_jammed": True} if to_int(event.get("errorCode"), None) == DOOR_JAM_ERROR else {}


def decode_door_event(event: dict[str, Any]) -> dict[str, Any]:
    """A `WAREHOUSE_DOOR_EVENT`: the lid opened or closed. A closed lid ends a jam, so the next one can be told apart."""
    door = _bool(event.get("barnDoorState"))
    if door is None:
        return {}
    return {"door_open": door, **({} if door else {"door_jammed": False})}


def decode_wet_grain_output(event: dict[str, Any]) -> dict[str, Any]:
    """A Polar's feed report (`WET_GRAIN_OUTPUT_EVENT`): the step it is at, which plate, and whether it finished.

    The Polar says no portions, so `feed_completed` is just `finished` (or the `GRAIN_END` step) with no error, and
    `last_feed_result` is `OK` or `Failed`. A step outside the known four is left out, as is a plate outside 1 to 3.
    """
    step = event.get("execStep") or event.get("event")
    step = step if isinstance(step, str) and step in WET_FEED_STEPS else None
    finished = event.get("finished") is True or step == "GRAIN_END"
    error = to_int(event.get("errorCode"), None)
    out: dict[str, Any] = {"feed_step": "finished" if finished else (step or "running")}
    plate = event.get("plate")
    if isinstance(plate, int) and not isinstance(plate, bool) and 1 <= plate <= 3:
        out["last_feed_plate"] = plate
    if finished:
        ok = error in (None, 0)
        out["feed_completed"] = ok
        out["last_feed_result"] = "OK" if ok else "Failed"
        if not ok:
            out["last_feed_error"] = error
    out.update(polar.after_feed_event(step, finished))
    return out


def decode_grain_output(event: dict[str, Any]) -> dict[str, Any]:
    """A dispense event: how many portions came out, why, and whether it finished.

    `feed_completed` is `finished` with a positive `actualGrainNum`, the notes' definition of a completed dispense;
    anything else (a stopped or empty dispense) is reported as not completed and is never counted as a meal.
    """
    portions = to_int(event.get("actualGrainNum"), None)
    wanted = to_int(event.get("expectGrainNum"), None)
    error = to_int(event.get("errorCode"), None)
    completed = bool(event.get("finished")) and portions is not None and portions > 0
    # OK: everything asked for came out. Short: some did. Failed: none. Busy: refused because it was already dispensing.
    if error == FEED_BUSY_ERROR:
        result = "Busy"
    elif completed and (wanted is None or portions >= wanted):
        result = "OK"
    elif completed:
        result = "Short"
    else:
        result = "Failed"
    out: dict[str, Any] = {"feed_completed": completed, "last_feed_result": result}
    if wanted is not None and wanted >= 0:
        out["last_feed_requested"] = wanted
    if error is not None and error != 0:
        out["last_feed_error"] = error
    if portions is not None and portions >= 0:
        out["last_feed_portions"] = portions
    source = FEED_SOURCES.get(to_int(event.get("type"), None))
    if source:
        out["last_feed_source"] = source
    return out


def feed_now(portions: Any, msg_id: str, readings: dict[str, Any]) -> bytes:
    """Dispense `portions` now (`MANUAL_FEEDING_SERVICE`, field `grainNum`; `reported`, unseen on a feeder).

    Refused, so nothing is sent, unless `portions` is a whole number inside the model's known range. A model with
    no known range (the Polar has plates, not portions) cannot be fed from here at all: a number we cannot bound is
    not one we send to a motor. The model arrives in `readings["_model"]`, put there by the service.
    """
    model = readings.get("_model")
    limit = plans.PORTION_LIMITS.get(model) if isinstance(model, str) else None
    if limit is None:
        raise protocol.Refused("Feed Now is not available for this model: its portion range is not known")
    if isinstance(portions, bool) or not isinstance(portions, int) or not 1 <= portions <= limit:
        raise protocol.Refused(f"portions must be a whole number from 1 to {limit} for this model")
    return protocol.message("MANUAL_FEEDING_SERVICE", msg_id=msg_id, grainNum=portions)


def plan_message(items: list[dict[str, Any]], msg_id: str, *, allow_empty: bool = False) -> bytes:
    """`FEEDING_PLAN_SERVICE`: the feeder's WHOLE plan, replaced by `items` (`plans.wire_items`). Built, not sent.

    An empty list erases the plan the feeder is running, so it is refused unless `allow_empty` says that is
    what is meant. Nothing builds this for a model with no known portion range.
    """
    if not items and not allow_empty:
        raise protocol.Refused("an empty plan would erase the feeder's schedule")
    if len(items) > plans.MAX_MEALS * 2:
        raise protocol.Refused("too many plan entries")
    return protocol.message("FEEDING_PLAN_SERVICE", msg_id=msg_id, plans=items)


def _volume(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 100:
        raise protocol.Refused("the volume is a whole number from 0 to 100")
    return value


def _granary(readings: dict[str, Any], msg_id: str, **override: Any) -> bytes:
    """A Granary's settings message. The vendor app always sent volume, `audioUrl`, `enableAudio`, `lightSwitch`,
    `lightAgingType` and `disableHardwareButton` TOGETHER, even to change one, and a lone field was never seen
    (`reported`, Petlibro Local issue #8), so the rest are repeated from what the feeder last said.

    Refused until the feeder has reported the three settings we manage: a default would otherwise be sent in their
    place (a light turned on, a lock released) by a command that was about something else.
    """
    if any(name not in readings for name in ("volume", "indicator_on", "buttons_locked")):
        raise protocol.Refused("the feeder has not reported its settings yet; try again after its next report")
    bundle = {"volume": readings["volume"], "audioUrl": readings.get("audio_url", ""),
              "enableAudio": readings.get("enable_audio", False), "lightSwitch": readings["indicator_on"],
              "lightAgingType": readings.get("light_aging", 1), "disableHardwareButton": readings["buttons_locked"]}
    bundle.update(override)
    return protocol.message("ATTR_SET_SERVICE", msg_id=msg_id, **bundle)


def set_volume(value: Any, msg_id: str, readings: dict[str, Any]) -> bytes:
    """The beep volume, 0 to 100. A One RFID takes the one field; a Granary takes its settings bundle."""
    volume = _volume(value)
    if readings.get("_model") in AIR_MODELS:
        raise protocol.Refused("the Air feeder has no volume")
    if readings.get("_model") in GRANARY_MODELS:
        return _granary(readings, msg_id, volume=volume)
    return protocol.message("ATTR_SET_SERVICE", msg_id=msg_id, volume=volume)


def _air_light(readings: dict[str, Any], msg_id: str, on: bool) -> bytes:
    """An Air's light. Its vendor app only ever sent the light, ALWAYS with the light hours (local and UTC, the UTC at
    today's offset: the feeder does no daylight saving of its own), `filterLedSwitch` on, and the window length when the
    light is on its schedule (`lightAgingType` 2) (`reported`: one capture, firmware 2.0.14, Petlibro Local). Hours and
    schedule flag are repeated from what the feeder last said; with none reported, the app's own 08:00 to 20:00 and an
    unscheduled light, as Petlibro Local does."""
    start = readings.get("light_start") or dockstream.DEFAULT_LIGHT_START
    end = readings.get("light_end") or dockstream.DEFAULT_LIGHT_END
    tz = readings.get("_tz")
    aging = readings.get("light_aging", 1)
    bundle: dict[str, Any] = {
        "lightSwitch": bool(on), "lightAgingType": aging, "lightingStartTime": start,
        "lightingStartTimeUtc": dockstream._to_utc(start, tz), "lightingEndTime": end,
        "lightingEndTimeUtc": dockstream._to_utc(end, tz), "filterLedSwitch": True}
    if aging == 2:
        bundle["lightingTimes"] = dockstream._window(start, end)
    return protocol.message("ATTR_SET_SERVICE", msg_id=msg_id, **bundle)


def set_indicator_light(on: Any, msg_id: str, readings: dict[str, Any]) -> bytes:
    """A Granary's indicator light, in its settings bundle; an Air's, with its light hours."""
    if readings.get("_model") in AIR_MODELS:
        return _air_light(readings, msg_id, bool(on))
    return _granary(readings, msg_id, lightSwitch=bool(on))


def set_feed_sound(value: Any, msg_id: str, readings: dict[str, Any]) -> bytes:
    """The sound a feeder plays when it dispenses: `value` is the address it fetches (a stored sound's, see
    `audio.url_for`), or empty to go back to its own sound. A One RFID takes the two fields; a Granary takes its
    settings bundle, with them in it."""
    url = "" if value is None else value
    if not isinstance(url, str) or len(url) > 255 or (url and not url.startswith("http://")):
        raise protocol.Refused("a feed sound is a plain http address, or empty for the feeder's own sound")
    if readings.get("_model") in GRANARY_MODELS:
        return _granary(readings, msg_id, audioUrl=url, enableAudio=bool(url))
    return protocol.message("ATTR_SET_SERVICE", msg_id=msg_id, audioUrl=url, enableAudio=bool(url))


def set_buttons_lock(on: Any, msg_id: str, readings: dict[str, Any]) -> bytes:
    """A Granary's Buttons Lock (`disableHardwareButton`), in its settings bundle."""
    if readings.get("_model") in AIR_MODELS:
        raise protocol.Refused("the Air feeder has no Buttons Lock")
    return _granary(readings, msg_id, disableHardwareButton=bool(on))


def set_display(on: Any, msg_id: str, readings: dict[str, Any]) -> bytes:
    """A One RFID's display on or off (`screenDisplaySwitch`), the one field."""
    return protocol.message("ATTR_SET_SERVICE", msg_id=msg_id, screenDisplaySwitch=bool(on))


def show_text(text: Any, msg_id: str, readings: dict[str, Any]) -> display.Burst:
    """Scrolling text on a One RFID's display (`DISPLAY_MATRIX_SERVICE`, `reported`: Petlibro Local)."""
    return display.show_text(str(text), msg_id)


def show_icon(name: Any, msg_id: str, readings: dict[str, Any]) -> display.Burst:
    """A built-in icon, or one the owner saved (`readings["_library"]`), on a One RFID's display. Showing none is not
    something the feeder is told: turn the display off, or show text."""
    if name == display.NO_ICON:
        raise protocol.Refused("choose an icon to show; to clear the display, turn it off or show text")
    if name in display.ICON_NAMES:
        return display.show_icon(str(name), msg_id)
    saved = readings["_library"].icon(str(name)) if readings.get("_library") is not None else None
    if saved is None:
        raise protocol.Refused(f"unknown icon {str(name)[:32]!r}")
    return display.show_custom_icon(saved["rows"], msg_id)


def show_animation(name: Any, msg_id: str, readings: dict[str, Any]) -> display.Burst:
    """A preset animation, or one the owner saved, on a One RFID's display, looped."""
    if name == display.NO_ANIMATION:
        raise protocol.Refused("choose an animation to show; to clear the display, turn it off or show text")
    if name in display.ANIMATION_NAMES:
        return display.show_animation(str(name), msg_id)
    saved = readings["_library"].animation(str(name)) if readings.get("_library") is not None else None
    if saved is None:
        raise protocol.Refused(f"unknown animation {str(name)[:32]!r}")
    return display.show_frames(saved["frames"], saved["interval"], msg_id)


#: The display hours the vendor app offers: all day, or between two local times. The app keeps the times in every
#: message, even for all day, and changes them with the display switched off and then on a second apart (`reported`,
#: Petlibro Local's capture of the vendor app, 2026-10-09). Without a reported window, the app's own 08:00 to 20:00.
ALL_DAY, CUSTOM_HOURS = "All day", "Custom hours"
HOURS_MODES = (ALL_DAY, CUSTOM_HOURS)
DEFAULT_DISPLAY_START, DEFAULT_DISPLAY_END = "08:00", "20:00"


def _display_hours(readings: dict[str, Any], msg_id: str, *, mode: str | None = None, start: str | None = None,
                   end: str | None = None) -> display.Burst:
    aging = {ALL_DAY: 1, CUSTOM_HOURS: 2}.get(mode) if mode else readings.get("display_aging", 1)
    start = start or readings.get("display_start") or DEFAULT_DISPLAY_START
    end = end or readings.get("display_end") or DEFAULT_DISPLAY_END
    tz = readings.get("_tz")
    fields: dict[str, Any] = {
        "screenDisplayAgingType": aging, "screenDisplayStartTime": start,
        "screenDisplayStartTimeUtc": dockstream._to_utc(start, tz), "screenDisplayEndTime": end,
        "screenDisplayEndTimeUtc": dockstream._to_utc(end, tz), "screenDisplayInterval": display.TEXT_INTERVAL}
    if isinstance(readings.get("audio_url"), str) and readings["audio_url"]:
        fields["audioUrl"] = readings["audio_url"]
    # The vendor app's display messages also carry the sound window (`soundTimes`), so it is repeated from what is known
    # rather than left out for the feeder to reset (Petlibro Local does the same).
    if (sound := _sound_times(readings)) is not None:
        fields["soundTimes"] = sound
    off = protocol.message("ATTR_SET_SERVICE", msg_id=msg_id, screenDisplaySwitch=False, **fields)
    on = protocol.message("ATTR_SET_SERVICE", msg_id=msg_id, screenDisplaySwitch=True, **fields)
    return display.Burst((off, on), 1.0)


def _minutes_between(start: str, end: str) -> int:
    """End minus start in minutes WITHOUT wrapping past midnight: the vendor app's `soundTimes` is exactly this (observed
    by Petlibro Local: 11:51 to 00:51 was sent as -660, 08:51 to 01:51 as -420)."""
    (sh, sm), (eh, em) = dockstream._hhmm(start) or (0, 0), dockstream._hhmm(end) or (0, 0)
    return (eh * 60 + em) - (sh * 60 + sm)


def _sound_times(readings: dict[str, Any]) -> int | None:
    """The sound window as `soundTimes`, from the hours LocalPaw or the feeder last gave, else what the feeder last said."""
    if dockstream._hhmm(readings.get("sound_start")) and dockstream._hhmm(readings.get("sound_end")):
        return _minutes_between(readings["sound_start"], readings["sound_end"])
    times = readings.get("sound_times")
    return times if isinstance(times, int) and not isinstance(times, bool) else None


def _sound_hours(readings: dict[str, Any], msg_id: str, *, mode: str | None = None, start: str | None = None,
                 end: str | None = None) -> bytes:
    """The One RFID's sound hours, in the one message the vendor app sent (`reported`: Petlibro Local, 2026-10-09):
    `soundSwitch` on, the aging type (1 all day, 2 custom), both times with their UTC twins, and `soundTimes`. The times
    are sent for All day too, as the app does, and the feeder's own `audioUrl` is repeated so a custom sound survives."""
    aging = {ALL_DAY: 1, CUSTOM_HOURS: 2}.get(mode) if mode else readings.get("sound_aging", 1)
    start = start or readings.get("sound_start") or DEFAULT_DISPLAY_START
    end = end or readings.get("sound_end") or DEFAULT_DISPLAY_END
    tz = readings.get("_tz")
    fields: dict[str, Any] = {
        "soundSwitch": True, "soundAgingType": aging, "soundStartTime": start,
        "soundStartTimeUtc": dockstream._to_utc(start, tz), "soundEndTime": end,
        "soundEndTimeUtc": dockstream._to_utc(end, tz), "soundTimes": _minutes_between(start, end)}
    if isinstance(readings.get("audio_url"), str) and readings["audio_url"]:
        fields["audioUrl"] = readings["audio_url"]
    return protocol.message("ATTR_SET_SERVICE", msg_id=msg_id, **fields)


def set_sound_mode(value: Any, msg_id: str, readings: dict[str, Any]) -> bytes:
    """Sound hours: all day, or between the start and end below."""
    if value not in HOURS_MODES:
        raise protocol.Refused("the sound hours are All day or Custom hours")
    return _sound_hours(readings, msg_id, mode=str(value))


def set_sound_start(value: Any, msg_id: str, readings: dict[str, Any]) -> bytes:
    if dockstream._hhmm(value) is None:
        raise protocol.Refused("a time is HH:MM")
    return _sound_hours(readings, msg_id, start=str(value))


def set_sound_end(value: Any, msg_id: str, readings: dict[str, Any]) -> bytes:
    if dockstream._hhmm(value) is None:
        raise protocol.Refused("a time is HH:MM")
    return _sound_hours(readings, msg_id, end=str(value))


def set_display_mode(value: Any, msg_id: str, readings: dict[str, Any]) -> display.Burst:
    """Display hours: all day, or between the start and end below (switched off and on, as the vendor app does)."""
    if value not in HOURS_MODES:
        raise protocol.Refused("the display hours are All day or Custom hours")
    return _display_hours(readings, msg_id, mode=str(value))


def set_display_start(value: Any, msg_id: str, readings: dict[str, Any]) -> display.Burst:
    if dockstream._hhmm(value) is None:
        raise protocol.Refused("a time is HH:MM")
    return _display_hours(readings, msg_id, start=str(value))


def set_display_end(value: Any, msg_id: str, readings: dict[str, Any]) -> display.Burst:
    if dockstream._hhmm(value) is None:
        raise protocol.Refused("a time is HH:MM")
    return _display_hours(readings, msg_id, end=str(value))


def remembered(control: str, value: Any) -> dict[str, Any]:
    """What the display shows after `control` was sent `value`: the feeder never says, so this is the last thing we sent.
    Text clears the icon and animation (it overwrites them on the feeder), and each of those clears the other two. The
    hours are kept as sent."""
    if control == "display_mode":
        return {"display_aging": 2 if value == CUSTOM_HOURS else 1}
    if control == "display_start":
        return {"display_start": str(value)}
    if control == "display_end":
        return {"display_end": str(value)}
    if control == "feed_sound":
        return {"audio_url": str(value or ""), "enable_audio": bool(value)}
    if control == "sound_mode":
        return {"sound_aging": 2 if value == CUSTOM_HOURS else 1}
    if control in ("sound_start", "sound_end"):
        return {control: str(value)}
    shown = {"display_text": "", "display_icon": display.NO_ICON, "display_animation": display.NO_ANIMATION}
    shown[control] = str(value)
    return shown
