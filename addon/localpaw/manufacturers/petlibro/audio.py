"""Custom feed sounds for a Petlibro feeder (LPW-218).

A feeder plays a sound when it dispenses; its `audioUrl` setting names a file it fetches itself over plain HTTP.
So the owner uploads a clip here, it is converted once to what the feeder plays, and the device API (port 80,
plain HTTP, already published for the devices) serves it at `/petlibro-audio/<name>.aac`. LocalPaw never reaches
out for the file and the feeder never reaches anywhere else.

The upload flow follows Petlibro Local's (MIT, see THIRD_PARTY.md): a name of lowercase letters, digits, `_` and
`-` (1 to 40), a size cap, a refusal of playlist-style files, and ffmpeg to AAC in an ADTS container at 44100 Hz
stereo (the rate Petlibro's own `come_to_eat.aac` uses; other rates play back too fast).

The URL is a setting that is sent to the device and shown to its owner, never logged.
"""
from __future__ import annotations

import asyncio
import os
import re
import tempfile
from typing import Any
from urllib.parse import urlparse

from localpaw.media.transcode import have_ffmpeg, run_ffmpeg
from localpaw.utils.paths import UnsafePathError, safe_join

#: Under `data_dir`; the device API serves only this directory.
DIRNAME = "petlibro_audio"
#: The route on the device API, with the file's name after it.
ROUTE = "/petlibro-audio"
EXTENSION = ".aac"
NAME_RE = re.compile(r"^[a-z0-9_-]{1,40}$")
#: An upload larger than this is refused before ffmpeg sees it (under the panel's own 16 MB body limit; Petlibro Local allows 25).
MAX_BYTES = 15 * 1024 * 1024
#: Playlist and manifest heads ffmpeg would follow to other files or hosts (what `-protocol_whitelist file` also
#: guards): refused outright rather than converted.
_PLAYLIST_HEADS = (b"#extm3u", b"ffconcat", b"<?xml", b"<mpd", b"[playlist]")
CONVERT_TIMEOUT = 120.0


class AudioError(ValueError):
    """The upload cannot be used; the message is shown to the owner."""


def valid_name(name: Any) -> bool:
    return isinstance(name, str) and NAME_RE.match(name) is not None


def directory(data_dir: str) -> str:
    return os.path.join(data_dir, DIRNAME)


def file_path(data_dir: str, name: str) -> str:
    """Where `name` lives. Raises `AudioError` for a name that is not one of ours, so nothing outside the directory
    is ever reachable through here."""
    if not valid_name(name):
        raise AudioError("a sound's name is lowercase letters, digits, - and _ (up to 40)")
    try:
        return safe_join(directory(data_dir), name + EXTENSION)
    except UnsafePathError as exc:
        raise AudioError("not a usable sound name") from exc


def base_of(api_url: str) -> str:
    """`http://host[:port]` from the device API's address (`http://host/6/`), or "" when there is none.

    Always plain `http`: a feeder fetches this itself and does not take a certificate it cannot verify."""
    parts = urlparse(api_url or "")
    if not parts.hostname:
        return ""
    port = f":{parts.port}" if parts.port and parts.port != 80 else ""
    host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
    return f"http://{host}{port}"


def url_for(base: str, name: str) -> str:
    """The address a feeder is told to fetch."""
    if not base or not valid_name(name):
        raise AudioError("no address to serve sounds from: set the device API address (api_url)")
    return f"{base}{ROUTE}/{name}{EXTENSION}"


def name_of(url: str) -> str:
    """The sound a feeder's `audioUrl` names, when it is one of ours; "" otherwise (its own sounds, or none)."""
    path = urlparse(url or "").path
    if not path.startswith(ROUTE + "/") or not path.endswith(EXTENSION):
        return ""
    name = path[len(ROUTE) + 1:-len(EXTENSION)]
    return name if valid_name(name) else ""


def listing(data_dir: str) -> list[dict[str, Any]]:
    """The stored sounds: `[{name, bytes}]`, by name."""
    try:
        entries = sorted(os.listdir(directory(data_dir)))
    except OSError:
        return []
    out = []
    for entry in entries:
        name = entry[:-len(EXTENSION)] if entry.endswith(EXTENSION) else ""
        if not valid_name(name):
            continue
        try:
            out.append({"name": name, "bytes": os.path.getsize(os.path.join(directory(data_dir), entry))})
        except OSError:
            continue
    return out


def delete(data_dir: str, name: str) -> bool:
    path = file_path(data_dir, name)
    try:
        os.remove(path)
    except FileNotFoundError:
        return False
    return True


async def save(data_dir: str, name: str, data: bytes) -> dict[str, Any]:
    """Convert an upload to what the feeder plays and store it as `name`. Raises `AudioError` with the reason."""
    target = file_path(data_dir, name)
    if not data:
        raise AudioError("the file is empty")
    if len(data) > MAX_BYTES:
        raise AudioError(f"the file is over {MAX_BYTES // (1024 * 1024)} MB")
    if data[:64].lstrip().lower().startswith(_PLAYLIST_HEADS):
        raise AudioError("a playlist is not a sound; upload the audio file itself")
    if not have_ffmpeg():
        raise AudioError("ffmpeg is not installed here, so the sound cannot be converted")
    os.makedirs(directory(data_dir), exist_ok=True)
    # Both files are in a private temp directory inside ours (so the final rename stays on one filesystem), and
    # nothing the upload names can be read or replaced.
    with tempfile.TemporaryDirectory(prefix="lpw-audio-", dir=directory(data_dir)) as tmp:
        source = os.path.join(tmp, "in")
        converted = os.path.join(tmp, "out.aac")
        await asyncio.to_thread(_write, source, data)
        code, _out, _err = await run_ffmpeg(
            ["ffmpeg", "-y", "-protocol_whitelist", "file", "-i", source, "-vn", "-acodec", "aac", "-b:a", "96k",
             "-ar", "44100", "-ac", "2", "-f", "adts", converted],
            timeout=CONVERT_TIMEOUT, what="a feeder sound")
        if code != 0 or not os.path.isfile(converted) or os.path.getsize(converted) == 0:
            raise AudioError("ffmpeg could not read that as audio")
        await asyncio.to_thread(os.replace, converted, target)
    return {"name": name, "bytes": os.path.getsize(target)}


def _write(path: str, data: bytes) -> None:
    with open(path, "wb") as handle:
        handle.write(data)
