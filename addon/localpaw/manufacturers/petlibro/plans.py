"""A feeder's feeding plan as LocalPaw keeps it (LPW-104, `reported`, nothing here moves food).

The plan is the owner's: meals at a **local** time on some local weekdays, each a number of portions. It is stored
and shown (next meal); it is not sent to a feeder yet, so it says `on_device: false` and the clock guard of LPW-110
does not trust it. The reference notes say a device's plan is in **UTC**, with `repeatDay` as the weekdays *of the UTC
time*, so a local 00:30 on Monday is a Sunday plan, and the same local time is a different UTC time either side of
a daylight-saving change. `utc_form` is that conversion, written and tested here so the sender that comes next cannot
get it wrong, and so a plan sent in winter is known to be an hour out in summer unless it is sent again.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from typing import Any

from localpaw.utils.jsonio import atomic_write_text

log = logging.getLogger(__name__)

#: Portions a meal may carry, by model, from the reference notes. A model not listed has no known range (the Polar
#: has plates, not portions), so no plan is stored for it: a number we cannot bound is not one we accept.
#: The most portions one meal or Feed now may dispense, per model. The One RFID and the Granary take 12, as the Petlibro
#: app lets them (Petlibro Local, Granary issue #14 and One RFID PR #36; `reported`). The camera Granary and the Air have
#: no figure of their own anywhere, so they get the 5 Petlibro Local uses for a model it has no limit for: low enough
#: that a wrong guess costs a small meal, not a large one. The Polar has plates, not portions, so it has none.
PORTION_LIMITS: dict[str, int] = {"PLAF301": 12, "PLAF103": 12, "PLAF203": 5, "PLAF108": 5}
MAX_MEALS = 24


class PlanError(ValueError):
    """A plan that must not be stored, with the reason in words."""


@dataclass(frozen=True)
class Meal:
    at: str                 # local "HH:MM"
    days: tuple[int, ...]   # local weekdays, Monday 0 .. Sunday 6
    portions: int
    enabled: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {"at": self.at, "days": list(self.days), "portions": self.portions, "enabled": self.enabled}


def parse_meals(model: str, raw: Any) -> list[Meal]:
    """Validate a list of meals from the API. Raises `PlanError`; never returns a half-valid plan."""
    limit = PORTION_LIMITS.get(model)
    if limit is None:
        raise PlanError("no feeding plan is kept for this model yet: its portion range is not known")
    if not isinstance(raw, list) or len(raw) > MAX_MEALS:
        raise PlanError(f"a plan is a list of at most {MAX_MEALS} meals")
    meals: list[Meal] = []
    for i, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise PlanError(f"meal {i} is not an object")
        at = item.get("at")
        try:
            parsed = datetime.strptime(at, "%H:%M") if isinstance(at, str) and len(at) == 5 else None
        except ValueError:
            parsed = None
        if parsed is None:
            raise PlanError(f"meal {i}: time must be HH:MM, 00:00 to 23:59")
        days = item.get("days", list(range(7)))
        if not isinstance(days, list) or not days or any(isinstance(d, bool) or not isinstance(d, int)
                                                         or not 0 <= d <= 6 for d in days):
            raise PlanError(f"meal {i}: days are weekdays 0 (Monday) to 6 (Sunday)")
        portions = item.get("portions")
        if isinstance(portions, bool) or not isinstance(portions, int) or not 1 <= portions <= limit:
            raise PlanError(f"meal {i}: portions must be a whole number from 1 to {limit} for this model")
        enabled = item.get("enabled", True)
        if not isinstance(enabled, bool):
            raise PlanError(f"meal {i}: enabled must be true or false")
        meals.append(Meal(at, tuple(sorted(set(days))), portions, enabled))
    return sorted(meals, key=lambda m: (m.at, m.days))


def _local_dt(day: date, at: str, tz: tzinfo) -> datetime:
    return datetime.combine(day, time(int(at[:2]), int(at[3:])), tzinfo=tz)


def occurrences(meals: list[Meal], tz: tzinfo, start_s: float, end_s: float) -> list[tuple[float, Meal]]:
    """Every enabled meal that falls in `[start_s, end_s]` (epoch seconds), in order. Days are cut at LOCAL midnight
    and walked one local date at a time, so a window across midnight or a daylight-saving change is right."""
    if end_s < start_s:
        return []
    first = datetime.fromtimestamp(start_s, tz).date() - timedelta(days=1)
    last = datetime.fromtimestamp(end_s, tz).date() + timedelta(days=1)
    out: list[tuple[float, Meal]] = []
    day = first
    while day <= last:
        for meal in meals:
            if meal.enabled and day.weekday() in meal.days:
                moment = _local_dt(day, meal.at, tz).timestamp()
                if start_s <= moment <= end_s:
                    out.append((moment, meal))
        day += timedelta(days=1)
    return sorted(out, key=lambda x: x[0])


def next_meal(meals: list[Meal], tz: tzinfo, now_s: float) -> tuple[float, Meal] | None:
    """The next enabled meal after `now_s`, looking a week and a day ahead; None when there is none."""
    found = occurrences(meals, tz, now_s + 0.001, now_s + 8 * 86400)
    return found[0] if found else None


def utc_form(meal: Meal, tz: tzinfo, reference: date) -> list[tuple[str, tuple[int, ...]]]:
    """The meal as a device's UTC plan would hold it: `[("HH:MM" in UTC, UTC weekdays)]`, for the week containing
    `reference`. Local weekdays are converted one by one, so a local time on the far side of UTC midnight lands on
    the neighbouring weekday. More than one entry means the week crosses a daylight-saving change."""
    monday = reference - timedelta(days=reference.weekday())
    by_time: dict[str, set[int]] = {}
    for weekday in meal.days:
        moment = _local_dt(monday + timedelta(days=weekday), meal.at, tz).astimezone(timezone.utc)
        by_time.setdefault(moment.strftime("%H:%M"), set()).add(moment.weekday())
    return [(t, tuple(sorted(d))) for t, d in sorted(by_time.items())]


#: First `planId` we hand out. The reference notes use random ids in this range and keep one per meal across edits;
#: whether the feeder needs an id to replace an entry is unconfirmed, so ours are stable (the same meal keeps its
#: id on every send) and a feeder's echo can be matched to what was sent.
PLAN_ID_BASE = 5_000_000


def plan_id_of(meals: list[Meal], meal: Meal) -> int | None:
    """The `planId` `wire_items` gives `meal` (its first entry: a week across a daylight-saving change adds
    `+1` for the second), or None if it is disabled or not in `meals`. Ids of one meal share `id // 10`."""
    enabled = [m for m in meals if m.enabled]
    return PLAN_ID_BASE + enabled.index(meal) * 10 if meal in enabled else None


def wire_items(meals: list[Meal], tz: tzinfo, reference: date, sync_ms: int) -> list[dict[str, Any]]:
    """The meals as `FEEDING_PLAN_SERVICE` items (`reported`, never seen by LocalPaw on a feeder): enabled meals only,
    `executionTime` in UTC, `repeatDay` the **UTC** weekdays as 1 (Monday) to 7 (Sunday) (ours are 0 to 6),
    `grainNum` the portions, `enableAudio` off with `audioTimes` 1, `syncTime` in milliseconds, sorted by time.

    A week that crosses a daylight-saving change gives one meal two items (two UTC times), each with its own id.
    """
    items: list[dict[str, Any]] = []
    for index, meal in enumerate(meal for meal in meals if meal.enabled):
        for part, (at, days) in enumerate(utc_form(meal, tz, reference)):
            items.append({"planId": PLAN_ID_BASE + index * 10 + part, "executionTime": at,
                          "repeatDay": [d + 1 for d in days], "enableAudio": False, "audioTimes": 1,
                          "grainNum": meal.portions, "syncTime": sync_ms})
    return sorted(items, key=lambda item: (item["executionTime"], item["planId"]))


class PlanStore:
    """Plans by serial, in one JSON file written atomically. A damaged file starts empty and says so."""

    def __init__(self, path: str) -> None:
        self._path = path
        self._plans: dict[str, list[Meal]] = {}
        #: What was last acknowledged by each feeder, as a digest of the plan: the plan is on the device only while
        #: this still equals the stored plan's digest, so any edit makes it unknown again until it is re-sent.
        self._sent: dict[str, str] = {}
        self._load()

    def _load(self) -> None:
        if not os.path.exists(self._path):
            return
        try:
            with open(self._path, encoding="utf-8") as f:
                data = json.load(f)
            for serial, meals in (data.get("plans") or {}).items():
                self._plans[str(serial)] = [
                    Meal(m["at"], tuple(m["days"]), int(m["portions"]), bool(m.get("enabled", True))) for m in meals]
            sent = data.get("sent")
            self._sent = {str(k): str(v) for k, v in sent.items()} if isinstance(sent, dict) else {}
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            log.warning("Petlibro feeding plans at %s could not be read (%s); starting with none", self._path, exc)
            self._plans = {}

    def _save(self) -> None:
        atomic_write_text(self._path, json.dumps(
            {"plans": {s: [m.as_dict() for m in ms] for s, ms in self._plans.items()}, "sent": self._sent}, indent=1))

    def get(self, serial: str) -> list[Meal] | None:
        """The stored plan, or None if none was ever stored (an empty plan is a plan: it says no meals)."""
        return self._plans.get(serial)

    def set(self, serial: str, meals: list[Meal]) -> None:
        """Store a plan; if it cannot be written, the previous plan is kept and the error raised."""
        previous = self._plans.get(serial)
        self._plans[serial] = list(meals)
        try:
            self._save()
        except OSError:
            if previous is None:
                self._plans.pop(serial, None)
            else:
                self._plans[serial] = previous
            raise

    def forget(self, serial: str) -> None:
        self._sent.pop(serial, None)
        if self._plans.pop(serial, None) is not None:
            self._save()

    @staticmethod
    def _digest(meals: list[Meal]) -> str:
        return json.dumps([m.as_dict() for m in meals], sort_keys=True)

    def mark_sent(self, serial: str) -> None:
        """The feeder acknowledged the stored plan: from now on it is what the feeder holds."""
        meals = self._plans.get(serial)
        if meals is None:
            return
        self._sent[serial] = self._digest(meals)
        try:
            self._save()
        except OSError as exc:
            log.warning("Petlibro plan acknowledgement for %s could not be saved: %s", serial, exc)

    def is_sent(self, serial: str) -> bool:
        """True only if the plan now stored is exactly the one the feeder last acknowledged."""
        meals = self._plans.get(serial)
        return meals is not None and self._sent.get(serial) == self._digest(meals)
