"""Feed the notification layer the PetKit side's conditions on a tick (ADR-0019, slice 4).

PetKit devices and their Bluetooth accessories are the notification layer's second source, beside Petlibro's. The
layer sees only `Condition`s; the rules are in `manufacturers/petkit/conditions.py`.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any

from localpaw.devices.liveness import device_is_stale
from localpaw.manufacturers.petkit import conditions
from localpaw.notifications.conditions import Condition
from localpaw.utils.const import device_display_name
from localpaw.web.api.ble import _ble_view
from localpaw.web.api.devices import resolved_entities

log = logging.getLogger(__name__)

PERIOD_SECONDS = 60


def _name(code: str, ident: Any) -> str:
    return f"{device_display_name(code) or code} {str(ident)[-4:]}"


def collect(registry: Any, ble_registry: Any, direct_ble: Any, offline_timeout: int,
            now: float | None = None) -> list[Condition]:
    """Every condition PetKit's devices and accessories can tell now. Never raises for one bad device."""
    now = time.time() if now is None else now
    found: list[Condition] = []
    for d in registry.all():
        ident, name = str(d.petkit_id), _name(d.device_type, d.petkit_id)
        try:
            found += conditions.conditions(ident, name, resolved_entities(d))
        except Exception:  # noqa: BLE001 - one device's bad state must not silence the others
            log.exception("Could not read the conditions of device %s", ident)
        seen = max(d.last_heartbeat, d.last_state_report, d.last_seen, d.last_mqtt) > 0
        found += conditions.offline(ident, name, seen=seen, stale=device_is_stale(d, now, offline_timeout))
    for a in ble_registry.all() if ble_registry is not None else []:
        try:
            view = _ble_view(a, registry, direct_ble)
            found += conditions.conditions(str(a.petkit_id), view["name"] or _name(a.ble_type, a.petkit_id),
                                           view["entities"])
        except Exception:  # noqa: BLE001
            log.exception("Could not read the conditions of accessory %s", a.petkit_id)
    return found


async def run(notifier: Any, registry: Any, ble_registry: Any, direct_ble: Any,
              offline_timeout: Callable[[], int], period: float = PERIOD_SECONDS) -> None:
    """Forever: observe PetKit's conditions every `period` seconds."""
    while True:
        await asyncio.sleep(period)
        try:
            notifier.observe(collect(registry, ble_registry, direct_ble, offline_timeout()))
        except Exception:  # noqa: BLE001 - one bad pass must not end the loop
            log.exception("PetKit notification pass failed")

