"""The drinks a fountain's `water_cap` tracker has finished, kept so today's and yesterday's water can be summed.

Small on purpose: one JSON file written atomically, each drink a few numbers, the oldest dropped after `KEEP_DAYS`.
Days are cut at LOCAL midnight in the zone the add-on resolved, and the end of a day is the next midnight localized, never
`start + 86400` (DST makes days 23 and 25 hours long). The time a drink is filed under is OUR clock when it finished,
not the device's, which is wrong on a device that has lost its time (LPW-110).

`reported`: what counts as a drink is Petlibro Local's reading of captures (see `water_cap.py`), and a gram on the
scale is read as a millilitre of water. A drink under `MIN_DRINK_G` is noise and a second one inside `DEDUP_SECONDS` of the
last is taken for the same event, both as Petlibro Local does.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
from datetime import datetime, time as dtime, timedelta, tzinfo
from typing import Any

log = logging.getLogger(__name__)

KEEP_DAYS = 60
MIN_DRINK_G = 5
MAX_DRINK_G = 800
DEDUP_SECONDS = 15
#: A hard cap per device, so a faulty scale cannot grow the file without bound.
MAX_PER_DEVICE = 5000


def day_bounds(now: float, tz: tzinfo, days_back: int = 0) -> tuple[float, float]:
    """Local midnight to the next local midnight of the day `days_back` days before the one containing `now`."""
    day = datetime.fromtimestamp(now, tz).date() - timedelta(days=days_back)
    start = datetime.combine(day, dtime.min, tzinfo=tz)
    end = datetime.combine(day + timedelta(days=1), dtime.min, tzinfo=tz)
    return start.timestamp(), end.timestamp()


class DrinkLog:
    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self._path = os.fspath(path) if path else None
        self._drinks: dict[str, list[list[float]]] = {}  # serial -> [[ts, grams, seconds], ...] oldest first
        self._load()

    def _load(self) -> None:
        if not self._path or not os.path.exists(self._path):
            return
        try:
            with open(self._path, encoding="utf-8") as fh:
                raw = json.load(fh)
        except (OSError, ValueError):
            log.warning("Petlibro drink log could not be read from %s; starting empty", self._path)
            return
        if not isinstance(raw, dict):
            return
        for serial, rows in raw.items():
            if isinstance(serial, str) and isinstance(rows, list):
                self._drinks[serial] = [[float(r[0]), float(r[1]), float(r[2])] for r in rows
                                        if isinstance(r, list) and len(r) == 3
                                        and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in r)]

    def _save(self) -> None:
        if not self._path:
            return
        try:
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self._path) or ".", prefix=".petlibro_drinks.")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self._drinks, fh, separators=(",", ":"))
            os.replace(tmp, self._path)
        except OSError:
            log.exception("Could not save the Petlibro drink log to %s", self._path)

    def record(self, serial: str, grams: Any, seconds: Any, now: float) -> bool:
        """File one finished drink. False when it is noise, out of range or a repeat of the last one."""
        if isinstance(grams, bool) or not isinstance(grams, (int, float)) or not MIN_DRINK_G <= grams <= MAX_DRINK_G:
            return False
        secs = float(seconds) if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) else 0.0
        rows = self._drinks.setdefault(serial, [])
        if rows and now - rows[-1][0] < DEDUP_SECONDS:
            return False
        rows.append([now, float(grams), secs])
        cutoff = now - KEEP_DAYS * 86400
        self._drinks[serial] = [r for r in rows if r[0] >= cutoff][-MAX_PER_DEVICE:]
        self._save()
        return True

    def known(self, serial: str) -> bool:
        return serial in self._drinks

    def figures(self, serial: str, tz: tzinfo, now: float) -> dict[str, Any]:
        """`water_today_ml`, `water_yesterday_ml`, `drinks_today`, and the last drink's time and amount."""
        rows = self._drinks.get(serial, [])
        t0, t1 = day_bounds(now, tz)
        y0, y1 = day_bounds(now, tz, 1)
        out: dict[str, Any] = {
            "water_today_ml": round(sum(r[1] for r in rows if t0 <= r[0] < t1), 1),
            "water_yesterday_ml": round(sum(r[1] for r in rows if y0 <= r[0] < y1), 1),
            "drinks_today": sum(1 for r in rows if t0 <= r[0] < t1),
        }
        if rows:
            out["last_drink_at"], out["last_drink_ml"] = rows[-1][0], rows[-1][1]
        return out
