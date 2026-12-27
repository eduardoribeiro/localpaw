"""Serve a custom Petlibro feed sound to the feeder that was told to fetch it (LPW-218).

The device API is the one plain-HTTP listener a feeder can reach, and a feeder fetches its `audioUrl` itself. Only
`{data_dir}/petlibro_audio/<name>.aac` is ever served, and the name is checked the way an upload's is, so nothing
else under `data_dir` is reachable from a socket anyone on the network can open.
"""
from __future__ import annotations

import logging
import os

from aiohttp import web

from localpaw.manufacturers.petlibro import audio

log = logging.getLogger(__name__)


async def handle_petlibro_audio(request: web.Request) -> web.Response:
    filename = request.match_info["filename"]
    name = filename[:-len(audio.EXTENSION)] if filename.endswith(audio.EXTENSION) else ""
    try:
        path = audio.file_path(request.app["config"].get("data_dir", "/data"), name)
    except audio.AudioError:
        return web.Response(status=400, text="bad filename")
    if not os.path.isfile(path):
        return web.Response(status=404, text="not found")
    # The only evidence a feeder asked for its sound; the name is ours, the address is not logged.
    log.info("Petlibro sound %s fetched", name)
    return web.FileResponse(path, headers={"Content-Type": "audio/aac"})
