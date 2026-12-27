"""A fountain's upkeep: when the filter is due, when it was last cleaned, and how long each lasts (LPW-102).

Behaviour follows Petlibro Local (MIT, v2026.12.x: `cleaning_days_left` in `ha_mqtt.py` and `_fountain_maint_command`
in `devices.py`), written here against LocalPaw's own store. Facts it rests on, all `reported`:

* The filter's due date is the DEVICE's own attribute, `filterNextReplacementTimestamp` in milliseconds. Resetting the
  filter writes now plus the filter's life to it. Some firmware never reports it back (their issue #12), so what was
  asked is kept in the readings as well, otherwise the date would stay blank after a reset.
* The days are ROUNDED UP, so "3 days" is exactly when a 3-day warning starts, and never negative.
* Cleaning is LOCAL knowledge: the device has no cleaning date, so "Mark cleaned" records now here and nothing is sent.
  Until one is recorded there is no days-remaining and no overdue, which is unknown, not fine.
* Filter life (default 30 days, 1 to 365) and the cleaning interval (default 30 days, 1 to 365) are settings kept here.

A feeder with a desiccant tray (the One RFID and the Granary) has three more items of the same kind (LPW-200, from
`device_types/feeders/maintenance.py` in the same project): the desiccant pack (14 days), the food bowl (7) and the
housing (30). Each is recorded locally when the owner presses its button, counts down from then, and is "due" from a
few days before it runs out (3 for the desiccant and the housing, 1 for the bowl; never more than half the interval, so
a short custom interval still gets a sensible warning). Before one is recorded there is nothing to count: unknown.

One JSON file, written atomically; a damaged file starts empty and never raises.
"""
from __future__ import annotations

import json
import logging
import math
import os
import tempfile
from typing import Any

log = logging.getLogger(__name__)

DEFAULT_FILTER_LIFE_DAYS = 30
DEFAULT_CLEANING_INTERVAL_DAYS = 30
MAX_DAYS = 365
#: "Filter due soon": the same three days Petlibro Local starts warning at.
FILTER_SOON_DAYS = 3


#: A feeder's upkeep items: name -> (default interval in days, days of warning before it runs out).
#: `food` is the calendar backup for the hopper sensor, which is not always right (`surplusGrain`): the days since the
#: owner last filled the tank, due the day the interval is up (Petlibro Local's `food_refill_due`, 14 days).
FEEDER_ITEMS: dict[str, tuple[int, int]] = {"desiccant": (14, 3), "bowl": (7, 1), "housing": (30, 3), "food": (14, 0)}
#: The models that have them: the One RFID, the Granary and the Granary camera feeder (which behaves like it).
FEEDER_UPKEEP_MODELS = frozenset({"PLAF301", "PLAF103", "PLAF203"})


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def days_left(due_epoch_s: Any, now: float) -> int | None:
    """Whole days to a deadline, rounded up and never negative; None when there is no date."""
    if not _number(due_epoch_s):
        return None
    return max(0, math.ceil((due_epoch_s - now) / 86400))


def _whole_days(value: Any) -> int | None:
    if not _number(value) or value != int(value) or not 1 <= int(value) <= MAX_DAYS:
        return None
    return int(value)


class MaintenanceStore:
    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self._path = os.fspath(path) if path else None
        self._data: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        if not self._path or not os.path.exists(self._path):
            return
        try:
            with open(self._path, encoding="utf-8") as fh:
                raw = json.load(fh)
        except (OSError, ValueError):
            log.warning("Petlibro maintenance settings could not be read from %s; starting empty", self._path)
            return
        if isinstance(raw, dict):
            self._data = {k: dict(v) for k, v in raw.items() if isinstance(k, str) and isinstance(v, dict)}

    def _save(self) -> None:
        if not self._path:
            return
        try:
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self._path) or ".", prefix=".petlibro_maint.")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self._data, fh, sort_keys=True)
            os.replace(tmp, self._path)
        except OSError:
            log.exception("Could not save the Petlibro maintenance settings to %s", self._path)

    def filter_life_days(self, serial: str) -> int:
        return _whole_days(self._data.get(serial, {}).get("filter_life_days")) or DEFAULT_FILTER_LIFE_DAYS

    def cleaning_interval_days(self, serial: str) -> int:
        return _whole_days(self._data.get(serial, {}).get("cleaning_interval_days")) or DEFAULT_CLEANING_INTERVAL_DAYS

    def last_cleaned(self, serial: str) -> float | None:
        value = self._data.get(serial, {}).get("last_cleaned_s")
        return float(value) if _number(value) else None

    def set_filter_life(self, serial: str, days: Any) -> int:
        """Raises ValueError for anything but a whole number of days from 1 to 365."""
        whole = _whole_days(days)
        if whole is None:
            raise ValueError(f"the filter's life is a whole number of days from 1 to {MAX_DAYS}")
        self._data.setdefault(serial, {})["filter_life_days"] = whole
        self._save()
        return whole

    def set_cleaning_interval(self, serial: str, days: Any) -> int:
        whole = _whole_days(days)
        if whole is None:
            raise ValueError(f"the cleaning interval is a whole number of days from 1 to {MAX_DAYS}")
        self._data.setdefault(serial, {})["cleaning_interval_days"] = whole
        self._save()
        return whole

    def mark_cleaned(self, serial: str, now: float) -> float:
        self._data.setdefault(serial, {})["last_cleaned_s"] = float(now)
        self._save()
        return now

    def item_interval(self, serial: str, item: str) -> int:
        return _whole_days(self._data.get(serial, {}).get(f"{item}_interval_days")) or FEEDER_ITEMS[item][0]

    def item_last(self, serial: str, item: str) -> float | None:
        value = self._data.get(serial, {}).get(f"{item}_last_s")
        return float(value) if _number(value) else None

    def set_item_interval(self, serial: str, item: str, days: Any) -> int:
        whole = _whole_days(days)
        if whole is None:
            raise ValueError(f"the {item} interval is a whole number of days from 1 to {MAX_DAYS}")
        self._data.setdefault(serial, {})[f"{item}_interval_days"] = whole
        self._save()
        return whole

    def mark_item(self, serial: str, item: str, now: float) -> float:
        self._data.setdefault(serial, {})[f"{item}_last_s"] = float(now)
        self._save()
        return now

    def feeder_figures(self, serial: str, now: float) -> dict[str, Any]:
        """The three items' settings always, and for each one done, its days left (rounded up, never negative) and
        whether it is due (inside its warning window, or past it)."""
        out: dict[str, Any] = {}
        for item, (_, lead) in FEEDER_ITEMS.items():
            interval = self.item_interval(serial, item)
            out[f"{item}_interval_days"] = interval
            if (last := self.item_last(serial, item)) is not None:
                left = interval - (now - last) / 86400
                out[f"{item}_days"] = max(0, math.ceil(left))
                out[f"{item}_due"] = left <= min(lead, interval // 2)
        return out

    def forget(self, serial: str) -> None:
        if self._data.pop(serial, None) is not None:
            self._save()

    def figures(self, serial: str, filter_due_ms: Any, now: float) -> dict[str, Any]:
        """What the entities read: the two settings always, the days only once there is a date to count to."""
        out: dict[str, Any] = {"filter_life_days": self.filter_life_days(serial),
                               "cleaning_interval_days": self.cleaning_interval_days(serial)}
        if (days := days_left(filter_due_ms / 1000 if _number(filter_due_ms) else None, now)) is not None:
            out["filter_days"] = days
            out["filter_due_soon"] = days <= FILTER_SOON_DAYS
        if (last := self.last_cleaned(serial)) is not None:
            left = days_left(last + out["cleaning_interval_days"] * 86400, now)
            out["cleaning_days"] = left
            out["cleaning_overdue"] = left == 0
        return out


#: Local controls (nothing is sent to the device): name -> parser of a Home Assistant payload, None for junk.
def _parse_press(text: str) -> Any:
    return True if text.strip().upper() == "PRESS" else None


def _parse_days(text: str) -> Any:
    try:
        number = float(text.strip())
    except ValueError:
        return None
    return int(number) if number == int(number) else None


LOCAL_CONTROLS = {"mark_cleaned": _parse_press, "reset_filter": _parse_press,
                  "filter_life": _parse_days, "cleaning_interval": _parse_days,
                  **{f"mark_{item}": _parse_press for item in FEEDER_ITEMS},
                  **{f"{item}_interval": _parse_days for item in FEEDER_ITEMS}}
