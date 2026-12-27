"""Who may connect to the Petlibro broker, and what they may say (ADR-0013).

A Petlibro device logs in with a username and password that are weak and shared between units of a model,
and its client id is its serial number. None of that proves anything by itself, so this broker accepts only a
serial that was **enrolled**: explicitly, for a short window, for one expected serial. At the first connection
inside that window the device's own username and password are learned and stored; from then on they must
match. They are never logged, never returned and never overwritten by a later connection: forgetting a
device is a separate, deliberate act.

A device may publish only to its own `post` topics and receive only its own `sub` topics, so one device
cannot read or impersonate another. The service LocalPaw runs inside (`service.py`) connects with a random
per-start credential and is the only client allowed to publish `sub` topics.
"""
from __future__ import annotations

import hmac
import logging
import os
import secrets
import time
from collections.abc import Callable
from typing import Any

from localpaw.manufacturers.petlibro import protocol
from localpaw.utils.jsonio import atomic_write_json, read_json

log = logging.getLogger(__name__)

INTERNAL_CLIENT_ID = "localpaw-petlibro-service"
INTERNAL_USER = "localpaw"
DEFAULT_ENROL_SECONDS = 60.0
MAX_ENROL_SECONDS = 600.0


class Policy:
    """Enrolled devices, the enrolment window and the topic rules. Pure logic: no broker needed to test it."""

    def __init__(self, path: str | os.PathLike[str] | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._path = str(path) if path else None
        self._clock = clock
        self._devices: dict[str, dict[str, str]] = {}
        self._window: tuple[str, float] | None = None  # (serial, deadline)
        #: Fresh at every start: the internal service reads it from here, never from disk.
        self.internal_password = secrets.token_urlsafe(24)
        self._load()

    # ---- persistence ---------------------------------------------------------------------------------
    def _load(self) -> None:
        if not self._path:
            return
        raw = read_json(self._path, {})
        devices = raw.get("devices") if isinstance(raw, dict) else None
        if isinstance(devices, dict):
            for serial, cred in devices.items():
                if isinstance(cred, dict) and isinstance(cred.get("username"), str) \
                        and isinstance(cred.get("password"), str):
                    self._devices[str(serial)] = {"username": cred["username"], "password": cred["password"]}

    def _save(self) -> None:
        if self._path:
            os.makedirs(os.path.dirname(self._path) or ".", exist_ok=True)
            atomic_write_json(self._path, {"devices": self._devices})

    # ---- who is enrolled -------------------------------------------------------------------------------
    def enrolled(self) -> list[str]:
        return sorted(self._devices)

    def is_enrolled(self, serial: str) -> bool:
        return serial in self._devices

    def credentials(self, serial: str) -> tuple[str, str] | None:
        """The device's own learned username and password, for proxy mode's upstream login. Never log or return it."""
        cred = self._devices.get(serial)
        # A device enrolled through an existing broker (`enrol_seen`) has none: that broker authenticated it, not us.
        return (cred["username"], cred["password"]) if cred and cred["username"] else None

    def forget(self, serial: str) -> bool:
        """Remove a device and its learned credentials. The only way a credential ever changes."""
        if self._devices.pop(serial, None) is None:
            return False
        self._save()
        return True

    # ---- the enrolment window ----------------------------------------------------------------------------
    def open_enrolment(self, serial: str, seconds: float = DEFAULT_ENROL_SECONDS) -> float:
        """Allow `serial`, and only it, to enrol for `seconds` (capped). Returns the seconds granted.

        Refused for an unknown model or a serial that is already enrolled (forget it first), so a window
        can never be used to replace a working device's credentials.
        """
        serial = (serial or "").strip()
        if protocol.model_for_serial(serial) is None:
            raise ValueError("that serial number does not belong to a known Petlibro model")
        if serial in self._devices:
            raise ValueError("that device is already enrolled; forget it first to enrol it again")
        granted = min(max(float(seconds), 1.0), MAX_ENROL_SECONDS)
        self._window = (serial, self._clock() + granted)
        log.info("Petlibro enrolment open for %s for %.0f s", serial, granted)
        return granted

    def enrol_seen(self, serial: str) -> bool:
        """Existing-broker mode: the owner's broker already authenticated the device, so there is no credential to learn
        and the only gate is the enrolment window. True when `serial` is enrolled (already, or by this message, which
        needs the window to be open for exactly this serial); False for anyone else, whose message is then ignored."""
        if serial in self._devices:
            return True
        window = self.enrolment()
        if protocol.model_for_serial(serial) is None or not (window["open"] and window["serial"] == serial):
            return False
        self._devices[serial] = {"username": "", "password": ""}
        self._save()
        self.close_enrolment()
        log.info("Enrolled Petlibro device %s (existing broker)", serial)
        return True

    def close_enrolment(self) -> None:
        self._window = None

    def enrolment(self) -> dict[str, Any]:
        """`{open, serial, seconds_left}`: what the panel shows. Never contains a credential."""
        if self._window and self._clock() < self._window[1]:
            return {"open": True, "serial": self._window[0],
                    "seconds_left": round(self._window[1] - self._clock(), 1)}
        self._window = None
        return {"open": False, "serial": "", "seconds_left": 0.0}

    # ---- authentication -----------------------------------------------------------------------------------
    def is_internal(self, client_id: str) -> bool:
        return client_id == INTERNAL_CLIENT_ID

    def authenticate(self, client_id: str, username: str | None, password: str | None) -> tuple[bool, str]:
        """Decide one CONNECT. Returns `(accepted, reason)`; the reason never contains a credential."""
        username, password = username or "", password or ""
        if self.is_internal(client_id):
            ok = (hmac.compare_digest(username.encode(), INTERNAL_USER.encode())
                  and hmac.compare_digest(password.encode(), self.internal_password.encode()))
            return ok, "" if ok else "bad service credential"
        if protocol.model_for_serial(client_id) is None:
            return False, "not a Petlibro serial number"
        known = self._devices.get(client_id)
        if known is not None:
            ok = (hmac.compare_digest(username.encode(), known["username"].encode())
                  and hmac.compare_digest(password.encode(), known["password"].encode()))
            return ok, "" if ok else "credentials do not match the enrolled device"
        window = self.enrolment()
        if window["open"] and window["serial"] == client_id:
            self._devices[client_id] = {"username": username, "password": password}
            self._save()
            self.close_enrolment()
            log.info("Enrolled Petlibro device %s", client_id)
            return True, ""
        return False, "not enrolled"

    # ---- topics -----------------------------------------------------------------------------------------------
    def topic_allowed(self, client_id: str, topic: str, action: str) -> bool:
        """May `client_id` `subscribe`, `publish` or `receive` on `topic` (a filter, for subscribe)?"""
        if self.is_internal(client_id):
            return True
        parts = (topic or "").split("/")
        if action == "subscribe" and len(parts) == 5 and parts[4] == "#":
            # `dl/<model>/<serial>/device/#`: everything of its own. Delivery is still limited to `sub`.
            return (parts[0] == "dl" and parts[2] == client_id and parts[3] == "device"
                    and parts[1] in protocol.models_for_serial(client_id))
        if len(parts) != 6 or "#" in parts:
            return False
        if parts[0] != "dl" or parts[2] != client_id or parts[3] != "device":
            return False
        if parts[1] not in protocol.models_for_serial(client_id):
            return False
        channel, direction = parts[4], parts[5]
        if "+" in parts[:4] or "+" in (direction,):
            return False
        if channel != "+" and channel not in protocol.CHANNELS:
            return False
        if action == "publish":
            return direction == protocol.POST and channel != "+"
        return direction == protocol.SUB  # subscribe and receive
