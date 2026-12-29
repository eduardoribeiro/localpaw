"""A device's clock against ours, and whether it is safe to set it right (`inferred`, LPW-110).

A feeder keeps its schedule but loses its clock on a reboot, and can come back minutes behind, or behind a meal
it already fed. Setting the clock then can skip a scheduled feed (the clock jumps over it) or repeat one (it jumps
back across a meal already fed), so a correction is held whenever a feed falls in the stretch the jump would
cross. Pure functions: nothing here sends anything.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Literal

#: An offset under this is network and rounding, not a drifted clock. The owner may set it per feeder, from `MIN_THRESHOLD`
#: to `MAX_THRESHOLD` (LPW-224): a feeder 28 s slow after a power cut stayed 28 s late at every meal while this was fixed.
THRESHOLD_SECONDS = 30.0
MIN_THRESHOLD, MAX_THRESHOLD = 5, 300
#: A meal this close to the stretch a jump crosses counts as inside it.
MARGIN_SECONDS = 60.0
#: A device is not corrected twice within this, whatever its next report says.
MIN_BETWEEN_CORRECTIONS = 600.0
#: A `ts` below this is not milliseconds since the epoch (a test or a device that has not set its clock).
_MIN_EPOCH_MS = 1_000_000_000_000


def offset_seconds(device_ts_ms: Any, now_s: float) -> float | None:
    """The device's clock minus ours, in seconds (positive: the device is ahead); None if its `ts` is not a time.

    JSON from a device may carry `NaN` or `Infinity` (Python's parser accepts both), so a non-finite value is not a
    time. A device that has lost its clock and reports a small `ts` (zero, or uptime) is not measured either: this
    watches drift after a boot, and says nothing about a device that never set its clock."""
    if isinstance(device_ts_ms, bool) or not isinstance(device_ts_ms, (int, float)) \
            or not math.isfinite(device_ts_ms) or device_ts_ms < _MIN_EPOCH_MS:
        return None
    return device_ts_ms / 1000.0 - now_s


@dataclass(frozen=True)
class Decision:
    action: Literal["ok", "correct", "hold"]
    reason: str
    #: Why, without the numbers, so a log line can be written when this changes and not when the seconds do.
    code: str = ""


def decide(offset: float, feeds_crossed: bool | None, *, correctable: bool = True,
           threshold: float = THRESHOLD_SECONDS) -> Decision:
    """What to do about `offset`. `feeds_crossed` is whether a scheduled feed lies between the device's clock and
    the true time (margin included): True holds, None (no schedule known) holds too, because a jump that cannot
    be shown safe is not made. `correctable` is False for a device LocalPaw only observes. `threshold` is the offset below
    which nothing is done (the owner's figure, else `THRESHOLD_SECONDS`)."""
    if abs(offset) < threshold:
        return Decision("ok", "")
    how = f"{abs(offset):.0f} s {'ahead' if offset > 0 else 'behind'}"
    if not correctable:
        return Decision("hold", f"clock {how}; this model is only observed, never set", "observed")
    if feeds_crossed is None:
        return Decision("hold", f"clock {how}; not set because the feeding schedule is not known here", "no-schedule")
    if feeds_crossed:
        return Decision("hold", f"clock {how}; not set because a scheduled feed lies in between", "feed-between")
    return Decision("correct", f"clock {how}", "correct")


def crossed_window(offset: float, now_s: float) -> tuple[float, float]:
    """The stretch of true time a jump crosses, margin included: between our now and the device's now, in epoch
    seconds. A caller comparing it with a feeding plan must expand the plan in the device's local time zone over
    every day the stretch touches (it can span midnight or a daylight-saving change), not compare a time of day."""
    a, b = sorted((now_s, now_s + offset))
    return a - MARGIN_SECONDS, b + MARGIN_SECONDS
