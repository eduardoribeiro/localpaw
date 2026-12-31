"""The notification settings (ADR-0019): `GET`/`PUT /api/notifications` and `POST /api/notifications/test`.

Under the panel's own authentication. A destination's address and token are accepted but never returned.
"""
from __future__ import annotations

from aiohttp import web

from localpaw.notifications import channels
from localpaw.web.api._common import _json_body


async def api_notifications(request: web.Request) -> web.Response:
    notifier = request.app.get("notifier")
    if notifier is None:
        return web.json_response({"error": "notifications are not available"}, status=409)
    if request.method == "PUT":
        body = await _json_body(request)
        if not isinstance(body, dict):
            return web.json_response({"error": "expected an object"}, status=400)
        try:
            notifier.update(body)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
    return web.json_response(notifier.view())


async def api_notifications_test(request: web.Request) -> web.Response:
    """`POST {id}`: send a test through one saved channel. `{ok}`; the reason a channel failed is in the log."""
    notifier = request.app.get("notifier")
    body = await _json_body(request)
    if notifier is None or not isinstance(body, dict):
        return web.json_response({"error": "expected {id}"}, status=400)
    try:
        ok = await notifier.send_test(str(body.get("id") or ""))
    except KeyError:
        return web.json_response({"error": "no such channel"}, status=404)
    return web.json_response({"ok": ok})


async def api_notifications_services(request: web.Request) -> web.Response:
    """`GET`: the notify services Home Assistant offers, for the picker. `{services}`, or `{services: null}` when it cannot
    be asked; the panel then keeps a plain text field."""
    return web.json_response({"services": await channels.list_notify_services()})
