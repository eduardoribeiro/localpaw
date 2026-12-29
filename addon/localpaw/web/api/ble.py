"""BLE accessories: pairing them, importing them, and writing to them.

Pairing lives here because it lives in the cloud, and we are the cloud — see the
comment over `ACCESSORY_ID_BASE` for why a form and not a discovery scan. The
delivery rules differ from a real device's on purpose: an accessory has no
heartbeat queue, so a command is either relayed by a parent that is on MQTT
right now, or refused.
"""
from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any

import aiohttp
from aiohttp import web

from localpaw.manufacturers.petkit.delivery import deliver
from localpaw.devices.ble import (
    BLE_TYPES, CLOUD_BINDING_ENDPOINTS, ble_command_for, cloud_bindings, normalize_mac,
)
from localpaw.devices.base import Refused
from localpaw.devices.ble.direct import guess_ble_type
from localpaw.devices.ble.gatt import LinkError
from localpaw.devices.ble.proxies import ProxySet
from localpaw.devices.ble.relay_policy import (
    DIRECT_BLE_NOTE, RELAY_FULL, RELAY_READINGS_ONLY, relay_capability, write_blocked_reason,
)
from localpaw.manufacturers.petkit.commands import PROPERTY_SET_SUFFIX, make_mqtt_property_set
from localpaw.ha.entities.ble import get_ble_entities
from localpaw.http.cloud_fetch import CLOUD_TIMEOUT, CloudRefused, fetch_as_device
from localpaw.utils.coerce import to_int
from localpaw.utils.const import device_display_name
from localpaw.utils.dicts import dig_path
from localpaw.web.api._common import _cloud_upstream, _json_body, _path_id

if TYPE_CHECKING:
    from localpaw.devices.ble import BLEDevice, BLERegistry
    from localpaw.devices.registry import DeviceRegistry

log = logging.getLogger(__name__)


# --- BLE accessories ---------------------------------------------------------
# A K3 Pura Air spray or W5 fountain has no network identity: it is reached over BLE
# by a mains-powered neighbour that relays for it. The device does NOT discover
# accessories — it pulls a list from the cloud (`dev_ble_device`) and scans for
# exactly those MACs, and no firmware in any of the three we have examined has
# an endpoint for reporting a newly-found one upward. Pairing happens in
# PetKit's app, which is to say in the cloud; since we ARE the cloud, pairing
# has to be entered here. That is why this is a form and not a discovery scan.


#: Accessory ids are allocated from here up. Deliberately far above the 8-digit
#: ids PetKit issues real devices, so a generated one cannot be mistaken for a
#: real device id and cannot collide with one that registers later.
ACCESSORY_ID_BASE = 900001


def _next_accessory_id(reg: DeviceRegistry, ble: BLERegistry) -> int:
    """An unused id for a new accessory.

    The id is ours to choose. The firmware stores whatever we send in its relay
    list, but every report it sends back identifies the accessory by
    `{"mac", "type"}` — the id appears in no report format string in any of the
    three firmwares. So it is a handle for our side (it becomes the Home
    Assistant device identity and the MQTT topic), not something the user has
    to go and look up.
    """
    taken = {d.petkit_id for d in ble.all()} | {d.petkit_id for d in reg.all()}
    candidate = ACCESSORY_ID_BASE
    while candidate in taken:
        candidate += 1
    return candidate


def _ble_view(dev: BLEDevice, reg: DeviceRegistry | None = None,
              direct: Any = None) -> dict[str, Any]:
    """One accessory as the panel shows it: identity, wire entry, and its state.

    Carries the same `entities` block a real device's detail does — resolved
    values included — because the panel renders an accessory as its own device
    panel and reuses the very same table and control renderers. Without it the
    accessory was three cells in its parent's card while its decoded state, its
    entities and its controls existed only in Home Assistant.

    The state document needs no adapter: an accessory's `value_path` is already
    `states.x`/`consumables.x` and `dev.state` has exactly those sections, so
    `dig_path` reads it directly. A button has no path and no value — it is an
    action, and `None` is the honest answer rather than the whole document.
    """
    entities = get_ble_entities(dev.ble_type)
    parent = reg.get(dev.link_with) if (reg and dev.link_with) else None
    return {
        "petkit_id": dev.petkit_id,
        "ble_type": dev.ble_type,
        "name": device_display_name(dev.ble_type),
        # Who relays for it. An accessory with no reachable parent is not
        # merely offline, it is unaddressable, and the panel says which.
        "parent_name": device_display_name(parent.device_type) if parent else "",
        "parent_type": parent.device_type if parent else "",
        # A direct accessory has no parent to be online: it is reachable as long as a Bluetooth proxy is
        # configured and its last try (if there was one) did not fail, or it was heard lately anyway (a
        # parent device that still relays it reports every half hour).
        "parent_online": (bool(direct and direct.reachable(dev))
                          if dev.transport == "direct" else bool(parent and parent.online)),
        "transport": dev.transport,
        "direct": direct.view(dev) if direct is not None and dev.transport == "direct" else None,
        # Whether a Bluetooth proxy is configured at all, so the panel knows to offer the switch.
        "proxy_configured": bool(direct is not None and direct.enabled),
        # What the parent can do for it right now (`relay_policy.RELAY_*`), and
        # in words when that is less than everything. An ESP32 parent on HTTP
        # relays readings but no commands, and the panel says so rather than
        # offering controls that cannot work.
        # A direct accessory is controlled through the proxy, whatever any parent could do for it.
        "relay": RELAY_FULL if dev.transport == "direct" else relay_capability(parent),
        "control_blocked": "" if dev.transport == "direct" else write_blocked_reason(parent),
        "direct_ble_note": DIRECT_BLE_NOTE,
        "last_seen": dev.last_seen,
        "entities": [{
            "component": e.component, "key": e.key, "name": e.name,
            "value_path": e.value_path, "unit": e.unit, "device_class": e.device_class,
            "icon": e.icon, "options": e.options, "option_values": e.option_values,
            "settable": e.is_settable,
            "entity_category": e.entity_category,
            "min": e.min_value, "max": e.max_value, "step": e.step,
            "value": dig_path(dev.state, e.value_path) if e.value_path else None,
        } for e in entities],
        "mac": dev.mac,
        # Whether one is stored, never the value: it lets whoever holds it operate the
        # accessory over Bluetooth, and nothing in the panel needs it back after saving
        # (docs/SECURITY_REVIEW.md, area 5).
        "secret_set": bool(dev.secret),
        "interval": dev.interval,
        "link_with": dev.link_with,
        "serial_number": dev.serial_number,
        "scan_type": dev.scan_type,
        # True when the `type` in the wire entry below is a working assumption
        # rather than a value anybody has captured. Surfaced because the person
        # who can settle it is the one whose fountain either pairs or does not.
        "scan_type_is_guessed": dev.scan_type_is_guessed,
        # Exactly what `dev_ble_device` will hand the parent, so a user can see
        # whether what they typed is what the device will be told to scan for.
        # What the parent is sent, minus the secret (the panel only reads `type` from it).
        "wire_entry": {**dev.to_ble_list_entry(), "secret": "set" if dev.secret else ""},
        "state": dev.state,
    }


async def _send_k3_link(request: web.Request, parent_id: int, k3_id: int) -> str:
    """Tell a parent litter box which K3 it owns. Returns the transport used.

    A K3 is the one accessory NOT served through `dev_ble_device` — the relay
    list deliberately excludes it — so pairing one means writing `k3Id` on the
    parent instead. `autoRefresh` rides along on a link, and `k3Id: 0` unlinks.
    Both come from localkit's `PetkitPuraMax::link/unlink`, which is the only
    source for this; no capture of ours has ever contained a linked K3.

    Best-effort by design: the accessory is registered either way, because a
    parent that is asleep must not fail the pairing the user just entered. It
    picks the property up from `dev_device_info` on its next poll regardless.
    """
    reg = request.app["registry"]
    bridge = request.app.get("bridge")
    parent = reg.get(parent_id)
    if parent is None:
        return "no parent"

    params = {"k3Id": k3_id, "autoRefresh": 1} if k3_id else {"k3Id": 0}
    envelope = make_mqtt_property_set(params)
    receipt = await deliver(parent, PROPERTY_SET_SUFFIX, envelope, bridge=bridge)
    return receipt.transport or "heartbeat-queue"


async def _nudge_relay_list(request: web.Request, parent_id: int) -> None:
    """Tell a parent to refetch `dev_ble_device` now, after its list changed.

    Without it a pairing takes effect on the parent's own schedule, and that
    schedule is `nextTick: 3600` — an hour in which the accessory is in the
    panel, in Home Assistant, and invisible to the device meant to scan for it.
    The poll meanwhile pushes `connect` for a MAC the parent has never been
    told about, which fails exactly like a wrong scan type does.

    Best effort: a parent that is off MQTT picks the change up on its next
    fetch, which is the behaviour we had for everything.
    """
    bridge = request.app.get("bridge")
    reg = request.app["registry"]
    parent = reg.get(parent_id) if parent_id else None
    if bridge is None or parent is None:
        return
    try:
        await bridge.publish_relay_update(parent)
    except Exception as exc:  # a refresh is a convenience, never a failure
        log.warning("Could not nudge parent %d to refresh its relay list: %s",
                    parent_id, exc)


async def api_ble_accessories(request: web.Request) -> web.Response:
    """List (GET) or pair/update (POST) a BLE accessory.

    POST body: `{ble_type, petkit_id, link_with, mac, secret, interval,
    serial_number}`. The five wire fields are the ones the firmware's own parse
    logs name (`id`, `mac`, `secret`, `interval`, `type` in
    `ble_relay_network.c`), so this form is the protocol, not a UI convenience.

    Answers `{"accessories": [...]}` either way, so the caller never has to
    re-fetch after a write.
    """
    ble = request.app["ble_registry"]
    reg = request.app["registry"]
    if ble is None:
        return web.json_response({"error": "no BLE registry"}, status=503)

    if request.method == "POST":
        body = await _json_body(request)
        if not isinstance(body, dict):
            return web.json_response({"error": "expected an object"}, status=400)

        ble_type = str(body.get("ble_type", "")).lower().strip()
        if ble_type not in BLE_TYPES:
            return web.json_response(
                {"error": f"ble_type must be one of {', '.join(BLE_TYPES)}"}, status=400)

        petkit_id = to_int(body.get("petkit_id"), 0) or 0
        if petkit_id < 0:
            return web.json_response({"error": "petkit_id cannot be negative"}, status=400)
        if not petkit_id:
            petkit_id = _next_accessory_id(reg, ble)
        # An accessory shares the `petkit_{id}` HA identity and the
        # `localpaw/{id}/state` topic with real devices, so a collision does
        # not merely confuse the panel — it makes two devices fight over one
        # Home Assistant entity set.
        if reg.get(petkit_id) is not None:
            return web.json_response(
                {"error": f"id {petkit_id} is already a real device"}, status=409)

        mac = normalize_mac(str(body.get("mac", "")))
        if not mac:
            return web.json_response(
                {"error": "mac must be 12 hex digits, e.g. AA:BB:CC:DD:EE:FF"}, status=400)
        clash = ble.get_by_mac(mac)
        if clash is not None and clash.petkit_id != petkit_id:
            return web.json_response(
                {"error": f"mac already paired to id {clash.petkit_id}"}, status=409)

        link_with = to_int(body.get("link_with"), 0) or 0
        if link_with and reg.get(link_with) is None:
            return web.json_response({"error": f"no device with id {link_with}"}, status=400)

        transport = str(body.get("transport") or "relay").strip().lower()
        if transport not in ("relay", "direct"):
            return web.json_response({"error": "transport is relay or direct"}, status=400)
        if transport == "direct":
            refusal = _direct_refusal(request, ble_type)
            if refusal:
                return web.json_response({"error": refusal}, status=409)
        elif not link_with:
            return web.json_response(
                {"error": "an accessory relayed through a device needs that device (link_with)"},
                status=400)

        ble.register(
            ble_type=ble_type,
            petkit_id=petkit_id,
            mac=mac,
            secret=str(body.get("secret", "")),
            interval=to_int(body.get("interval"), 240) or 240,
            link_with=link_with,
            serial_number=str(body.get("serial_number", "")),
            # Optional: overrides the `type` the parent is told to scan for.
            # Only the W5's is a captured value, so for the other fountains this
            # is the field that turns a guess into something a user can correct.
            scan_type=max(to_int(body.get("scan_type"), 0) or 0, 0),
            transport=transport,
        )
        await _announce_pairing(request, ble.get(petkit_id))

    return web.json_response({"accessories": [_ble_view(d, reg, request.app.get("direct_ble")) for d in ble.all()]})


def _direct_refusal(request: web.Request, ble_type: str) -> str:
    """Why this accessory cannot be reached directly, or '' if it can."""
    direct = request.app.get("direct_ble")
    if direct is None or not direct.enabled:
        return ("no way to reach Bluetooth directly is configured: turn on \"Use Home Assistant's Bluetooth\" "
                "(ble_homeassistant), or set a proxy address (ble_proxy_host), in the add-on's Configuration")
    if ble_type == "k3":
        return "a K3 spray is linked from its litter box and cannot be reached directly"
    return ""


def _read_in_background(request: web.Request, dev: BLEDevice) -> None:
    direct = request.app.get("direct_ble")
    if direct is None or not direct.enabled:
        return
    task = asyncio.ensure_future(direct.read(dev))
    task.add_done_callback(lambda t: t.cancelled() or t.exception())  # a failure is already recorded


async def _direct_command(request: web.Request, dev: BLEDevice, entity: Any, value: Any) -> web.Response:
    """The panel's write to an accessory reached through a Bluetooth proxy."""
    direct = request.app.get("direct_ble")
    if direct is None or not direct.enabled:
        return web.json_response({"error": "no Bluetooth proxy is configured"}, status=409)
    try:
        cmd, payload = ble_command_for(dev, entity.key, value)
    except Refused as exc:
        return web.json_response({"error": str(exc)}, status=400)
    if not await direct.write(dev, cmd, payload):
        return web.json_response(
            {"error": (direct.last.get(dev.petkit_id) or {}).get("error") or "nothing was sent"},
            status=502)
    request.app["hub"].record_command(dev.petkit_id, "ble", f"{entity.key}={value} (cmd {cmd}, direct)")
    return web.json_response({"ok": True, "delivered": "ble-direct", "entity": entity.key, "cmd": cmd})


async def api_ble_proxy(request: web.Request) -> web.Response:
    """Can LocalPaw reach the Bluetooth proxy, and what is it. `{configured, connected, name, error}`."""
    direct = request.app.get("direct_ble")
    if direct is None:
        return web.json_response({"configured": False, "connected": False, "error": "not available"})
    return web.json_response(await direct.status())


async def api_ble_settings(request: web.Request) -> web.Response:
    """How LocalPaw reaches Bluetooth. `GET` the settings; `PUT {...}` saves them and applies them at once.

    The add-on options are the starting values and what is saved here wins. Secrets (the proxy key and password,
    Home Assistant's access token) are accepted but never returned: only `<name>_set` says whether one exists.
    A PUT answers with the settings and the live status of the new route.
    """
    settings = request.app.get("ble_settings")
    direct = request.app.get("direct_ble")
    if settings is None or direct is None:
        return web.json_response({"error": "Bluetooth is not available"}, status=409)
    if request.method == "PUT":
        body = await _json_body(request)
        if not isinstance(body, dict):
            return web.json_response({"error": "expected an object"}, status=400)
        try:
            settings.update(body)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except OSError:
            log.exception("Could not save the Bluetooth settings")
            return web.json_response({"error": "could not save the settings (is the data folder writable?)"},
                                     status=500)
        backends = settings.backends()
        await direct.set_backend(ProxySet(backends) if backends else None)
    return web.json_response({"settings": settings.view(), "status": await direct.status()})


async def api_ble_proxy_scan(request: web.Request) -> web.Response:
    """Listen through the proxy and list the PetKit accessories it hears (`?seconds=`, 3 to 15).

    `?all=1` lists everything instead. Each entry carries the model guessed from its name and whether
    LocalPaw already has it, so the wizard can offer the ones that are new.
    """
    direct = request.app.get("direct_ble")
    if direct is None or not direct.enabled:
        return web.json_response({"error": "no Bluetooth proxy is configured"}, status=409)
    seconds = min(max(float(to_int(request.query.get("seconds"), 8) or 8), 3.0), 15.0)
    try:
        heard = await direct.scan(seconds)
    except LinkError as exc:
        return web.json_response({"error": str(exc)}, status=502)
    ble = request.app["ble_registry"]
    show_all = request.query.get("all") == "1"
    out = []
    for a in heard:
        kind = guess_ble_type(a.name)
        if not (kind or show_all or a.name.lower().startswith("petkit")):
            continue
        known = ble.get_by_mac(a.address)
        out.append({"mac": a.address, "name": a.name, "rssi": a.rssi, "via": a.via, "ble_type": kind,
                    "known_id": known.petkit_id if known else None})
    return web.json_response({"devices": out, "heard": len(heard)})


async def api_ble_proxy_probe(request: web.Request) -> web.Response:
    """Connect to one accessory, verify the secret and read once, without registering anything.

    POST `{ble_type, mac, secret}`. The wizard's "test it" step. Answers `{ok, reading}` or `{ok: false,
    error}` with the reason in words.
    """
    direct = request.app.get("direct_ble")
    if direct is None or not direct.enabled:
        return web.json_response({"ok": False, "error": "no Bluetooth proxy is configured"}, status=409)
    body = await _json_body(request)
    if not isinstance(body, dict):
        return web.json_response({"error": "expected an object"}, status=400)
    known = request.app["ble_registry"].get(to_int(body.get("petkit_id"), 0) or 0)
    if known is not None:
        # An accessory already added: its stored secret is used here, so it never has to travel to the panel.
        return web.json_response(await direct.probe(known.ble_type, known.mac, known.secret))
    ble_type = str(body.get("ble_type", "")).lower().strip()
    mac = normalize_mac(str(body.get("mac", "")))
    if ble_type not in BLE_TYPES or not mac:
        return web.json_response({"error": "a model and a Bluetooth address are required"}, status=400)
    return web.json_response(await direct.probe(ble_type, mac, str(body.get("secret", ""))))


async def api_ble_transport(request: web.Request) -> web.Response:
    """Switch an accessory between `relay` and `direct`: POST `{transport, link_with?}`.

    Going direct needs a configured proxy; going back to relay needs a device to relay through (the
    one it had, or `link_with`). Both parents are told, so the old one stops scanning for it.
    """
    ble = request.app["ble_registry"]
    reg = request.app["registry"]
    dev = ble.get(to_int(request.match_info.get("id"), 0) or 0)
    if dev is None:
        return web.json_response({"error": "not found"}, status=404)
    body = await _json_body(request)
    transport = str((body or {}).get("transport", "")).strip().lower() if isinstance(body, dict) else ""
    if transport not in ("relay", "direct"):
        return web.json_response({"error": "transport is relay or direct"}, status=400)
    if transport == "direct":
        refusal = _direct_refusal(request, dev.ble_type)
        if refusal:
            return web.json_response({"error": refusal}, status=409)
    else:
        link_with = to_int(body.get("link_with"), 0) or dev.link_with
        if not link_with or reg.get(link_with) is None:
            return web.json_response(
                {"error": "choose the device that will relay it (link_with)"}, status=400)
        dev.link_with = link_with
    dev.transport = transport
    ble.note_list_changed(dev.link_with)
    ble.mark_dirty()
    await _announce_pairing(request, dev)
    publisher = request.app.get("ha_publisher")
    if publisher is not None:
        await publisher.publish_ble_control_availability(dev, force=True)
    return web.json_response({"accessories": [_ble_view(d, reg, request.app.get("direct_ble")) for d in ble.all()]})


async def _announce_pairing(request: web.Request, dev: BLEDevice | None) -> None:
    """Make a just-paired accessory real to Home Assistant and to its parent.

    Shared by hand-pairing and by cloud import so the two cannot drift: an
    accessory that reaches the registry through one path and not the other is
    the kind of difference nobody notices until a device is silent.
    """
    if dev is None:
        return

    # Publish immediately rather than waiting for the next HA reconnect:
    # an accessory that appears in the panel but not in HA reads as broken.
    publisher = request.app.get("ha_publisher")
    if publisher is not None:
        await publisher.publish_ble_discovery(dev)
        await publisher.publish_ble_state(dev)

    if dev.transport == "direct":
        # Nobody relays it: take the first reading now, in the background, so it appears without
        # waiting out its interval. A parent it used to be relayed by is told to drop it.
        _read_in_background(request, dev)
        await _nudge_relay_list(request, dev.link_with)
        return

    # A W5 is picked up from the relay list the parent already polls; a K3
    # is not in that list at all and has to be named on the parent.
    if dev.ble_type == "k3" and dev.link_with:
        await _send_k3_link(request, dev.link_with, dev.petkit_id)
    else:
        await _nudge_relay_list(request, dev.link_with)


async def api_ble_import(request: web.Request) -> web.Response:
    """Ask PetKit which accessories this device owns, and pair them here.

    POST body: `{device_id}`.

    One request out and one answer back, on a button — nothing runs in the
    background and nothing is staged. That is the whole design: the account is
    asked when somebody wants to know, not on a schedule of ours.

    Three endpoints are read, because a K3 is in none of the same places a
    fountain is: `dev_ble_device` lists the relayed accessories, and the spray's
    binding and parameters live in `dev_device_info` and `dev_k3_device_info`
    (issue #6, and the half of #17 that needs the account's `secret`).

    Answers `{imported, results, accessories}` where `results` names every
    accessory and what happened to it, refusals included — an import that
    quietly covers four of five is worse than one that says so.
    """
    ble = request.app["ble_registry"]
    reg = request.app["registry"]
    if ble is None:
        return web.json_response({"error": "no BLE registry"}, status=503)

    body = await _json_body(request)
    if not isinstance(body, dict):
        return web.json_response({"error": "expected an object"}, status=400)

    device = reg.get(to_int(body.get("device_id"), 0) or 0)
    if device is None:
        return web.json_response({"error": "no such device"}, status=404)

    # `dev_k3_device_info` is a litter box's endpoint — PetKit answers 404 to a
    # feeder or a camera asking, and the firmware string behind it is
    # `t4/dev_k3_device_info`. Skipped rather than asked-and-reported, so the
    # answer for a device that can never have a spray is not a line of noise.
    endpoints = sorted(
        e for e in CLOUD_BINDING_ENDPOINTS
        if e != "dev_k3_device_info" or device.is_litter)

    results: list[dict[str, Any]] = []
    paired: list[Any] = []
    refused_unknown = False
    async with aiohttp.ClientSession(timeout=CLOUD_TIMEOUT) as session:
        for endpoint in endpoints:
            try:
                payload = await fetch_as_device(
                    session, _cloud_upstream(request), device, endpoint)
            except CloudRefused as e:
                # Not fatal on its own: one endpoint refusing must not cost the
                # others. A 404 is not even reported — confirmed against the
                # real cloud on a T5, PetKit answers 404 to
                # `dev_k3_device_info`, so that endpoint is a T4's (its firmware
                # string is `t4/dev_k3_device_info`) and its absence elsewhere
                # is normal rather than a problem somebody should read about.
                if e.status == 404:
                    log.debug("PetKit has no %s for a %s", endpoint, device.device_type)
                else:
                    results.append({"endpoint": endpoint, "outcome": str(e)})
                    refused_unknown = refused_unknown or e.code == 704
                continue
            except asyncio.CancelledError:
                raise
            except Exception as e:
                return web.json_response(
                    {"error": f"could not reach PetKit: {e}"}, status=502)

            for fields in cloud_bindings(endpoint, payload, device.petkit_id):
                if reg.get(fields["petkit_id"]) is not None:
                    results.append({"petkit_id": fields["petkit_id"],
                                    "outcome": "that id is already a real device"})
                    continue
                dev, outcome = ble.apply_cloud_binding(fields)
                results.append({"petkit_id": fields["petkit_id"],
                                "ble_type": fields.get("ble_type"),
                                "mac": fields.get("mac"), "outcome": outcome})
                if dev is not None and outcome != "unchanged":
                    paired.append(dev)

    for dev in paired:
        await _announce_pairing(request, dev)

    return web.json_response({
        "imported": len(paired),
        "results": results,
        "accessories": [_ble_view(d, reg, request.app.get("direct_ble")) for d in ble.all()],
        # True when PetKit answered 704 and nothing came of it: this device is not in
        # a PetKit account, so asking it can never work. The panel says what to do.
        "account_unknown": refused_unknown and not paired,
    })


async def api_ble_relay(request: web.Request) -> web.Response:
    """Relay an already-registered accessory through a different device.

    POST body: `{device_id}`, the new parent. Changes `link_with` and nothing else, so
    the Bluetooth address, the pairing secret and the interval are untouched; that is
    why this is not the pairing form with half its fields left blank.

    Both parents are told to refetch their list. A parent that is off MQTT picks the
    change up on its own next fetch, which `dev_ble_device` schedules an hour out
    (`nextTick: 3600`); the answer says so, because "instant" would be a lie.
    """
    ble = request.app["ble_registry"]
    reg = request.app["registry"]
    if ble is None:
        return web.json_response({"error": "no BLE registry"}, status=503)
    dev = ble.get(_path_id(request))
    if dev is None:
        return web.json_response({"error": "not found"}, status=404)
    if dev.ble_type == "k3":
        return web.json_response(
            {"error": "a K3 is linked from its litter box, not relayed through another device"},
            status=400)

    body = await _json_body(request)
    if not isinstance(body, dict):
        return web.json_response({"error": "expected an object"}, status=400)
    new_parent = to_int(body.get("device_id"), 0) or 0
    parent = reg.get(new_parent)
    if parent is None:
        return web.json_response({"error": f"no device with id {new_parent}"}, status=400)
    if parent.is_ble_only:
        return web.json_response(
            {"error": f"{device_display_name(parent)} has no Wi-Fi and cannot relay"}, status=400)

    old_parent = dev.link_with
    if old_parent != new_parent:
        ble.register(ble_type=dev.ble_type, petkit_id=dev.petkit_id, link_with=new_parent)
        for parent_id in {old_parent, new_parent} - {0}:
            await _nudge_relay_list(request, parent_id)
    return web.json_response({
        "ok": True,
        "accessories": [_ble_view(d, reg, request.app.get("direct_ble")) for d in ble.all()],
        "note": "A device that polls over HTTP picks up its new list on its next fetch, "
                "which can be up to an hour away; restarting it makes it fetch sooner.",
    })


def _ble_entity_value(entity: Any, payload: str) -> int | None:
    """A panel control's payload as the integer an accessory frame carries.

    Same three shapes Home Assistant sends — ON/OFF, a select label, a decimal
    — because `controlRow` in the panel emits exactly what the HA entity would.
    None for anything else: a write to a fountain is not worth guessing at.

    A button carries no value; 0 stands in for one, and the command it builds
    never reads it.
    """
    text = payload.strip()
    if entity.component == "button":
        return 0
    if entity.component == "switch":
        upper = text.upper()
        if upper in ("ON", "1", "TRUE"):
            return 1
        if upper in ("OFF", "0", "FALSE"):
            return 0
        return None
    if entity.component == "select":
        options = list(entity.options or [])
        if text in options:
            values = entity.option_values or list(range(len(options)))
            # Twin of `ha/publisher.py::_ble_command_value` — `option_values`
            # may be strings (the W7H's voice language) and an accessory frame
            # carries a byte, so this coerces rather than casting.
            return to_int(values[options.index(text)], None)
        return None
    return to_int(text, None)


async def api_ble_command(request: web.Request) -> web.Response:
    """Set one entity on a BLE accessory, from the panel.

    The accessory twin of `api_send_command`, and it has to be a twin rather
    than a branch: the delivery rules are different in a way that matters.

    There is no `transport` here. A real device that is off MQTT still has a
    heartbeat queue to hold a command until it polls; an accessory has neither
    — it is reachable only while its parent is on MQTT, because the command is
    a `thing/service/ble` publish to that parent. So the honest answers are
    "sent" or "cannot reach it", and queueing into nothing is not one of them.

    Returns 400 with the reason when the write is refused — both CTW3 frames
    restate every field they carry, so a setting cannot be changed before the
    accessory has reported the rest of them.
    """
    ble = request.app["ble_registry"]
    reg = request.app["registry"]
    bridge = request.app.get("bridge")
    hub = request.app["hub"]

    ble_id = to_int(request.match_info.get("id"), 0) or 0
    dev = ble.get(ble_id)
    if dev is None:
        return web.json_response({"error": "not found"}, status=404)

    body = await _json_body(request)

    entity_key = body.get("entity")
    entity = next((e for e in get_ble_entities(dev.ble_type) if e.key == entity_key), None)
    if entity is None:
        return web.json_response({"error": f"unknown entity {entity_key}"}, status=400)

    value = _ble_entity_value(entity, str(body.get("value", "")))
    if value is None:
        return web.json_response(
            {"error": f"unusable value for {entity.key}"}, status=400)

    if dev.transport == "direct":
        return await _direct_command(request, dev, entity, value)

    parent = reg.get(dev.link_with) if dev.link_with else None
    if parent is None:
        return web.json_response(
            {"error": "no registered parent to relay through"}, status=409)
    if bridge is None or not getattr(bridge, "_client", None):
        return web.json_response({"error": "MQTT bridge is not running"}, status=409)
    blocked = write_blocked_reason(parent)
    if blocked:
        return web.json_response({"error": blocked}, status=409)

    try:
        cmd, payload = ble_command_for(dev, entity.key, value)
    except Refused as exc:
        return web.json_response({"error": str(exc)}, status=400)

    if not await bridge.publish_ble_command(parent, dev, cmd, payload):
        return web.json_response({"error": "nothing was sent"}, status=502)

    # No optimistic echo, deliberately. The fountain ACKs any well-framed
    # cmd 220 with `01` regardless of effect, so the write value is a claim
    # the device never made — and the next status read walks it straight
    # back (a W5 mid smart cycle reports mode byte 0, which decodes as
    # smart), which is exactly the select flicker this replaced. The state
    # now carries only what the accessory has actually reported; the read
    # asked for here is what closes the loop, instead of waiting out the
    # interval timer with a value on screen that was never the device's.
    try:
        await bridge.request_ble_reading(parent, dev)
    except Exception as exc:  # a missed confirmation read is not a failed write
        log.warning("Could not ask %s's parent for a confirmation read: %s",
                    dev.ble_type, exc)
    hub.record_command(ble_id, "ble", f"{entity.key}={value} (cmd {cmd})")
    return web.json_response({"ok": True, "delivered": "ble", "entity": entity.key,
                              "cmd": cmd, "via": parent.petkit_id})


async def api_ble_poll(request: web.Request) -> web.Response:
    """Ask an accessory's parent to fetch a reading now.

    The one action a BLE accessory has, and it is not the accessory's: nothing
    in the CTW3 protocol is shaped like "do X now" — its four writes are all
    settings. What IS worth a button is the relay itself, because an accessory
    speaks only when its parent is told to open a session, and otherwise that
    happens on a timer up to `interval` seconds away. When the scan type is a
    guess, "has it ever answered" is the only question, and waiting four
    minutes to ask it is not a workflow.
    """
    ble = request.app["ble_registry"]
    reg = request.app["registry"]
    bridge = request.app.get("bridge")
    hub = request.app["hub"]

    dev = ble.get(to_int(request.match_info.get("id"), 0) or 0)
    if dev is None:
        return web.json_response({"error": "not found"}, status=404)
    if dev.transport == "direct":
        direct = request.app.get("direct_ble")
        if direct is None or not direct.enabled:
            return web.json_response({"error": "no Bluetooth proxy is configured"}, status=409)
        if not await direct.read(dev):
            view = direct.view(dev)
            return web.json_response(
                {"error": view["summary"] or view["last_error"] or "no reading", "direct": view}, status=502)
        return web.json_response({"ok": True, "via": "bluetooth proxy", "direct": direct.view(dev)})
    parent = reg.get(dev.link_with) if dev.link_with else None
    if parent is None:
        return web.json_response(
            {"error": "no registered parent to relay through"}, status=409)
    if bridge is None or not getattr(bridge, "_client", None):
        return web.json_response({"error": "MQTT bridge is not running"}, status=409)
    if relay_capability(parent) == RELAY_READINGS_ONLY:
        # Not an error in the relay: this parent sends readings on its own
        # timer (the accessory's interval), and has no way to be asked sooner.
        return web.json_response(
            {"error": f"{device_display_name(parent.device_type)} talks to this add-on over "
                      f"HTTP only, so it sends this accessory's readings on its own, about "
                      f"every {dev.interval} s, and cannot be asked for one sooner"},
            status=409)
    if not parent.mqtt_connected:
        return web.json_response(
            {"error": f"{device_display_name(parent.device_type)} is not on MQTT — "
                      f"an accessory can only be reached while its parent is"},
            status=409)

    if not await bridge.request_ble_reading(parent, dev):
        return web.json_response({"error": "nothing was sent"}, status=502)
    hub.record_command(dev.petkit_id, "ble", "read now")
    return web.json_response({"ok": True, "via": parent.petkit_id})


async def api_ble_delete(request: web.Request) -> web.Response:
    """Unpair an accessory.

    The parent simply stops being told to scan for it on its next
    `dev_ble_device`; there is no revoke command. Its Home Assistant entities
    are left behind — nothing here publishes an empty discovery payload — so
    the answer says so rather than letting the user think HA has been tidied.
    """
    ble = request.app["ble_registry"]
    if ble is None:
        return web.json_response({"error": "no BLE registry"}, status=503)
    did = _path_id(request)
    dev = ble.get(did)
    was_k3 = dev is not None and dev.ble_type == "k3"
    parent_id = dev.link_with if dev is not None else 0
    if not ble.remove(did):
        return web.json_response({"error": "not found"}, status=404)
    if was_k3 and parent_id:
        await _send_k3_link(request, parent_id, 0)
    elif parent_id:
        # Unpairing is the same event from the parent's side: its list is one
        # shorter, and until it refetches it keeps scanning for a MAC we have
        # stopped serving.
        await _nudge_relay_list(request, parent_id)
    return web.json_response({
        "ok": True,
        "accessories": [_ble_view(d, request.app["registry"], request.app.get("direct_ble")) for d in ble.all()],
        "note": "Home Assistant keeps the entities until you delete the device there.",
    })
