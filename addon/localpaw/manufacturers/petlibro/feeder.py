"""The Petlibro feeders (PLAF301 One RFID, PLAF103 Granary, PLAF109 Polar, PLAF203, PLAF108): what they report.

`reported` only (docs/protocols/petlibro.md): written from the reference project's published notes, not yet seen
on a feeder here. LPW-104's first slice is the read side (a dispense event, and what must be acknowledged). Feed Now
is the one thing here that moves food: it is built for a range the model is known to accept, sent once, and never
retried or queued, because a feed that arrives late or twice is a feed nobody asked for.
"""
from __future__ import annotations

from typing import Any

from localpaw.manufacturers.petlibro import plans, protocol
from localpaw.utils.coerce import to_int

#: What `type` means in a dispense event (`reported`).
FEED_SOURCES = {1: "scheduled", 2: "feed now", 3: "button"}

#: Events a feeder expects acknowledged, and the fields the acknowledgement must repeat (`reported`).
ACKED_EVENTS = {"GRAIN_OUTPUT_EVENT": ("execStep",), "WET_GRAIN_OUTPUT_EVENT": ("execStep",)}


def decode_attributes(attrs: dict[str, Any]) -> dict[str, Any]:
    """A feeder's attribute report. No attribute name is confirmed for a feeder yet, so nothing is read; absence is
    not a value, and a guessed name would be a reading nobody can trust."""
    return {}


def decode_grain_output(event: dict[str, Any]) -> dict[str, Any]:
    """A dispense event: how many portions came out, why, and whether it finished.

    `feed_completed` is `finished` with a positive `actualGrainNum`, the notes' definition of a completed dispense;
    anything else (a stopped or empty dispense) is reported as not completed and is never counted as a meal.
    """
    portions = to_int(event.get("actualGrainNum"), None)
    completed = bool(event.get("finished")) and portions is not None and portions > 0
    out: dict[str, Any] = {"feed_completed": completed,
                           "last_feed_result": "completed" if completed else "not completed"}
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
