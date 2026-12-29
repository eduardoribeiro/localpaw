"""LocalPaw Bluetooth: Home Assistant's Bluetooth as a plain GATT pipe for the LocalPaw add-on (ADR-0015, route B).

LocalPaw is a client of Home Assistant's WebSocket API and these admin-only commands carry its Bluetooth bytes:

* `localpaw_ble/info`   -> version, the scanners HA has, how many links are open
* `localpaw_ble/scan`   -> every connectable device HA has heard, strongest first
* `localpaw_ble/open`   -> a SUBSCRIPTION: connects, then streams `connected`, `notify` and `closed` events;
                           cancelling it, or the WebSocket closing, hangs up (a crashed LocalPaw frees the slot)
* `localpaw_ble/write`  -> write bytes to the link a subscription opened

Nothing here knows a PetKit frame, a secret or a handshake.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback

from .pipe import Link, PipeError, open_link
from .radio import HomeAssistantRadio

DOMAIN = "localpaw_ble"
_LOGGER = logging.getLogger(__name__)
VERSION = "0.1.0"
MAX_LINKS = 4  # a proxy has few slots; LocalPaw uses one at a time


def _links(hass: HomeAssistant) -> dict[tuple[int, int], Link]:
    return hass.data[DOMAIN]["links"]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if DOMAIN not in hass.data:
        hass.data[DOMAIN] = {"links": {}}
        websocket_api.async_register_command(hass, ws_info)
        websocket_api.async_register_command(hass, ws_scan)
        websocket_api.async_register_command(hass, ws_open)
        websocket_api.async_register_command(hass, ws_write)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    for link in list(_links(hass).values()):
        await link.close()
    _links(hass).clear()
    return True


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "localpaw_ble/info"})
@callback
def ws_info(hass, connection, msg):
    radio = HomeAssistantRadio(hass)
    connection.send_result(msg["id"], {"version": VERSION, "scanners": radio.scanners(),
                                       "links": len(_links(hass))})


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "localpaw_ble/scan"})
@callback
def ws_scan(hass, connection, msg):
    connection.send_result(msg["id"], {"devices": HomeAssistantRadio(hass).scan()})


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "localpaw_ble/open",
    vol.Required("address"): str,
    vol.Required("notify"): str,
    vol.Required("write"): str,
    vol.Optional("timeout", default=20): vol.All(vol.Coerce(float), vol.Range(min=1, max=60)),
})
@websocket_api.async_response
async def ws_open(hass, connection, msg):
    key = (id(connection), msg["id"])
    if len(_links(hass)) >= MAX_LINKS:
        connection.send_error(msg["id"], "busy", "too many Bluetooth links are open")
        return

    early: list[dict[str, Any]] | None = []  # events before the result goes out are held, so order is kept

    def emit(event: dict[str, Any]) -> None:
        if early is not None:
            early.append(event)
        else:
            connection.send_message(websocket_api.event_message(msg["id"], event))

    try:
        link, info = await open_link(HomeAssistantRadio(hass), msg["address"], msg["notify"], msg["write"],
                                     msg["timeout"], emit)
    except PipeError as exc:
        connection.send_error(msg["id"], "unreachable", str(exc))
        return
    _links(hass)[key] = link

    def unsubscribe() -> None:
        _links(hass).pop(key, None)
        hass.async_create_task(link.close())

    connection.subscriptions[msg["id"]] = unsubscribe
    connection.send_result(msg["id"])
    held, early = early, None
    connection.send_message(websocket_api.event_message(msg["id"], {"type": "connected", **info}))
    for event in held or []:
        connection.send_message(websocket_api.event_message(msg["id"], event))


@websocket_api.require_admin
@websocket_api.websocket_command({
    vol.Required("type"): "localpaw_ble/write",
    vol.Required("link"): int,
    vol.Required("data"): str,
})
@websocket_api.async_response
async def ws_write(hass, connection, msg):
    link = _links(hass).get((id(connection), msg["link"]))
    if link is None:
        connection.send_error(msg["id"], "not_found", "no such open link")
        return
    try:
        await asyncio.wait_for(link.write(bytes.fromhex(msg["data"])), 10)
    except (PipeError, ValueError, TimeoutError) as exc:
        connection.send_error(msg["id"], "write_failed", str(exc) or "the write timed out")
        return
    connection.send_result(msg["id"])
