"""The Polar wet-food feeder (PLAF109, early beta): what may be sent to it, and the rules that keep that safe (LPW-109).

Ported from Petlibro Local's `polar_control.py` (MIT, credited in THIRD_PARTY.md), which says it has not run on a Polar
of its own. What each message rests on:

- `observed`: a relay capture of the real cloud talking to a Polar (firmware 2.0.32). Feed now is
  `WET_GRAIN_FEEDING_PLAN_SERVICE` with ONE plan, `planId` 666666666 (the manual slot) and `feedNowState` true. The
  feed then reports `WET_GRAIN_OUTPUT_EVENT` (`GRAIN_THAW`, `GRAIN_START`, `OPEN_DOOR`, then `finished`). The plan's
  `executionTime` and `executionDay` are LOCAL time.
- `reported`: one fork that says it ran on hardware: `WET_FOOD_FEED_STOP_SERVICE` (`planId`), `SWITCH_DOOR_SERVICE`
  (`barnDoorState`), `SET_PLATE_POS_SERVICE` (`platePosition`), and a `GRAIN_END` step.
- `reported`: a Polar owner found that a plate outside 1 to 3, 0 included, makes the plate motor run on and on. So a plate
  is validated here and anything else is refused before it reaches the wire.
- UNRESOLVED: the unit of `feedingDuration` (one source says seconds, another minutes, both with 240 as the cloud's own
  value). Until the owner picks the unit for the device, the only duration ever sent is `TEST_DURATION`, 1, which is
  harmless in either unit; the door-open time of that test feed says which unit it is.

Nothing here retries, queues or runs unattended: every message is one deliberate press, a feed refuses another while it
may still be running, and plate moves are spaced out. Plans are not written (see `feeder.OBSERVE_ONLY`).
"""
from __future__ import annotations

import time
from datetime import datetime
from typing import Any

from localpaw.manufacturers.petlibro import protocol

MODEL = "PLAF109"
MANUAL_PLAN_ID = 666666666
PLATES = (1, 2, 3)

#: unit -> (smallest, largest) raw `feedingDuration` this will send
DURATION_UNITS = {"seconds": (1, 600), "minutes": (1, 240)}
DEFAULT_SERVE = {"seconds": 240, "minutes": 30}
TEST_DURATION = 1
SECONDS_PER_UNIT = {"seconds": 1, "minutes": 60}

PLATE_MOVE_MIN_GAP_SECONDS = 8   # do not hammer the plate motor
FEED_START_GRACE_SECONDS = 180   # until the first step of a feed we asked for arrives
FEED_RUNNING_SECONDS = 900       # a feed already running: assume it may take this long (Petlibro Local)
STOP_SETTLE_SECONDS = 30         # after Stop, stop treating the feed as running

#: The controls this model has, and the entity actions that mean them (name -> (control, value)).
CONTROLS = frozenset({"polar_serve", "polar_stop", "polar_door", "polar_plate"})
ALIASES: dict[str, tuple[str, Any]] = {
    "polar_serve_1": ("polar_serve", 1), "polar_serve_2": ("polar_serve", 2), "polar_serve_3": ("polar_serve", 3),
    "polar_stop": ("polar_stop", True), "polar_open": ("polar_door", "open"), "polar_close": ("polar_door", "close"),
}
#: The two settings kept here (never sent): in `DeviceSettings`.
SETTINGS = ("polar_duration_unit", "polar_serve_duration")


# ---- validation ------------------------------------------------------------------------------------------

def plate_of(value: Any, label: str = "the plate") -> int:
    """`value` as a plate, or `Refused`. Only the integers 1, 2 and 3: not a bool, a float or text, and never 0."""
    if isinstance(value, bool) or not isinstance(value, int) or value not in PLATES:
        raise protocol.Refused(f"{label} must be 1, 2 or 3")
    return value


def parse_plate(text: str) -> Any:
    word = text.strip()
    return int(word) if word in ("1", "2", "3") else None


def duration_unit(settings: dict[str, Any] | None) -> str | None:
    unit = (settings or {}).get("polar_duration_unit")
    return unit if unit in DURATION_UNITS else None


def _valid_duration(value: Any, unit: str | None) -> int:
    low, high = DURATION_UNITS[unit] if unit else (1, max(h for _, h in DURATION_UNITS.values()))
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise protocol.Refused(f"the serve duration is a whole number from {low} to {high}" + (f" {unit}" if unit else ""))
    return value


def serve_duration(settings: dict[str, Any] | None) -> tuple[int, str | None, bool]:
    """`(value, unit, is_test)`. With no unit chosen the value is always `TEST_DURATION`, whatever was set."""
    unit = duration_unit(settings)
    if unit is None:
        return TEST_DURATION, None, True
    value = (settings or {}).get("polar_serve_duration")
    if value is None:
        value = DEFAULT_SERVE[unit]
    return _valid_duration(value, unit), unit, False


def check_settings(changes: dict[str, Any]) -> dict[str, Any]:
    """The Polar fields of a settings save, cleaned, or `Refused` (a null clears one)."""
    clean: dict[str, Any] = {}
    if "polar_duration_unit" in changes:
        unit = changes["polar_duration_unit"]
        if unit in (None, "", "not set"):
            clean["polar_duration_unit"] = None
        elif unit in DURATION_UNITS:
            clean["polar_duration_unit"] = unit
        else:
            raise protocol.Refused("the duration unit is seconds or minutes")
    if "polar_serve_duration" in changes:
        value = changes["polar_serve_duration"]
        if value in (None, ""):
            clean["polar_serve_duration"] = None
        else:
            unit = clean.get("polar_duration_unit", changes.get("_unit"))
            clean["polar_serve_duration"] = _valid_duration(value, unit if unit in DURATION_UNITS else None)
    return clean


# ---- state the guards read (kept in the readings; never persisted) -----------------------------------------

def busy(readings: dict[str, Any], now: float | None = None) -> bool:
    """May a feed still be running? Bounded, so a feed whose end was never heard cannot block for ever."""
    until = readings.get("polar_busy_until")
    return isinstance(until, (int, float)) and not isinstance(until, bool) and (time.time() if now is None else now) < until


def _refuse_if_busy(readings: dict[str, Any], what: str) -> None:
    if busy(readings):
        raise protocol.Refused(f"a feed is running or just started; {what} after it finishes, or press Stop")


# ---- messages --------------------------------------------------------------------------------------------

def serve(value: Any, msg_id: str, readings: dict[str, Any]) -> bytes:
    """Serve plate `value`: the feed-now plan write. One feed at a time; the duration is the test value until a unit is set."""
    plate = plate_of(value)
    _refuse_if_busy(readings, "feed again")
    duration, _unit, _test = serve_duration(readings.get("_settings"))
    tz = readings.get("_tz")
    local = datetime.now(tz) if tz is not None else datetime.now().astimezone()
    return protocol.message("WET_GRAIN_FEEDING_PLAN_SERVICE", msg_id=msg_id, plans=[{
        "planId": MANUAL_PLAN_ID,
        "executionTime": local.strftime("%H:%M"),
        "executionDay": local.strftime("%Y-%m-%d"),
        "plate": plate,
        "feedingDuration": duration,
        "feedNowState": True,
    }])


def stop(_value: Any, msg_id: str, readings: dict[str, Any]) -> bytes:
    """Stop the feed. Always allowed: stopping is the safe direction."""
    return protocol.message("WET_FOOD_FEED_STOP_SERVICE", msg_id=msg_id, planId=MANUAL_PLAN_ID)


def door(value: Any, msg_id: str, readings: dict[str, Any]) -> bytes:
    """Open or close the lid (`"open"` or `"close"`). Refused during a feed."""
    if value not in ("open", "close"):
        raise protocol.Refused("the lid is opened or closed")
    _refuse_if_busy(readings, "move the lid")
    return protocol.message("SWITCH_DOOR_SERVICE", msg_id=msg_id, barnDoorState=value == "open")


def move_plate(value: Any, msg_id: str, readings: dict[str, Any]) -> bytes:
    """Move the plate to 1, 2 or 3. Refused during a feed, and within a few seconds of the last move."""
    position = plate_of(value, "the plate position")
    _refuse_if_busy(readings, "move the plate")
    moved = readings.get("polar_plate_moved_at")
    if isinstance(moved, (int, float)) and not isinstance(moved, bool) and time.time() - moved < PLATE_MOVE_MIN_GAP_SECONDS:
        raise protocol.Refused("wait a few seconds between plate moves")
    return protocol.message("SET_PLATE_POS_SERVICE", msg_id=msg_id, platePosition=position)


def remembered(key: str, value: Any) -> dict[str, Any]:
    """What a successful send leaves on the readings (the guards above read them back)."""
    now = time.time()
    if key == "polar_busy_serve":
        return {"polar_busy_until": now + FEED_START_GRACE_SECONDS}
    if key == "polar_busy_stop":
        return {"polar_busy_until": min(now + STOP_SETTLE_SECONDS, now + FEED_RUNNING_SECONDS)}
    if key == "polar_plate":
        return {"polar_plate": int(value), "polar_plate_moved_at": now}
    return {}


def after_feed_event(step: str | None, finished: bool) -> dict[str, Any]:
    """The readings a `WET_GRAIN_OUTPUT_EVENT` leaves: a running step keeps the guard up, the end clears it. Whether the
    feed was ours or the feeder's own does not matter: the plate must not move under either."""
    if finished:
        return {"polar_busy_until": 0}
    if step is not None:
        return {"polar_busy_until": time.time() + FEED_RUNNING_SECONDS}
    return {}
