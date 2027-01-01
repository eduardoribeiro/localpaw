"""An opt-in ESTIMATE of what a D4's cat ate and what is left in the bowl (LPW-250).

A D4 has no scale and sends no eating event (codes 5 and 6 are the D4S's), and it is not in PetKit's
app, so there is nothing to check a figure against. This module therefore MEASURES NOTHING. It is the
owner's assumption turned into a number: food a feed dispensed is assumed eaten `eatDelayMinutes`
after the feed, and until then it is assumed to still be in the bowl. The owner switches it on,
sets the delay, and presses Bowl Cleaned when they empty and wash the bowl.

Off by default: with `local.eatEstimate` unset or 0 neither figure is published.
"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from localpaw.devices.dispensed import DISPENSED_UNIT_MODELS, grams_per_portion
from localpaw.devices.payloads import d4_signup_settings
from localpaw.utils.coerce import to_float
from localpaw.utils.timeutil import local_day_bounds

if TYPE_CHECKING:
    from localpaw.devices.base import Device

#: Where the feeds this estimate works from are kept, inside `Device.config` so they survive a restart.
FEED_LOG_KEY = "feed_log"
#: Enough for a week of feeds at a dozen a day; older ones cannot matter to "today" or "in the bowl".
FEED_LOG_MAX = 90
DEFAULT_EAT_DELAY_MINUTES = 60
EAT_DELAY_BOUNDS = (5, 480)


def record_feed(device: Device, event_id: str | None, ts: float, amount: float) -> None:
    """Remember one completed feed: when, and how many portions. A retried report is kept once."""
    if (device.device_type or "").lower() not in DISPENSED_UNIT_MODELS or amount <= 0:
        return
    factor = to_float(d4_signup_settings(device).get("factor"), None) or 10.0
    log = device.config.setdefault(FEED_LOG_KEY, [])
    if event_id and any(e.get("id") == event_id for e in log):
        return
    log.append({"id": event_id or "", "ts": float(ts), "p": round(amount / factor, 2)})
    del log[:-FEED_LOG_MAX]


def clean_bowl(device: Device, now: float | None = None) -> float:
    """The owner emptied and washed the bowl: whatever was assumed still in it is gone, not eaten."""
    stamp = time.time() if now is None else now
    device.config.setdefault("local", {})["bowlCleanedAt"] = stamp
    apply_bowl_estimate(device, stamp)
    return stamp


def delay_minutes(device: Device) -> float:
    value = to_float((device.config.get("local") or {}).get("eatDelayMinutes"), None)
    low, high = EAT_DELAY_BOUNDS
    return min(max(value, low), high) if value is not None else float(DEFAULT_EAT_DELAY_MINUTES)


def estimate(feeds: list[dict[str, Any]], *, now: float, day_start: float, delay_seconds: float,
             grams_per_portion: float, cleaned_at: float | None) -> tuple[float, float]:
    """`(eaten today, still in the bowl)` in grams, from the feeds alone.

    A feed counts as eaten once `delay_seconds` have passed, and until then as in the bowl. A feed
    still in the bowl when the bowl was cleaned is discarded: it was thrown away, not eaten.
    """
    eaten = bowl = 0.0
    for feed in feeds:
        ts, portions = to_float(feed.get("ts"), None), to_float(feed.get("p"), None)
        if ts is None or portions is None or portions <= 0 or ts > now:
            continue  # unreadable, or stamped in the future (a clock that is ahead): not food in the bowl
        grams = portions * grams_per_portion
        done_at = ts + delay_seconds
        if cleaned_at is not None and ts <= cleaned_at < done_at:
            continue
        if done_at <= now:
            if ts >= day_start:
                eaten += grams
        elif cleaned_at is None or ts > cleaned_at:
            bowl += grams
    return round(eaten, 1), round(bowl, 1)


def apply_bowl_estimate(device: Device, now: float | None = None) -> None:
    """Fill or clear `estimatedEatenGrams` and `estimatedBowlGrams`. Cleared whenever the switch is off."""
    if (device.device_type or "").lower() not in DISPENSED_UNIT_MODELS:
        return
    local = device.config.get("local") or {}
    if not to_float(local.get("eatEstimate"), 0):
        device.state.pop("estimatedEatenGrams", None)
        device.state.pop("estimatedBowlGrams", None)
        return
    stamp = time.time() if now is None else now
    day_start, _end, _label = local_day_bounds(now=stamp)
    eaten, bowl = estimate(
        device.config.get(FEED_LOG_KEY) or [], now=stamp, day_start=day_start,
        delay_seconds=delay_minutes(device) * 60, grams_per_portion=grams_per_portion(device),
        cleaned_at=to_float(local.get("bowlCleanedAt"), None))
    device.state["estimatedEatenGrams"] = eaten
    device.state["estimatedBowlGrams"] = bowl
