"""GET/PUT the household's display preferences (ADR-0017, LPW-155).

Display only: nothing here is ever sent to a device, and no entity key, unique id or published value changes.
One small file, `{data_dir}/preferences.json`, written atomically like every other state file.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from aiohttp import web

from localpaw.utils.jsonio import atomic_write_json, read_json
from localpaw.web.api._common import _json_body

log = logging.getLogger(__name__)

# What each preference may be. `auto` is the default everywhere: the panel works out what it means for the
# browser it is open in (and, once checked on a real instance, for Home Assistant).
ALLOWED: dict[str, tuple[str, ...]] = {
    "units": ("auto", "metric", "imperial"),
    "time_format": ("auto", "12", "24"),
    "language": ("auto", "en"),
}
DEFAULTS: dict[str, str] = {k: "auto" for k in ALLOWED}


def _path(request: web.Request) -> str:
    return os.path.join(request.app["cfg"].get("data_dir", "/data"), "preferences.json")


def load_preferences(path: str) -> dict[str, str]:
    """The stored preferences, with a default for anything missing or no longer allowed."""
    raw = read_json(path, {})
    out = dict(DEFAULTS)
    if isinstance(raw, dict):
        for key, allowed in ALLOWED.items():
            if raw.get(key) in allowed:
                out[key] = raw[key]
    return out


async def api_preferences(request: web.Request) -> web.Response:
    """GET the preferences; PUT a partial update.

    A value outside the allowed set is refused with 400 and nothing is written, not coerced.
    """
    path = _path(request)
    current = load_preferences(path)
    if request.method == "GET":
        return web.json_response({"preferences": current, "allowed": {k: list(v) for k, v in ALLOWED.items()}})

    body: dict[str, Any] = await _json_body(request)
    for key, value in body.items():
        if key not in ALLOWED:
            return web.json_response({"error": f"unknown preference: {key}"}, status=400)
        if value not in ALLOWED[key]:
            return web.json_response(
                {"error": f"{key} must be one of {', '.join(ALLOWED[key])}"}, status=400)
    current.update(body)
    try:
        atomic_write_json(path, current)
    except OSError:
        log.exception("could not write %s", path)
        return web.json_response({"error": "could not save the preferences"}, status=500)
    return web.json_response({"ok": True, "preferences": current})
