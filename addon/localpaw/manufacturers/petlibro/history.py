"""Petlibro's part of the shared history (LPW-16): which readings it contributes and under which id.

The shared history store is keyed by an integer device id plus `(manufacturer, native_id)`. A Petlibro
device has only a serial, so `IdStore` hands out a **local integer id once per serial and keeps it for
good**, in a range PetKit never uses; forgetting a device does not release its id, so re-enrolling it
continues the same history. PetKit ids, Home Assistant ids and topics are untouched (ADR-0013, Identity).

Only what a report actually carried is sampled (`Service` passes the keys of the report it just parsed, never
the merged state, whose stale values would be re-recorded as new). Events are not projected into counts (LPW-159): a
dispense or a drink is filed as a report, as the device said it, at receipt time, with `grade` "reported" in its content.
PetKit's visit and cleaning projections skip anything that is not PetKit's, so none of these becomes one. Only the
feeders whose dispense report has been run on a real device by Petlibro Local (the One RFID and the Granary) and the
fountains' own drink tracker are filed; the Polar, the Air and the camera Granary are not, until they have been.
"""
from __future__ import annotations

import json
import logging
import math
import os
import tempfile
from typing import Any

from localpaw.core.identity import DeviceIdentity

log = logging.getLogger(__name__)

MANUFACTURER = "petlibro"

#: First local id. PetKit device ids are far below it; one range, one direction, so the two never meet.
ID_BASE = 2_000_000_000
ID_LIMIT = 2_147_483_647

#: Petlibro reading key -> (shared reading id, unit, provenance). Booleans (pump, light) are states, not
#: readings, and a date (`filter_due_ms`) is not a sample; both stay out.
READINGS: dict[str, tuple[str, str, str]] = {
    "water_grams": ("water.level", "g", "reported"),
    "battery_percent": ("device.battery", "%", "reported"),
}


def identity_for(serial: str) -> DeviceIdentity:
    return DeviceIdentity(MANUFACTURER, serial)


def readings_from(readings: dict[str, Any], fresh: set[str]) -> list[tuple[str, float, str, str]]:
    """Finite numbers among the keys this report carried; anything else is never stored as zero."""
    out = []
    for key in sorted(fresh):
        spec = READINGS.get(key)
        value = readings.get(key)
        if spec is None or isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        number = float(value)
        if math.isfinite(number):
            out.append((spec[0], number, spec[1], spec[2]))
    return out


class IdStore:
    """Serial -> local integer id, persisted atomically as JSON. Never raises on a damaged file."""

    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self._path = os.fspath(path) if path else None
        self._ids: dict[str, int] = {}
        self._load()

    def _load(self) -> None:
        if not self._path or not os.path.exists(self._path):
            return
        try:
            with open(self._path, encoding="utf-8") as fh:
                raw = json.load(fh)
        except (OSError, ValueError):
            log.warning("Petlibro history ids could not be read from %s; starting empty", self._path)
            return
        if isinstance(raw, dict):
            self._ids = {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, int)
                         and not isinstance(v, bool) and ID_BASE <= v <= ID_LIMIT}

    def _save(self) -> None:
        if not self._path:
            return
        directory = os.path.dirname(self._path) or "."
        try:
            fd, tmp = tempfile.mkstemp(dir=directory, prefix=".petlibro_ids.")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self._ids, fh, sort_keys=True)
            os.replace(tmp, self._path)
        except OSError:
            log.exception("Could not save Petlibro history ids to %s", self._path)

    def id_for(self, serial: str) -> int:
        """The device's id, issued on first sight. Raises only if the range is exhausted."""
        known = self._ids.get(serial)
        if known is not None:
            return known
        issued = max(self._ids.values(), default=ID_BASE - 1) + 1
        if issued > ID_LIMIT:
            raise OverflowError("no Petlibro history ids left")
        self._ids[serial] = issued
        self._save()
        return issued

    def known(self, serial: str) -> int | None:
        return self._ids.get(serial)


async def record_readings(store: Any, ids: IdStore, serial: str, model: str,
                          readings: dict[str, Any], fresh: set[str], source: str = "mqtt") -> None:
    """Hand this report's readings to the shared store. A history failure never reaches the device."""
    if store is None:
        return
    samples = readings_from(readings, fresh)
    if not samples:
        return
    try:
        await store.record_readings(identity_for(serial), ids.id_for(serial), model, samples, source)
    except Exception:
        log.exception("Could not record Petlibro readings for %s", serial)


#: Models whose `GRAIN_OUTPUT_EVENT` is a dispense report Petlibro Local has seen on real hardware.
DISPENSE_MODELS = frozenset({"PLAF301", "PLAF103"})
GRADE = "reported"


def feed_event(model: str, fresh: dict[str, Any], now: float) -> dict[str, Any] | None:
    """The shared-history row for one decoded dispense, or None for a model or a report that says nothing about it.

    `event_type` is `feed_dispensed` for a feed that finished as asked, otherwise `feed_<result>` (short, failed, busy):
    the words the device's own result gave, never a guess. Portions are what came out, `requested` what was asked."""
    result = fresh.get("last_feed_result")
    if model not in DISPENSE_MODELS or not isinstance(result, str) or not result:
        return None
    word = "dispensed" if result == "OK" else "".join(c for c in result.lower() if c.isalnum())[:16] or "unknown"
    content = {k: fresh[k] for k in ("last_feed_portions", "last_feed_requested", "last_feed_source", "last_feed_error")
               if fresh.get(k) is not None}
    content = {k.removeprefix("last_feed_"): v for k, v in content.items()}
    content.update(result=result[:16], grade=GRADE)
    uid = f"feed:{int(now * 1000)}:{word}:{content.get('portions', '')}"
    return {"uid": uid, "event_type": f"feed_{word}", "event_kind": "feeding", "content": content}


def drink_event(drink: dict[str, Any], tag: str | None, now: float) -> dict[str, Any]:
    """The shared-history row for one finished drink, as the fountain's own tracker measured it (millilitres and seconds)."""
    content: dict[str, Any] = {"grade": GRADE}
    grams, seconds = drink.get("fluctuatingWeight"), drink.get("fluctuatingSeconds")
    if isinstance(grams, (int, float)) and not isinstance(grams, bool):
        content["ml"] = round(float(grams), 1)
    if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and seconds > 0:
        content["seconds"] = round(float(seconds), 1)
    if tag:
        content["tag"] = tag[:128]
    return {"uid": f"drink:{int(now * 1000)}", "event_type": "drink", "event_kind": "drinking", "content": content}


def litter_event(event: dict[str, Any], now: float) -> dict[str, Any] | None:
    """The shared-history row for one Luma visit or cleaning (`luma.Tracker`), or None for anything else. Graded
    `reported`: the device's own words, never a count. The device's clock stamps `ts`; receipt time stays `now`."""
    kind = event.get("type")
    if kind not in ("litter_visit", "litter_clean"):
        return None
    content: dict[str, Any] = {"grade": GRADE}
    for key in ("duration_secs", "weight_grams"):
        value = event.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            content[key] = value
    findings = event.get("findings")
    if isinstance(findings, list):
        content["findings"] = [str(f)[:32] for f in findings[:6]]
    ts = event.get("ts")
    uid = f"{kind}:{int(ts) if isinstance(ts, (int, float)) and not isinstance(ts, bool) else int(now * 1000)}"
    return {"uid": uid, "event_type": kind, "event_kind": "toilet" if kind == "litter_visit" else "cleaning",
            "content": content}


async def record_event(store: Any, ids: IdStore, serial: str, model: str, row: dict[str, Any], now: float,
                       source: str = "mqtt", pet_id: int | None = None) -> None:
    """Hand one report to the shared store. A history failure never reaches the device."""
    if store is None:
        return
    try:
        await store.record_history_event(identity_for(serial), ids.id_for(serial), model, uid=row["uid"],
                                         event_type=row["event_type"], event_kind=row["event_kind"],
                                         received_at=now, source=source, content=row["content"], pet_id=pet_id)
    except Exception:
        log.exception("Could not record a Petlibro event for %s", serial)
