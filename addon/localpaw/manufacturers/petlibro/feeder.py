"""The Petlibro feeders (PLAF301 One RFID, PLAF103 Granary, PLAF109 Polar, PLAF203, PLAF108): what they report.

`reported` only (docs/protocols/petlibro.md): written from the reference project's published notes, not yet seen
on a feeder here. This first slice (LPW-104) is the read side: it decodes a dispense event and says what must be
acknowledged. It sends nothing that moves food: Feed Now and the feeding plan come after it, behind the command
receipts, and a dispense is never retried.
"""
from __future__ import annotations

from typing import Any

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
