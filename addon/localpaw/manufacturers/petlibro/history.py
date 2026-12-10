"""Petlibro's part of the shared history (LPW-16): which readings it contributes and under which id.

The shared history store is keyed by an integer device id plus `(manufacturer, native_id)`. A Petlibro
device has only a serial, so `IdStore` hands out a **local integer id once per serial and keeps it for
good**, in a range PetKit never uses; forgetting a device does not release its id, so re-enrolling it
continues the same history. PetKit ids, Home Assistant ids and topics are untouched (ADR-0013, Identity).

Only what a report actually carried is sampled (`Service` passes the keys of the report it just parsed, never
the merged state, whose stale values would be re-recorded as new). Events are not projected: what a feeder
or RFID fountain event means is `reported` at best, and nothing here turns that into a count.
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
