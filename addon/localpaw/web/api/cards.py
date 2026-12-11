"""`GET /api/cards`: the Devices page's card grid, one object per device and accessory.

Read-only. Built from the same entity values the detail view uses, so a card and the
detail can never disagree about what a sensor reads. The rules for what is urgent
live in `manufacturers/petkit/cards.py`; this file only gathers the inputs.
"""
from __future__ import annotations

from typing import Any

from aiohttp import web

from localpaw.devices.ble.relay_policy import (
    RELAY_FULL, RELAY_READINGS_ONLY, relay_capability,
)
from localpaw.manufacturers.petkit import cards
from localpaw.manufacturers.petlibro import cards as petlibro_cards
from localpaw.manufacturers.petkit.commands import ALL_ACTIONS
from localpaw.utils.const import device_display_name
from localpaw.web.api.ble import _ble_view
from localpaw.web.api.devices import ACTION_PROMPTS, DESTRUCTIVE_ACTIONS, resolved_entities


OFFLINE_REASON = (
    "Offline: LocalPaw has not heard from it, and a feed or clean that waits for it to come back is dropped."
)
RELAY_OFFLINE_REASON = "Offline: the device that relays for it is not connected."


def with_disabled_reason(actions: list[dict[str, Any]], reason: str | None) -> list[dict[str, Any]]:
    """Every action carries `disabled_reason`: null when it can run, a sentence when it cannot.

    The panel shows the sentence beside the greyed button, so a disabled control never has to be
    guessed at. One reason for the whole card today (the device is not connected); a per-action
    reason slots into the same field.
    """
    return [{**a, "disabled_reason": reason} for a in actions]


def device_card(d: Any, ble_registry: Any) -> dict[str, Any]:
    category = cards.category_of(d.device_type)
    ents = resolved_entities(d)
    alerts = cards.alerts_for(ents)
    via = "Over MQTT" if d.mqtt_connected else "Local · commands wait up to ~10 s"
    return {
        "id": d.petkit_id, "kind": "device", "type": d.device_type, "category": category,
        "name": device_display_name(d.device_type), "online": bool(d.online),
        "mqtt": bool(d.mqtt_connected),
        "status": cards.status_for(bool(d.online), alerts), "alerts": alerts,
        "facts": cards.facts_for(category, ents),
        "actions": with_disabled_reason(
            cards.actions_for(category, ents, ALL_ACTIONS, DESTRUCTIVE_ACTIONS, ACTION_PROMPTS),
            None if d.online else OFFLINE_REASON,
        ),
        "via": via, "last_seen": d.last_heartbeat or d.last_state_report or d.last_seen,
        "children": [b.petkit_id for b in (ble_registry.get_linked(d.petkit_id) if ble_registry else [])],
        # What this device can do as a Bluetooth parent. The "add a fountain"
        # guide marks an ESP32 one as readings-only BEFORE anyone pairs to it.
        "ble_relay": relay_capability(d),
    }


def accessory_card(view: dict[str, Any]) -> dict[str, Any]:
    category = cards.category_of(view["ble_type"])
    ents = view["entities"]
    alerts = cards.alerts_for(ents)
    online = bool(view["parent_online"])
    direct = view.get("transport") == "direct"
    if direct:
        via = "Direct, through the Bluetooth proxy"
        link = view.get("direct") or {}
        if link.get("last_ok") is False and link.get("last_error"):
            alerts = [{"level": "warn", "text": f"Bluetooth proxy: {link['last_error']}",
                       "key": "direct_link"}, *alerts]
    else:
        via = f"Via {view['parent_name']} (Bluetooth)" if view["parent_name"] else "No device relays for it"
        if view["relay"] == RELAY_READINGS_ONLY:
            via += " · readings only"
    # An accessory's buttons are writes too (a filter reset), so they go when
    # the parent cannot pass one on.
    buttons = [e for e in ents if e.get("component") == "button"][:2] if view["relay"] == RELAY_FULL else []
    return {
        "id": view["petkit_id"], "kind": "accessory", "type": view["ble_type"], "category": category,
        "name": view["name"], "online": online, "status": cards.status_for(online, alerts),
        "transport": view.get("transport", "relay"),
        "alerts": alerts, "facts": cards.facts_for(category, ents),
        "actions": with_disabled_reason(
            [{"key": b["key"], "label": b["name"], "destructive": False, "prompt": None} for b in buttons],
            None if online else RELAY_OFFLINE_REASON,
        ),
        "via": via, "last_seen": view["last_seen"], "children": [], "parent": view["link_with"],
        "relay": view["relay"], "control_blocked": view["control_blocked"],
    }


async def api_cards(request: web.Request) -> web.Response:
    reg = request.app["registry"]
    ble = request.app["ble_registry"]
    out = [device_card(d, ble) for d in reg.all()]
    out += [accessory_card(_ble_view(a, reg, request.app.get("direct_ble"))) for a in ble.all()]
    petlibro = request.app.get("petlibro")
    if petlibro is not None and petlibro.enabled:
        out += [petlibro_cards.card(d) for d in petlibro.devices()]
    return web.json_response(out)
