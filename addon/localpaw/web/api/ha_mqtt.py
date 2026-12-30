"""Where LocalPaw publishes to Home Assistant, set from the panel (LPW-232). See `utils/ha_mqtt_settings.py`."""
from __future__ import annotations

import logging

from aiohttp import web

from localpaw.web.api._common import _json_body

log = logging.getLogger(__name__)


async def api_ha_mqtt_settings(request: web.Request) -> web.Response:
    """`GET` the broker address and login in use (the password only as set or not); `PUT` saves and applies a change.

    `PUT {host, port, user, password}` changes what is sent; an empty or missing `password` leaves the stored one
    alone and `clear_password: true` removes it. `PUT {reset: true}` goes back to the add-on's options. The
    publisher reconnects at once; `connected` in the answer is the state at that moment, so ask again a moment later.
    """
    settings = request.app.get("ha_mqtt_settings")
    if settings is None:
        return web.json_response({"error": "publishing to Home Assistant is off in this run"}, status=409)
    if request.method == "PUT":
        body = await _json_body(request)
        try:
            if body.get("reset") is True:
                settings.reset()
            else:
                settings.update(body)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except OSError:
            log.exception("Could not save the Home Assistant broker settings")
            return web.json_response({"error": "could not save the settings (is the data folder writable?)"},
                                     status=500)
        log.info("panel: Home Assistant broker settings changed (%s)", "reset" if body.get("reset") else "saved")
    return web.json_response({"settings": settings.view()})
