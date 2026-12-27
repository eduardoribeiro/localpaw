"""The dispenses a feeder reported, kept so the panel's Timeline can list them (LPW-221).

What it is and is not: each row is one dispense event **as the device reported it** (portions out, portions asked for,
why, and how it ended), filed under OUR clock when it arrived, never the device's, which is wrong on a device that has
lost its time (LPW-110). It is a log for the owner to read. It is not the shared history, it is not counted into a
total, and nothing is projected from it: the meaning of a feeder's events is still `reported` and not verified on
hardware (LPW-159), and the project does not turn unverified semantics into counts.

One JSON file written atomically, the oldest dropped after `KEEP_DAYS`, capped per device so a faulty feeder cannot grow
it without bound.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
from typing import Any

log = logging.getLogger(__name__)

KEEP_DAYS = 60
MAX_PER_DEVICE = 2000
#: A feeder repeats a dispense event until it is acknowledged, so the same report twice inside this is one dispense.
DEDUP_SECONDS = 20
NONE = -1


class FeedLog:
    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self._path = os.fspath(path) if path else None
        #: serial -> [[ts, portions, requested, source, result], ...] oldest first. -1 is "the device did not say".
        self._rows: dict[str, list[list[Any]]] = {}
        self._load()

    def _load(self) -> None:
        if not self._path or not os.path.exists(self._path):
            return
        try:
            with open(self._path, encoding="utf-8") as fh:
                raw = json.load(fh)
        except (OSError, ValueError):
            log.warning("Petlibro feed log could not be read from %s; starting empty", self._path)
            return
        if not isinstance(raw, dict):
            return
        number = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)  # noqa: E731
        for serial, rows in raw.items():
            if isinstance(serial, str) and isinstance(rows, list):
                self._rows[serial] = [[float(r[0]), int(r[1]), int(r[2]), r[3], r[4]] for r in rows
                                      if isinstance(r, list) and len(r) == 5 and number(r[0]) and number(r[1])
                                      and number(r[2]) and isinstance(r[3], str) and isinstance(r[4], str)]

    def _save(self) -> None:
        if not self._path:
            return
        try:
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self._path) or ".", prefix=".petlibro_feeds.")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self._rows, fh, separators=(",", ":"))
            os.replace(tmp, self._path)
        except OSError:
            log.exception("Could not save the Petlibro feed log to %s", self._path)

    def record(self, serial: str, fresh: dict[str, Any], now: float) -> bool:
        """File one dispense from a decoded `GRAIN_OUTPUT_EVENT` (`feeder.decode_grain_output`). False for a repeat or
        for an event that said nothing about the dispense."""
        result = fresh.get("last_feed_result")
        if not isinstance(result, str):
            return False

        def number(key: str) -> int:
            value = fresh.get(key)
            return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else NONE

        row = [now, number("last_feed_portions"), number("last_feed_requested"),
               str(fresh.get("last_feed_source") or "")[:32], result[:16]]
        rows = self._rows.setdefault(serial, [])
        if any(now - r[0] < DEDUP_SECONDS and r[1:] == row[1:] for r in rows[-5:]):
            return False
        rows.append(row)
        cutoff = now - KEEP_DAYS * 86400
        self._rows[serial] = [r for r in rows if r[0] >= cutoff][-MAX_PER_DEVICE:]
        self._save()
        return True

    def between(self, serial: str, start: float, end: float) -> list[dict[str, Any]]:
        """The dispenses in `[start, end)`, newest first, as plain data."""
        return [{"ts": r[0], "portions": None if r[1] == NONE else r[1], "requested": None if r[2] == NONE else r[2],
                 "source": r[3], "result": r[4]}
                for r in reversed(self._rows.get(serial, [])) if start <= r[0] < end]
