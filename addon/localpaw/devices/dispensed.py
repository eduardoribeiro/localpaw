"""What a D4 has dispensed today, in portions and in grams (LPW-250).

A D4 reports `real_amount` in the same scale as the `a` it was asked for: a one-portion meal is
sent as `a = 10` and comes back `real_amount: 10` (70 scheduled feeds on one D4, all 10), and the
signup's `factor: 10` is what the firmware divides that by. So the running total the events build
(`feedState.realAmountTotal`) is in TENTHS of a portion, not grams, and reading it as grams is right
only for a feed that happens to weigh 10 g a portion.

Grams come from a setting the owner makes: `local.gramsPerPortion`, default `DEFAULT_GRAMS_PER_PORTION`
(the figure PetKit's app assumes; it varies with the kibble). Nothing here measures food.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from localpaw.devices.payloads import d4_signup_settings
from localpaw.utils.coerce import to_float

if TYPE_CHECKING:
    from localpaw.devices.base import Device

#: The PetKit app's own assumption for one portion. An assumption, not a measurement.
DEFAULT_GRAMS_PER_PORTION = 10

#: Models whose `real_amount` is in tenths of a portion. Every other feeder keeps its total as it is.
DISPENSED_UNIT_MODELS = frozenset({"d4"})


def grams_per_portion(device: Device) -> float:
    """The owner's grams per portion, or the default when unset or not a sensible number."""
    value = to_float((device.config.get("local") or {}).get("gramsPerPortion"), None)
    return value if value is not None and value > 0 else float(DEFAULT_GRAMS_PER_PORTION)


def apply_dispensed(device: Device) -> None:
    """Fill `dispensedPortions` and `dispensedGrams` from today's running total.

    Called wherever the total or the setting changes. A device with no total yet gets nothing,
    so its sensors read unknown rather than a zero nobody measured.
    """
    if (device.device_type or "").lower() not in DISPENSED_UNIT_MODELS:
        return
    totals = device.state.get("feedState")
    total = to_float(totals.get("realAmountTotal"), None) if isinstance(totals, dict) else None
    if total is None:
        return
    factor = to_float(d4_signup_settings(device).get("factor"), None) or 10.0
    portions = total / factor
    device.state["dispensedPortions"] = round(portions, 1)
    device.state["dispensedGrams"] = round(portions * grams_per_portion(device), 1)
