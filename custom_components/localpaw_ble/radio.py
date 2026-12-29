"""The radio: Home Assistant's own Bluetooth stack (adapters and ESPHome proxies), so HA stays the subscriber."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from bleak_retry_connector import BleakClientWithServiceCache, establish_connection
from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant


class HomeAssistantRadio:
    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass

    def device(self, address: str) -> Any | None:
        return bluetooth.async_ble_device_from_address(self._hass, address.upper(), connectable=True)

    def describe(self, device: Any) -> dict[str, Any]:
        info = bluetooth.async_last_service_info(self._hass, device.address, connectable=True)
        return {"source": getattr(info, "source", ""), "rssi": getattr(info, "rssi", None)}

    async def connect(self, device: Any, name: str, on_disconnect: Callable[[], None]) -> Any:
        return await establish_connection(
            BleakClientWithServiceCache, device, name, lambda _client: on_disconnect(),
            max_attempts=3, use_services_cache=True,
            ble_device_callback=lambda: self.device(device.address) or device)

    def scan(self) -> list[dict[str, Any]]:
        """Everything Home Assistant has heard, connectable ones, strongest first."""
        seen = [{"address": i.address, "name": i.name or "", "rssi": i.rssi, "source": i.source}
                for i in bluetooth.async_discovered_service_info(self._hass, connectable=True)]
        return sorted(seen, key=lambda d: d["rssi"] if d["rssi"] is not None else -999, reverse=True)

    def scanners(self) -> list[dict[str, Any]]:
        return [{"source": s.source, "name": s.name, "connectable": s.connectable}
                for s in bluetooth.async_current_scanners(self._hass)]
