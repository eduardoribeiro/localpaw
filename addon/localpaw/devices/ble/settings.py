"""How LocalPaw reaches Bluetooth, as an owner sets it in the panel (Setup > Connection > Bluetooth).

The add-on options (`ble_proxy_*`, `ble_homeassistant`, `ble_ha_*`) stay the starting values. Whatever the panel
saves is kept in `{data_dir}/ble_settings.json` and wins from then on, so the same settings can be made in either
place and a change applies at once, with no restart. A secret (the proxy's key and password, Home Assistant's
access token) is stored but never returned: the panel is told only whether one is set.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

from localpaw.devices.ble.esphome import ESPHomeBackend
from localpaw.devices.ble.homeassistant import HomeAssistantBackend
from localpaw.utils.coerce import to_int
from localpaw.utils.jsonio import atomic_write_json, read_json

log = logging.getLogger(__name__)

FILENAME = "ble_settings.json"
SECRETS = ("ble_proxy_key", "ble_proxy_password", "ble_ha_token")
#: The keys the panel may save, and how each is read from a request.
KEYS = ("ble_homeassistant", "ble_ha_url", "ble_ha_token", "ble_proxy_host", "ble_proxy_port", "ble_proxy_key",
        "ble_proxy_password", "ble_proxy_listen")


class BleSettings:
    """The effective Bluetooth settings: the add-on's options, with the panel's saved values on top."""

    def __init__(self, config: Any, data_dir: str | os.PathLike[str] | None = None) -> None:
        self._base = {k: getattr(config, k) for k in KEYS}
        self._extra = list(getattr(config, "ble_extra_proxies", []) or [])
        self._path = Path(data_dir or getattr(config, "data_dir", "/data")) / FILENAME
        saved = read_json(self._path, {})
        self._saved: dict[str, Any] = {k: v for k, v in saved.items() if k in KEYS} if isinstance(saved, dict) else {}

    def get(self, key: str) -> Any:
        return self._saved[key] if key in self._saved else self._base[key]

    def backends(self) -> list[Any]:
        """The ways to reach Bluetooth, in the order they are tried: Home Assistant first, then the proxies."""
        out: list[Any] = []
        if self.get("ble_homeassistant"):
            out.append(HomeAssistantBackend(str(self.get("ble_ha_url") or ""), str(self.get("ble_ha_token") or "")))
        listen = bool(self.get("ble_proxy_listen"))
        host = str(self.get("ble_proxy_host") or "").strip()
        if host:
            out.append(ESPHomeBackend(host, int(self.get("ble_proxy_port") or 6053), str(self.get("ble_proxy_key") or ""),
                                      str(self.get("ble_proxy_password") or ""), listen=listen))
        out += [ESPHomeBackend(p["host"], p["port"], p["key"], p["password"], listen=listen) for p in self._extra]
        return out

    def view(self) -> dict[str, Any]:
        """What the panel is shown. Secrets are reported as set or not, never returned."""
        out: dict[str, Any] = {k: self.get(k) for k in KEYS if k not in SECRETS}
        for k in SECRETS:
            out[k + "_set"] = bool(self.get(k))
        out["extra_proxies"] = [{"host": p["host"], "port": p["port"]} for p in self._extra]
        out["saved"] = sorted(self._saved)
        out["running_as_addon"] = bool(os.environ.get("SUPERVISOR_TOKEN"))
        return out

    def update(self, body: dict[str, Any]) -> None:
        """Validate and save. An empty secret leaves the stored one alone; `clear_<secret>: true` removes it.

        Raises ValueError with a sentence for the owner when a value is not usable; nothing is saved then.
        """
        new = dict(self._saved)
        for key in KEYS:
            if key not in body:
                continue
            value = body[key]
            if key in ("ble_homeassistant", "ble_proxy_listen"):
                new[key] = value is True
            elif key == "ble_proxy_port":
                port = to_int(value, None)
                if port is None or not 1 <= port <= 65535:
                    raise ValueError("the proxy port must be a number from 1 to 65535")
                new[key] = port
            elif key in SECRETS:
                if str(value or "").strip():
                    new[key] = str(value).strip()
            else:
                new[key] = str(value or "").strip()
        for key in SECRETS:
            if body.get("clear_" + key) is True:
                new[key] = ""
        url = str(new.get("ble_ha_url", self._base["ble_ha_url"]) or "")
        if url and not url.lower().startswith(("http://", "https://", "ws://", "wss://")):
            raise ValueError("the Home Assistant URL must start with http:// or https://")
        atomic_write_json(self._path, new)
        try:
            os.chmod(self._path, 0o600)  # holds secrets
        except OSError:
            log.debug("Could not restrict %s", self._path)
        self._saved = new
