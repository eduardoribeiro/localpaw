"""Display units (ADR-0017): every conversion factor, written once.

A preference changes how LocalPaw SHOWS a value and is never sent to a device, so this module only ever
turns a native value into one for display. Entities keep their native unit; nothing here touches them.
The panel carries a copy of these factors in `static/js/prefs.js`; `tests/test_preferences.py` fails if the
two disagree.
"""
from __future__ import annotations

SYSTEMS = ("metric", "imperial")

# Exact definitions. A US fluid ounce, because the references this mirrors (Petlibro) use it.
G_PER_OZ = 28.349523125
G_PER_LB = 453.59237
ML_PER_FLOZ = 29.5735295625


def convert(value: float, unit: str, system: str) -> tuple[float, str]:
    """`value` in `unit` as it should be shown in `system`.

    Metric leaves everything alone. Imperial turns g into oz, kg into lb, ml into fl oz, L into fl oz and
    degrees Celsius into Fahrenheit; a unit it does not know comes back unchanged.
    """
    if system != "imperial":
        return value, unit
    if unit == "g":
        return value / G_PER_OZ, "oz"
    if unit == "kg":
        return value * 1000 / G_PER_LB, "lb"
    if unit == "ml":
        return value / ML_PER_FLOZ, "fl oz"
    if unit == "L":
        return value * 1000 / ML_PER_FLOZ, "fl oz"
    if unit in ("°C", "C"):
        return value * 9 / 5 + 32, "°F"
    return value, unit
