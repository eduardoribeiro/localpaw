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
        #: serial -> [[ts, grams, seconds] or [ts, grams, seconds, tag], ...] oldest first. The tag (an RFID fountain's
        #: collar) is kept as the device said it; which pet it is is decided when read, so naming a pet later also names
        #: its earlier drinks.
        self._drinks: dict[str, list[list[Any]]] = {}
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
                self._drinks[serial] = [[float(r[0]), float(r[1]), float(r[2]), *([r[3]] if len(r) == 4 else [])]
                                        for r in rows
                                        if isinstance(r, list) and len(r) in (3, 4)
                                        and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in r[:3])
                                        and (len(r) == 3 or (isinstance(r[3], str) and r[3]))]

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

    def record(self, serial: str, grams: Any, seconds: Any, now: float, tag: str | None = None,
               min_grams: float | None = None) -> bool:
        """File one finished drink, with the tag at the bowl if there was one. False when it is noise, out of range or
        a repeat of the last one. `min_grams` is the owner's smallest drink for this fountain (default `MIN_DRINK_G`)."""
        floor = min_grams if isinstance(min_grams, (int, float)) and not isinstance(min_grams, bool) and min_grams > 0 \
            else MIN_DRINK_G
        if isinstance(grams, bool) or not isinstance(grams, (int, float)) or not floor <= grams <= MAX_DRINK_G:
            return False
        secs = float(seconds) if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) else 0.0
        rows = self._drinks.setdefault(serial, [])
        if rows and now - rows[-1][0] < DEDUP_SECONDS:
            return False
        rows.append([now, float(grams), secs, *([tag[:128]] if isinstance(tag, str) and tag else [])])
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
            if rows[-1][2] > 0:  # 0 is "the device did not say", not an instant drink
                out["last_drink_s"] = rows[-1][2]
        return out

    def between(self, serial: str, start: float, end: float) -> list[dict[str, Any]]:
        """The drinks in `[start, end)`, newest first, as plain data (`tag` only when the fountain said whose)."""
        return [{"ts": r[0], "ml": r[1], "seconds": r[2] or None, "tag": r[3] if len(r) == 4 else None}
                for r in reversed(self._drinks.get(serial, [])) if start <= r[0] < end]

    def by_tag(self, serial: str, tz: tzinfo, now: float, days: int = 7) -> dict[str, dict[str, Any]]:
        """Per tag seen at this fountain: today's drinks and water, the last drink, and the last `days` days (today
        last) as `{day, drinks, ml}`. Drinks with no tag are not in it."""
        bounds = [(day_bounds(now, tz, back), back) for back in range(days - 1, -1, -1)]
        out: dict[str, dict[str, Any]] = {}
        for row in self._drinks.get(serial, []):
            if len(row) < 4:
                continue
            entry = out.setdefault(row[3], {"last_drink_at": 0.0, "last_drink_ml": 0.0, "last_drink_s": None, "history": [
                {"day": datetime.fromtimestamp(start, tz).date().isoformat(), "drinks": 0, "ml": 0.0}
                for (start, _), _ in bounds]})
            if row[0] >= entry["last_drink_at"]:
                entry["last_drink_at"], entry["last_drink_ml"] = row[0], row[1]
                entry["last_drink_s"] = row[2] if row[2] > 0 else None
            for slot, ((start, end), _) in zip(entry["history"], bounds, strict=True):
                if start <= row[0] < end:
                    slot["drinks"] += 1
                    slot["ml"] = round(slot["ml"] + row[1], 1)
        for entry in out.values():
            today = entry["history"][-1]
            entry["drinks_today"], entry["water_today_ml"] = today["drinks"], today["ml"]
        return out
