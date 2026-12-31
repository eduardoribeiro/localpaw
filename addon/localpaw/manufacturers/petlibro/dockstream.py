"""The Dockstream 2 fountain family (PLWF106, PLWF116, PLWF305): decoding its state, building its writes.

`reported` only (docs/protocols/petlibro.md). Absence is not "off": a report that does not carry an attribute
says nothing about it, so only the attributes present are returned, and the caller merges them.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from localpaw.manufacturers.petlibro import protocol
from localpaw.utils.coerce import to_float, to_int


FLOW_MODE_NAMES = {0: "continuous", 1: "intermittent", 2: "smart"}
#: Smart is the cordless model's radar mode (`reported`: Petlibro Local, which offers it only there, and on a fountain that
#: already reports it so its state stays valid). The other fountains are never sent it.
SMART_MODELS = frozenset({"PLWF116"})
FLOW_MODES = {name: code for code, name in FLOW_MODE_NAMES.items()}
#: The intermittent mode's minutes. The real limits are per model and unknown (`inferred`), so this is wide enough to
#: be no restriction in practice and still keeps an absurd number from ever being sent.
FLOW_MINUTES = range(1, 1441)


#: `batteryState` -> (charging, on mains power).
BATTERY_STATES = {"CHARGING": (True, True), "CHARGED": (False, True), "DISCHARGING": (False, False)}

Refused = protocol.Refused  # kept under this name for callers that import it from here


def _hhmm(value: Any) -> tuple[int, int] | None:
    """`(hour, minute)` of a strict `HH:MM` string, or None."""
    if not isinstance(value, str) or len(value) != 5 or value[2] != ":" or not (value[:2] + value[3:]).isdigit():
        return None
    hour, minute = int(value[:2]), int(value[3:])
    return (hour, minute) if hour < 24 and minute < 60 else None


def decode_attributes(attrs: dict[str, Any]) -> dict[str, Any]:
    """The readings in an attribute report (`ATTR_PUSH_EVENT` or the reply to `ATTR_GET_SERVICE`).

    Keys: `water_grams` (the scale), `pump_on` (`waterStopSwitch` is inverted: 0 is on), `light_on`,
    `filter_due_ms` (the replacement date), `battery_percent` (cordless only), `low_water_below_g` (the level, in grams). Unknown
    attributes are ignored, not guessed at.
    """
    out: dict[str, Any] = {}
    if (grams := to_float(attrs.get("currentWeight"), None)) is not None:
        out["water_grams"] = grams
    if (stop := to_int(attrs.get("waterStopSwitch"), None)) in (0, 1):
        out["pump_on"] = stop == 0
    if (light := to_int(attrs.get("lightSwitch"), None)) in (0, 1):
        out["light_on"] = light == 1
    if (due := to_int(attrs.get("filterNextReplacementTimestamp"), None)) is not None and due > 0:
        out["filter_due_ms"] = due
    if (battery := to_int(attrs.get("electricQuantity"), None)) is not None and 0 <= battery <= 100:
        out["battery_percent"] = battery
    # Seen on a Dockstream 2 Cordless (2026-12-07): `lowWater` is 750 while the scale reads 2746, so it is a level
    # in grams, not a flag. Reading it as a flag called a full reservoir low. Whether "low" is below it is inferred.
    # Flow mode (`reported`, LPW-101): `useWaterType` 0 is the continuous flow (seen on a Dockstream 2 Cordless), 1 the
    # intermittent mode, whose on and off minutes are `useWaterDuration` and `useWaterInterval` (inferred names).
    if (kind := to_int(attrs.get("useWaterType"), None)) in FLOW_MODE_NAMES:
        out["flow_mode"] = FLOW_MODE_NAMES[kind]
    for attr, key in (("useWaterDuration", "flow_on_min"), ("useWaterInterval", "flow_off_min")):
        if (minutes := to_int(attrs.get(attr), None)) is not None and minutes > 0:
            out[key] = minutes
    # `lightAgingType` 1 is a plain light and 2 a scheduled one; only read here (the schedule's time format has not
    # been seen on a device, so it is not written).
    if (aging := to_int(attrs.get("lightAgingType"), None)) in (1, 2):
        out["light_scheduled"] = aging == 2
    # The cordless model's `batteryState` (`reported`: seen in a capture, firmware 0.3.61, and read the same way by
    # Petlibro Local). It is the only mains signal this model sends, so "on AC" is read from it: CHARGING and CHARGED
    # both mean the charger is connected, DISCHARGING means it is not. A word nobody has seen is not guessed at.
    if isinstance(state := attrs.get("batteryState"), str) and state.strip().upper() in BATTERY_STATES:
        charging, on_ac = BATTERY_STATES[state.strip().upper()]
        out["charging"], out["on_ac_power"] = charging, on_ac
    # The schedule's own window, local `HH:MM` strings (`reported`: the vendor app's capture, via Petlibro Local).
    for attr, key in (("lightingStartTime", "light_start"), ("lightingEndTime", "light_end")):
        if (parsed := _hhmm(attrs.get(attr))) is not None:
            out[key] = f"{parsed[0]:02d}:{parsed[1]:02d}"
    low = attrs.get("lowWater")
    if isinstance(low, int) and not isinstance(low, bool) and low > 0:
        out["low_water_below_g"] = low
    return out


#: The 2.5 L Dockstream (PLWF105) has no pump control: it reports none and the vendor app never sends one
#: (Petlibro Local removed the switch for it, issue #50), so neither an entity nor a command exists for it.
NO_PUMP_MODELS = frozenset({"PLWF105"})

#: What the empty container weighs on the scale, in grams. The scale reads container plus water, and Petlibro Local
#: measured about 599 g empty on a PLWF105 (and 620 g on a Dockstream 2) and takes 600 off. `reported`, one owner's figure.
EMPTY_CONTAINER_G = 600


#: Models whose container weight Petlibro Local takes off the scale (`DEFAULT_EMPTY_WEIGHT`, measured on these two); the
#: cordless and the RFID fountain are not measured, so nothing is taken off unless the owner says what theirs weighs.
EMPTY_MODELS = frozenset({"PLWF105", "PLWF106"})
#: Models measured since, with the figure to use until the owner says what theirs weighs. The RFID fountain (PLWF305) reads
#: 0 with the container off and about 711 g with it on and no water (one owner, Petlibro Local issue #54, `reported`), so
#: without this its Water level read 711 ml too high and a low-water level could never be reached while the container was on.
MODEL_EMPTY_G = {"PLWF305": 711}
#: The level, in grams of water left, below which such a fountain counts as low when it reports none and the owner has set none.
DEFAULT_LOW_WATER_G = 500


def empty_weight(readings: dict[str, Any]) -> float:
    """Grams the empty container weighs on this fountain's scale: the owner's measured figure, else the model's."""
    own = (readings.get("_settings") or {}).get("empty_weight_grams")
    if isinstance(own, (int, float)) and not isinstance(own, bool) and own > 0:
        return float(own)
    model = readings.get("_model")
    if model in EMPTY_MODELS:
        return float(EMPTY_CONTAINER_G)
    return float(MODEL_EMPTY_G.get(model, 0))


def water_ml(readings: dict[str, Any]) -> float | None:
    """Millilitres of water, but only once the owner has said what their empty container weighs: without it the scale
    reading is all we have, and a guess from another owner's container would be shown as the amount of water."""
    grams = readings.get("water_grams")
    own = (readings.get("_settings") or {}).get("empty_weight_grams") or MODEL_EMPTY_G.get(readings.get("_model"))
    if not isinstance(grams, (int, float)) or isinstance(grams, bool) or not own:
        return None
    return round(max(0.0, grams - float(own)), 1)


def low_water(readings: dict[str, Any]) -> bool | None:
    """Is the water below the device's own low level? `None` when either number is unknown (inferred, not confirmed).

    On a PLWF105 the level the device sends (500) can only be water, since its empty container alone weighs about 599 g, so
    comparing it with the scale as it is would never call it low (upstream's issue: the alert could never go off); there the
    container's weight is taken off the scale first. The Dockstream 2's level (1100) fits the scale as it is.
    """
    grams, level = readings.get("water_grams"), readings.get("low_water_below_g")
    mine = (readings.get("_settings") or {}).get("low_water_grams")
    if isinstance(grams, (int, float)) and not isinstance(grams, bool) and mine:
        # The owner's level is grams of water alone, so the container comes off the scale first.
        return max(0.0, grams - empty_weight(readings)) < mine
    if isinstance(grams, (int, float)) and isinstance(level, int):
        if readings.get("_model") == "PLWF105":
            grams = max(0.0, grams - empty_weight(readings))
        return grams < level
    if isinstance(grams, (int, float)) and not isinstance(grams, bool) and readings.get("_model") in MODEL_EMPTY_G:
        # The RFID fountain reports no level of its own: the water left against the default.
        return max(0.0, grams - empty_weight(readings)) < DEFAULT_LOW_WATER_G
    return None


def decode_water_cap(event: dict[str, Any]) -> dict[str, Any]:
    """The newest sample of a `WATER_CAP_EVENT` burst (newer RFID firmware and the cordless model).

    `water_grams` is the scale, `water_percent` the reservoir level; `rfid` is only present when a pet's tag
    was near, and `radar` only on the cordless model.
    """
    samples = event.get("content")
    if not isinstance(samples, list) or not samples:
        return {}
    last = max((s for s in samples if isinstance(s, dict)), key=lambda s: to_int(s.get("ts"), 0) or 0,
               default=None)
    if last is None:
        return {}
    out: dict[str, Any] = {}
    if (grams := to_float(last.get("weight"), None)) is not None:
        out["water_grams"] = grams
    if (pct := to_int(last.get("weightPercent"), None)) is not None:
        out["water_percent"] = pct
    if isinstance(last.get("radarDetected"), bool):
        out["radar"] = last["radarDetected"]
    # A burst is about 45 seconds of samples one second apart, and the radar flickers while a pet drinks, so the newest
    # sample alone would call a pet in front of the fountain absent most of the time. "Pet detected" is whether any
    # sample in the burst saw something (the same reading Petlibro Local documents); a burst with no radar field
    # (a model without the radar) says nothing.
    radar = [s["radarDetected"] for s in samples if isinstance(s, dict) and isinstance(s.get("radarDetected"), bool)]
    if radar:
        out["pet_detected"] = any(radar)
    if isinstance(last.get("rfid"), str) and last["rfid"]:
        out["rfid"] = last["rfid"]
    return out


# ---- writes (built, not sent: delivery is the adapter's job) -------------------------------------------

def set_pump(on: bool, msg_id: str) -> bytes:
    """Pump on or off. The device's switch is inverted: 0 runs the pump."""
    return protocol.message("ATTR_SET_SERVICE", msg_id=msg_id, waterStopSwitch=0 if on else 1)


def set_light(on: bool, msg_id: str) -> bytes:
    """The ring light on or off. Ending a scheduled light needs the schedule resent with `lightAgingType` 1;
    this sets only the switch, which is all a plain on or off needs."""
    return protocol.message("ATTR_SET_SERVICE", msg_id=msg_id, lightSwitch=1 if on else 0)


#: The one example of `WEIGHT_CLR_SERVICE` Petlibro Local documents (`docs/mqtt-protocol.md`), on a Dockstream 2 (PLWF106). The
#: field is a weight in grams; a lone 3007 came back while the container was still on the scale, which is why it reads as a
#: ceiling the scale must be under (`inferred`: no capture says so, and what the device does with another value is unknown).
SCALE_ZERO_THRESHOLD = 550
#: What the device answers, from one captured before-and-after pair (`inferred`): 0 accepted, 3001 working, 3003 done
#: (the message then carries the new baseline), 3007 refused because the container is still on the scale.
SCALE_ZERO_CODES = {0: "accepted", 3001: "zeroing", 3003: "zeroed", 3007: "container on scale"}


def calibrate_scale(_value: Any, msg_id: str, _readings: dict[str, Any]) -> bytes:
    """Zero the scale. Only valid with the water container taken off; the device refuses (3007) otherwise."""
    return protocol.message("WEIGHT_CLR_SERVICE", msg_id=msg_id, threshold=SCALE_ZERO_THRESHOLD)


def scale_reply(msg: dict[str, Any]) -> str | None:
    """What the device's reply to a zeroing says, in the words the readings use; None for a reply with no code."""
    code = msg.get("code")
    if not isinstance(code, int) or isinstance(code, bool):
        return None
    return SCALE_ZERO_CODES.get(code) or f"refused (code {code})"


#: What Petlibro Local fills in for a minute count the fountain never reported (`_FLOW_DEFAULTS`, run on real devices).
DEFAULT_FLOW_MINUTES = 15


def _flow_bundle(readings: dict[str, Any], msg_id: str, *, mode: str | None = None, on: int | None = None,
                 off: int | None = None) -> bytes:
    """A flow write: `useWaterType`, `useWaterDuration` and `useWaterInterval` TOGETHER, whichever one is being changed.

    A Dockstream 2 (PLWF106, firmware 0.0.17) acknowledges a write that carries only one of the three with code 0 and
    keeps its old flow mode; it applies a change only when all three arrive in one message (`reported`: Petlibro Local
    issue #42, a real capture). The two that are not being changed are repeated from what the fountain last reported.

    A fountain that never reported its minutes while it ran continuous gets Petlibro Local's 15 for the one nobody set,
    but only while it stays continuous or smart (the minutes mean nothing there). Switching INTO intermittent, or changing the
    minutes of one already running it, never sends a count nobody chose: that write is refused until they are known.
    """
    code = FLOW_MODES.get(mode) if mode is not None else FLOW_MODES.get(readings.get("flow_mode"))
    if code is None:
        raise Refused("the fountain has not reported its flow mode yet; try again after its next report")
    on = readings.get("flow_on_min") if on is None else on
    off = readings.get("flow_off_min") if off is None else off
    if code in (0, 2):  # the minutes mean nothing in continuous or smart
        on = DEFAULT_FLOW_MINUTES if not isinstance(on, int) else on
        off = DEFAULT_FLOW_MINUTES if not isinstance(off, int) else off
    elif not isinstance(on, int) or not isinstance(off, int):
        raise Refused("set the on and off minutes first: the fountain has not reported them")
    return protocol.message("ATTR_SET_SERVICE", msg_id=msg_id, useWaterType=code, useWaterDuration=on,
                            useWaterInterval=off)


def set_flow_mode(mode: Any, msg_id: str, readings: dict[str, Any]) -> bytes:
    """Continuous, intermittent or (cordless only) smart flow (`reported`), always with the on and off minutes in the same message."""
    if not isinstance(mode, str) or mode not in FLOW_MODES:
        raise Refused("the flow mode is continuous, intermittent or (cordless only) smart")
    if mode == "smart" and readings.get("_model") not in SMART_MODELS:
        raise Refused("only the Dockstream 2 Cordless has the smart flow mode")
    if mode != "intermittent":  # a fountain that never reported its minutes is still put into these two
        return _flow_bundle({**readings, "flow_mode": mode}, msg_id, mode=mode)
    return _flow_bundle(readings, msg_id, mode=mode)


def _minutes(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or int(value) != value \
            or int(value) not in FLOW_MINUTES:
        raise Refused(f"minutes must be a whole number from {FLOW_MINUTES[0]} to {FLOW_MINUTES[-1]}")
    return int(value)


def set_flow_on_minutes(value: Any, msg_id: str, readings: dict[str, Any]) -> bytes:
    """How long the pump runs in the intermittent mode, in minutes (sent with the mode and the rest minutes)."""
    return _flow_bundle(readings, msg_id, on=_minutes(value))


def set_flow_off_minutes(value: Any, msg_id: str, readings: dict[str, Any]) -> bytes:
    """How long the pump rests in the intermittent mode, in minutes (sent with the mode and the run minutes)."""
    return _flow_bundle(readings, msg_id, off=_minutes(value))


def set_filter_due(due_ms: Any, msg_id: str, readings: dict[str, Any]) -> bytes:
    """Write the filter's next replacement date (`filterNextReplacementTimestamp`, milliseconds since the epoch).

    This is how "reset the filter" is done: the date becomes now plus the filter's life. `reported` on a Dockstream 2
    (Petlibro Local writes the same attribute); a firmware that never reports it back leaves the receipt at `acknowledged`.
    """
    if isinstance(due_ms, bool) or not isinstance(due_ms, int) or due_ms <= 0:
        raise Refused("the filter's due date is a time in milliseconds")
    return protocol.message("ATTR_SET_SERVICE", msg_id=msg_id, filterNextReplacementTimestamp=due_ms)


# ---- the light schedule (LPW-116) -----------------------------------------------------------------------
#
# `reported`, from a proxy capture of the vendor app doing it (Petlibro Local, 2026-09-03): the window is sent as local
# `HH:MM` strings AND their UTC twins, with `lightingTimes` (the window's length in minutes, wrapping past midnight)
# and `lightAgingType` (1 = always as set, 2 = on a schedule). `lightingTimes` is what makes a schedule take effect, and
# switching it off needs the times resent with type 1: the flag alone does nothing (seen on a live fountain).

DEFAULT_LIGHT_START = "08:00"
DEFAULT_LIGHT_END = "20:00"


def _to_utc(hhmm: str, tz: Any) -> str:
    """Local `HH:MM` as UTC `HH:MM`, at the zone's offset right now (the device does no DST of its own)."""
    hour, minute = _hhmm(hhmm) or (0, 0)
    offset = datetime.now(tz or timezone.utc).utcoffset()
    total = (hour * 60 + minute - int((offset.total_seconds() if offset else 0) // 60)) % 1440
    return f"{total // 60:02d}:{total % 60:02d}"


def _window(start: str, end: str) -> int:
    (sh, sm), (eh, em) = _hhmm(start) or (0, 0), _hhmm(end) or (0, 0)
    return ((eh * 60 + em) - (sh * 60 + sm)) % 1440


def _light_message(msg_id: str, start: str, end: str, scheduled: bool, tz: Any) -> bytes:
    return protocol.message(
        "ATTR_SET_SERVICE", msg_id=msg_id,
        lightingStartTime=start, lightingStartTimeUtc=_to_utc(start, tz),
        lightingEndTime=end, lightingEndTimeUtc=_to_utc(end, tz),
        lightAgingType=2 if scheduled else 1, lightingTimes=_window(start, end))


def _known_schedule(readings: dict[str, Any]) -> bool:
    if not isinstance(readings.get("light_scheduled"), bool):
        raise Refused("the fountain has not said whether its light is on a schedule; wait for its next report")
    return readings["light_scheduled"]


def set_light_scheduled(on: Any, msg_id: str, readings: dict[str, Any]) -> bytes:
    """Put the light on its schedule, or off it. The times are resent with the flag, as the vendor app does."""
    _known_schedule(readings)
    start = readings.get("light_start") or DEFAULT_LIGHT_START
    end = readings.get("light_end") or DEFAULT_LIGHT_END
    return _light_message(msg_id, start, end, bool(on), readings.get("_tz"))


def _set_light_time(which: str, value: Any, msg_id: str, readings: dict[str, Any]) -> bytes:
    if _hhmm(value) is None:
        raise Refused("a time of day is HH:MM, from 00:00 to 23:59")
    scheduled = _known_schedule(readings)  # an unknown flag is never guessed: it could switch the schedule on
    start, end = readings.get("light_start") or DEFAULT_LIGHT_START, readings.get("light_end") or DEFAULT_LIGHT_END
    start, end = (value, end) if which == "start" else (start, value)
    return _light_message(msg_id, start, end, scheduled, readings.get("_tz"))


def set_light_start(value: Any, msg_id: str, readings: dict[str, Any]) -> bytes:
    return _set_light_time("start", value, msg_id, readings)


def set_light_end(value: Any, msg_id: str, readings: dict[str, Any]) -> bytes:
    return _set_light_time("end", value, msg_id, readings)
