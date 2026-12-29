"""What the owner says about each Petlibro device: its name, room, colour and how many grams a portion is (LPW-114).

Display only (ADR-0017): nothing here is ever sent to a device, and no entity key or unique id changes. The fields follow
Petlibro Local's per-device settings (MIT, credited in THIRD_PARTY.md): `name`, `room`, `variant` (a product image), and
`calibrated_grams_per_portion`, always stored in grams. Unlike it, there is **no built-in grams per portion**: a feeder's
amount is portions until the owner has measured it (ADR-0017, section 5), and a gram figure says it is calibrated by them.
One JSON file written atomically; a damaged one starts empty and says so.
"""
from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

from localpaw.manufacturers.petlibro import clock, polar, protocol
from localpaw.utils.coerce import to_float
from localpaw.utils.jsonio import atomic_write_text

log = logging.getLogger(__name__)

MAX_NAME = 60
MIN_GRAMS, MAX_GRAMS = 0.5, 250.0
_VARIANT = re.compile(r"^[a-z0-9][a-z0-9-]{0,23}$")
#: A fountain's owner figures (LPW-228), the same three Petlibro Local keeps per device. Grams; 0 or empty clears one and
#: the default applies again. The empty container is capped at what the scale could carry, the low-water level is grams
#: of water alone (the container's weight is taken off first) and the smallest drink is below any real sip.
FOUNTAIN_LIMITS = {"empty_weight_grams": (1, 1500), "low_water_grams": (1, 5000), "min_drink_grams": (1, 100)}
_FIELDS = ("name", "room", "variant", "grams_per_portion", *FOUNTAIN_LIMITS, "clock_threshold_secs", *polar.SETTINGS)


class SettingsError(ValueError):
    """A value the owner sent is not acceptable; the message says which and why."""


def _text(value: Any, label: str) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise SettingsError(f"{label} is text")
    cleaned = " ".join(value.split())
    if len(cleaned) > MAX_NAME:
        raise SettingsError(f"{label} is at most {MAX_NAME} characters")
    return cleaned or None


class DeviceSettings:
    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self._path = os.fspath(path) if path else None
        self._data: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        if not self._path or not os.path.exists(self._path):
            return
        try:
            with open(self._path, encoding="utf-8") as f:
                raw = json.load(f)
            for serial, item in raw.items():
                self._data[str(serial)] = {k: item[k] for k in _FIELDS if k in item and item[k] is not None}
        except (OSError, ValueError, AttributeError, TypeError) as exc:
            log.warning("Petlibro device settings at %s could not be read (%s); starting with none", self._path, exc)
            self._data = {}

    def _save(self) -> None:
        if self._path:
            atomic_write_text(self._path, json.dumps(self._data, indent=1))

    def get(self, serial: str) -> dict[str, Any]:
        """The stored settings, only the fields that are set."""
        return dict(self._data.get(serial, {}))

    def update(self, serial: str, changes: dict[str, Any]) -> dict[str, Any]:
        """Change some fields; a field sent as null or empty is cleared. Raises `SettingsError`, writing nothing, for
        any field that is not acceptable or not one of ours. Returns what is stored."""
        unknown = set(changes) - set(_FIELDS)
        if unknown:
            raise SettingsError(f"unknown setting: {sorted(unknown)[0]}")
        clean: dict[str, Any] = {}
        for key in ("name", "room"):
            if key in changes:
                clean[key] = _text(changes[key], key)
        if "variant" in changes:
            value = changes["variant"]
            if value in (None, ""):
                clean["variant"] = None
            elif isinstance(value, str) and _VARIANT.match(value):
                clean["variant"] = value
            else:
                raise SettingsError("a colour is a short lower-case word")
        if "grams_per_portion" in changes:
            value = changes["grams_per_portion"]
            if value in (None, ""):
                clean["grams_per_portion"] = None
            else:
                grams = to_float(value, None) if not isinstance(value, bool) else None
                if grams is None or not MIN_GRAMS <= grams <= MAX_GRAMS:
                    raise SettingsError(f"grams per portion is a number from {MIN_GRAMS} to {MAX_GRAMS:g}")
                clean["grams_per_portion"] = round(grams, 2)
        for key, (low, high) in FOUNTAIN_LIMITS.items():
            if key in changes:
                value = changes[key]
                if value in (None, "", 0):
                    clean[key] = None
                else:
                    grams = to_float(value, None) if not isinstance(value, bool) else None
                    if grams is None or not low <= grams <= high:
                        raise SettingsError(f"{key.replace('_', ' ')} is a number from {low} to {high}, or 0 for the default")
                    clean[key] = round(grams, 1)
        if "clock_threshold_secs" in changes:  # a feeder's clock is left alone under this many seconds off (LPW-224)
            value = changes["clock_threshold_secs"]
            if value in (None, "", 0):
                clean["clock_threshold_secs"] = None
            else:
                secs = to_float(value, None) if not isinstance(value, bool) else None
                if secs is None or not clock.MIN_THRESHOLD <= secs <= clock.MAX_THRESHOLD or secs != int(secs):
                    raise SettingsError(f"the clock threshold is a whole number of seconds from {clock.MIN_THRESHOLD} to "
                                        f"{clock.MAX_THRESHOLD}, or 0 for the default")
                clean["clock_threshold_secs"] = int(secs)
        if polar.SETTINGS[0] in changes or polar.SETTINGS[1] in changes:
            try:  # a Polar's serve duration is checked against the unit it will be read in
                clean.update(polar.check_settings({**changes, "_unit": self._data.get(serial, {}).get("polar_duration_unit")}))
            except protocol.Refused as exc:
                raise SettingsError(str(exc)) from exc
        mine = self._data.setdefault(serial, {})
        for key, value in clean.items():
            if value is None:
                mine.pop(key, None)
            else:
                mine[key] = value
        if not mine:
            self._data.pop(serial, None)
        self._save()
        return self.get(serial)

    def forget(self, serial: str) -> None:
        if self._data.pop(serial, None) is not None:
            self._save()
