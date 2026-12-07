"""The panel's Petlibro endpoints (ADR-0013). Nothing here ever returns a credential.

`GET /api/petlibro` the state, `POST /api/petlibro/enrol {serial, seconds?}` opens the enrolment window for
one serial, `DELETE /api/petlibro/enrol` closes it, `POST /api/petlibro/forget {serial}` removes a device and
its learned credentials. They sit behind the panel's own authentication like every other write.
"""
from __future__ import annotations

import json

from aiohttp import web

from localpaw.manufacturers.petlibro.policy import DEFAULT_ENROL_SECONDS
from localpaw.utils.coerce import to_float

_DISABLED = {"enabled": False, "port": 0, "timezone": "", "listening": False, "error": "",
             "enrolment": {"open": False, "serial": "", "seconds_left": 0.0}, "devices": []}


async def _body(request: web.Request) -> dict | None:
    try:
        body = await request.json()
    except (ValueError, json.JSONDecodeError):
        return None
    return body if isinstance(body, dict) else None


async def api_petlibro(request: web.Request) -> web.Response:
    runtime = request.app.get("petlibro")
    return web.json_response(runtime.view() if runtime is not None else _DISABLED)


async def api_petlibro_enrol(request: web.Request) -> web.Response:
    runtime = request.app.get("petlibro")
    if runtime is None or not runtime.enabled:
        return web.json_response({"error": "Petlibro is not turned on: set petlibro_enabled in the add-on's "
                                           "options, map its port, and restart"}, status=409)
    body = await _body(request)
    if body is None:
        return web.json_response({"error": "expected an object"}, status=400)
    serial = str(body.get("serial") or "").strip()
    seconds = to_float(body.get("seconds"), DEFAULT_ENROL_SECONDS) or DEFAULT_ENROL_SECONDS
    try:
        return web.json_response(runtime.enrol(serial, seconds))
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)


async def api_petlibro_cancel(request: web.Request) -> web.Response:
    runtime = request.app.get("petlibro")
    if runtime is not None:
        runtime.policy.close_enrolment()
    return web.json_response({"ok": True})


async def api_petlibro_forget(request: web.Request) -> web.Response:
    runtime = request.app.get("petlibro")
    body = await _body(request)
    if runtime is None or body is None:
        return web.json_response({"error": "nothing to forget"}, status=400)
    removed = runtime.forget(str(body.get("serial") or "").strip())
    return web.json_response({"ok": removed}, status=200 if removed else 404)
