"""Where LocalPaw publishes to Home Assistant, as the owner sets it in the panel (Settings > Connection; LPW-232).

The add-on's options (`ha_mqtt_host`, `ha_mqtt_port`, `ha_mqtt_user`, `ha_mqtt_pass`) stay the starting values.
What the panel saves is kept in `{data_dir}/ha_mqtt_settings.json` and wins from then on; Reset goes back to the
options. A change reconnects the publisher at once, with no restart. The password is stored but never returned:
the panel is told only whether one is set. It lives here, not in the panel's shared settings dict, because that
dict is the one the device-facing handlers read and they must never see the broker password.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from localpaw.utils.coerce import to_int
from localpaw.utils.jsonio import atomic_write_json, read_json

log = logging.getLogger(__name__)

FILENAME = "ha_mqtt_settings.json"
KEYS = ("ha_mqtt_host", "ha_mqtt_port", "ha_mqtt_user", "ha_mqtt_pass")


def problem(key: str, value: Any) -> str | None:
    """Why `value` is not usable for `key`, or None. A sentence for the owner."""
    if key == "ha_mqtt_host":
        text = str(value or "")
        if not text.strip() or text != text.strip():
            return "the broker address is empty or has spaces around it"
        if "://" in text or "/" in text or " " in text:
            return "give the broker's host name or IP address only, without http:// or a path"
    elif key == "ha_mqtt_port":
        port = to_int(value, None)
        if port is None or not 1 <= port <= 65535:
            return "the port must be a number from 1 to 65535"
    return None


def load(data_dir: str | Path) -> dict[str, Any]:
    """What the panel saved, keeping only values that are still usable (a hand-edited file cannot break start-up)."""
    raw = read_json(Path(data_dir) / FILENAME, {})
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    for key in KEYS:
        if key not in raw:
            continue
        value = raw[key]
        if key == "ha_mqtt_port":
            value = to_int(value, None)
        elif key in ("ha_mqtt_user", "ha_mqtt_pass"):
            value = str(value or "")
        if problem(key, value):
            log.warning("Ignoring the saved %s: %s", key, problem(key, value))
            continue
        out[key] = value
    return out


class HaMqttSettings:
    """The panel's view of the Home Assistant broker settings, and what applies a change."""

    def __init__(self, options: dict[str, Any], data_dir: str | Path, publisher: Any) -> None:
        #: What the add-on's options said, for Reset. The password is kept here and nowhere the panel can read it.
        self._options = {k: options.get(k, "") for k in KEYS}
        self._path = Path(data_dir) / FILENAME
        self._publisher = publisher
        self._saved = load(data_dir)

    def _get(self, key: str) -> Any:
        return self._saved[key] if key in self._saved else self._options[key]

    def view(self) -> dict[str, Any]:
        """What the panel is shown. The password is reported as set or not, never returned."""
        pub = self._publisher
        return {
            "host": self._get("ha_mqtt_host"), "port": self._get("ha_mqtt_port"), "user": self._get("ha_mqtt_user"),
            "password_set": bool(self._get("ha_mqtt_pass")),
            "option": {"host": self._options["ha_mqtt_host"], "port": self._options["ha_mqtt_port"],
                       "user": self._options["ha_mqtt_user"], "password_set": bool(self._options["ha_mqtt_pass"])},
            "saved": sorted(self._saved),
            "connected": bool(pub and pub.connected),
            "available": pub is not None,
        }

    def _apply(self) -> None:
        if self._publisher is not None:
            self._publisher.reconfigure(str(self._get("ha_mqtt_host")), int(self._get("ha_mqtt_port") or 1883),
                                        str(self._get("ha_mqtt_user")), str(self._get("ha_mqtt_pass")))

    def update(self, body: dict[str, Any]) -> None:
        """Validate, save and apply. An empty password leaves the stored one alone; `clear_password: true` removes it.

        Raises ValueError with a sentence for the owner when a value is not usable; nothing is saved then.
        """
        new = dict(self._saved)
        for body_key, key in (("host", "ha_mqtt_host"), ("port", "ha_mqtt_port"), ("user", "ha_mqtt_user")):
            if body_key not in body:
                continue
            value = body[body_key]
            if key == "ha_mqtt_port":
                value = to_int(value, None)
            elif key == "ha_mqtt_host":
                value = str(value or "").strip()
            else:
                value = str(value or "").strip()
            why = problem(key, value)
            if why:
                raise ValueError(why)
            new[key] = value
        if body.get("clear_password") is True:
            new["ha_mqtt_pass"] = ""
        elif str(body.get("password") or ""):
            new["ha_mqtt_pass"] = str(body["password"])
        self._saved = new
        atomic_write_json(self._path, new)
        self._apply()

    def reset(self) -> None:
        """Forget what the panel saved and go back to the add-on's options."""
        self._saved = {}
        try:
            self._path.unlink()
        except FileNotFoundError:
            pass
        self._apply()
