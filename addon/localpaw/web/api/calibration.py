"""GET/PUT how many grams one portion of a feeder weighs (ADR-0017 section 5, LPW-155).

Display only: nothing here is ever sent to a device, and no entity key, unique id or published value changes. A feeder
amount is a number of portions until the owner has weighed what the feeder drops; the grams they measured are stored here
for a PetKit feeder (`{data_dir}/portion_calibration.json`, written atomically) and in Petlibro's own per-device settings
for a Petlibro one, so one panel card covers both.

PetKit states a rough figure (about 10 g per portion, varying with kibble size and density). It is returned as `estimate`,
labelled the manufacturer's, and never stored or presented as the owner's own measurement.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from aiohttp import web

from localpaw.manufacturers.petlibro import cards as petlibro_cards
from localpaw.manufacturers.petlibro import device_settings
from localpaw.utils.coerce import to_float
from localpaw.utils.jsonio import atomic_write_json, read_json
from localpaw.web.api._common import _json_body
from localpaw.web.api.cards import device_card

log = logging.getLogger(__name__)

MIN_GRAMS, MAX_GRAMS = device_settings.MIN_GRAMS, device_settings.MAX_GRAMS
#: PETKIT's own figure for one feeder portion: "generally about 10 g (roughly 1/12 to 1/10 of a cup), though the exact
#: weight shifts with kibble size and density". Shown as an estimate, never as a measurement.
PETKIT_ESTIMATE_GRAMS = 10.0


def _path(request: web.Request) -> str:
    return os.path.join(request.app["cfg"].get("data_dir", "/data"), "portion_calibration.json")


def load_petkit(path: str) -> dict[str, float]:
    """`{petkit_id: grams}`, ignoring anything that is not a usable number."""
    raw = read_json(path, {})
    out: dict[str, float] = {}
    if isinstance(raw, dict):
        for key, value in raw.items():
            grams = to_float(value, None) if not isinstance(value, bool) else None
            if grams is not None and MIN_GRAMS <= grams <= MAX_GRAMS:
                out[str(key)] = round(grams, 2)
    return out


def _petkit_feeders(request: web.Request) -> list[dict[str, Any]]:
    reg, ble = request.app["registry"], request.app["ble_registry"]
    return [c for c in (device_card(d, ble) for d in reg.all()) if c.get("category") == "feeder"]


def _petlibro(request: web.Request):
    runtime = request.app.get("petlibro")
    return runtime if runtime is not None and runtime.enabled else None


def _entry(brand: str, card: dict[str, Any], grams: float | None) -> dict[str, Any]:
    return {"brand": brand, "id": str(card["id"]), "name": card["name"], "grams_per_portion": grams,
            "estimate": PETKIT_ESTIMATE_GRAMS if brand == "petkit" else None,
            "estimate_source": "PETKIT's own figure" if brand == "petkit" else None}


async def api_calibration_get(request: web.Request) -> web.Response:
    """`GET /api/calibration` -> `{feeders: [{brand, id, name, grams_per_portion, estimate, estimate_source}]}`;
    `grams_per_portion` is null until the owner has measured that feeder."""
    saved = load_petkit(_path(request))
    out = [_entry("petkit", c, saved.get(str(c["id"]))) for c in _petkit_feeders(request)]
    runtime = _petlibro(request)
    if runtime is not None:
        for dev in runtime.devices():
            c = petlibro_cards.card(dev)
            if c.get("category") == "feeder":
                out.append(_entry("petlibro", c, (dev.get("settings") or {}).get("grams_per_portion")))
    return web.json_response({"feeders": out})


async def api_calibration_put(request: web.Request) -> web.Response:
    """`PUT /api/calibration {brand, id, grams_per_portion}`; null or empty clears the measurement."""
    body = await _json_body(request)
    if not isinstance(body, dict):
        return web.json_response({"error": "expected an object"}, status=400)
    brand, ident, value = body.get("brand"), str(body.get("id") or "").strip(), body.get("grams_per_portion")
    if value in (None, ""):
        grams: float | None = None
    else:
        grams = to_float(value, None) if not isinstance(value, bool) else None
        if grams is None or not MIN_GRAMS <= grams <= MAX_GRAMS:
            return web.json_response(
                {"error": f"grams per portion is a number from {MIN_GRAMS} to {MAX_GRAMS:g}"}, status=400)
        grams = round(grams, 2)
    if brand == "petkit":
        if ident not in {str(c["id"]) for c in _petkit_feeders(request)}:
            return web.json_response({"error": "that is not a feeder LocalPaw knows"}, status=400)
        path = _path(request)
        data = load_petkit(path)
        if grams is None:
            data.pop(ident, None)
        else:
            data[ident] = grams
        atomic_write_json(path, data)
        return web.json_response({"brand": brand, "id": ident, "grams_per_portion": grams})
    if brand == "petlibro":
        runtime = _petlibro(request)
        if runtime is None:
            return web.json_response({"error": "Petlibro is not turned on"}, status=409)
        serial = ident.upper()
        if not serial or not runtime.policy.is_enrolled(serial):
            return web.json_response({"error": "that device is not enrolled"}, status=400)
        try:
            saved = runtime.device_settings.update(serial, {"grams_per_portion": grams})
        except device_settings.SettingsError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        return web.json_response({"brand": brand, "id": serial, "grams_per_portion": saved.get("grams_per_portion")})
    return web.json_response({"error": "brand is petkit or petlibro"}, status=400)
