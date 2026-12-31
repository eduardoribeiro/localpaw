"""Petlibro's MQTT messages: topics, models, the envelope and the time answer.

Everything is `reported` (docs/protocols/petlibro.md): written from the reference project's published notes,
not yet seen on a device here. Device input never raises: a topic or payload that is not what it should be
comes back as None.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, tzinfo
from typing import Any

#: Serial prefix -> the MQTT model code. The model in a topic is this code, not the one printed on the box.
MODELS: dict[str, str] = {
    "WF01": "PLWF106", "WF03": "PLWF106",      # Dockstream 2 (WF01 units are sometimes labelled PLWF105)
    "WF04": "PLWF116",                          # Dockstream 2 Cordless
    "WF02": "PLWF305",                          # Dockstream RFID fountain
    "AF06": "PLAF301",                          # One RFID feeder
    "AF01": "PLAF103",                          # Granary feeder
    "AF05": "PLAF109",                          # Polar wet-food feeder
    "AF03": "PLAF203",                          # Granary camera feeder (no video)
    "AF04": "PLAF108",                          # Air feeder (beta)
}
#: Models a serial prefix may ALSO speak on the wire. A `WF01` unit is sold as the 2.5 L Dockstream (PLWF105) and has been
#: seen under both codes (Petlibro Local keeps the model a device actually reported, `wire_model`), so a topic naming
#: either belongs to it. The list is fixed and short: a topic is still limited to the client's own serial.
ALSO_SPEAKS: dict[str, tuple[str, ...]] = {"WF01": ("PLWF105",)}
FOUNTAIN_MODELS = frozenset({"PLWF106", "PLWF116", "PLWF305", "PLWF105"})
#: The Luma litter box (early beta, LPW-219). Nobody has published its serial prefix, so the OWNER says which of their
#: devices is one when they enrol it (`register_model`); the topic model is `PLLB001` either way.
LITTERBOX_MODELS = frozenset({"PLLB001"})
#: Models an enrolment may be told about (a serial whose prefix says nothing).
PICKABLE_MODELS = LITTERBOX_MODELS
#: serial -> model, for the enrolled devices whose prefix says nothing. Filled from the policy at start and at enrolment.
_PICKED: dict[str, str] = {}
FEEDER_MODELS = frozenset({"PLAF301", "PLAF103", "PLAF109", "PLAF203", "PLAF108"})

CHANNELS = frozenset({"heart", "event", "service", "ntp", "config", "system", "ota"})
#: `post` is the device speaking, `sub` is the server speaking.
POST, SUB = "post", "sub"

MAX_PAYLOAD = 64 * 1024


class Refused(ValueError):
    """A write that must not be sent, with the reason in words (any family's builders raise it)."""


def register_model(serial: str, model: str) -> None:
    """Say that `serial` is a `model` the prefix cannot tell (only a `PICKABLE_MODELS` one: nothing else may be claimed)."""
    if model not in PICKABLE_MODELS:
        raise ValueError("that model cannot be chosen by hand")
    _PICKED[(serial or "").strip()] = model


def forget_model(serial: str) -> None:
    _PICKED.pop((serial or "").strip(), None)


def model_for_serial(serial: str) -> str | None:
    """The MQTT model for a serial number: the one its owner chose at enrolment, else from its four-character
    prefix; None if unknown."""
    return _PICKED.get((serial or "").strip()) or MODELS.get((serial or "").strip().upper()[:4])


def models_for_serial(serial: str) -> tuple[str, ...]:
    """Every model code a serial's topics may carry: the one `model_for_serial` gives, then any it also speaks."""
    prefix = (serial or "").strip().upper()[:4]
    primary = model_for_serial(serial)
    return () if primary is None else (primary, *(ALSO_SPEAKS.get(prefix, ()) if primary == MODELS.get(prefix) else ()))


@dataclass(frozen=True)
class TopicRef:
    model: str
    serial: str
    channel: str
    direction: str  # POST or SUB


def topic(model: str, serial: str, channel: str, direction: str) -> str:
    return f"dl/{model}/{serial}/device/{channel}/{direction}"


def parse_topic(value: str) -> TopicRef | None:
    """`dl/<model>/<serial>/device/<channel>/<post|sub>` as a `TopicRef`, else None."""
    parts = (value or "").split("/")
    if len(parts) != 6 or parts[0] != "dl" or parts[3] != "device":
        return None
    _, model, serial, _, channel, direction = parts
    if not model or not serial or channel not in CHANNELS or direction not in (POST, SUB):
        return None
    return TopicRef(model, serial, channel, direction)


def decode(payload: bytes | str) -> dict[str, Any] | None:
    """A message as a dict, or None if it is not a JSON object (or is absurdly large)."""
    try:
        raw = payload if isinstance(payload, (bytes, bytearray)) else str(payload).encode()
        if len(raw) > MAX_PAYLOAD:
            return None
        data = json.loads(bytes(raw))
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def message(cmd: str, *, msg_id: str | None = None, ts: int | None = None, **fields: Any) -> bytes:
    """One server-to-device message: `cmd`, our clock, the `msgId` being answered (if any), the fields."""
    body: dict[str, Any] = {"cmd": cmd, "ts": int(time.time() * 1000) if ts is None else ts}
    if msg_id is not None:
        body["msgId"] = msg_id
    body.update(fields)
    return json.dumps(body, separators=(",", ":")).encode()


_SECRET_KEY = ("ssid", "pwd", "pass", "token", "secret", "key", "auth", "url", "mac", "bucket", "camera", "p2p", "credential",
                "member")  # `memberId` in BINDING is the owner's Petlibro account number


def redact(msg: Any) -> Any:
    """`msg` with every value whose key names something private (a network name, a credential, an address)
    replaced, so raw traffic can be logged without leaking them. Nested objects and lists are walked."""
    if isinstance(msg, dict):
        return {k: ("***" if any(w in str(k).lower() for w in _SECRET_KEY) else redact(v)) for k, v in msg.items()}
    if isinstance(msg, list):
        return [redact(v) for v in msg[:50]]
    return msg


def is_cloud_echo(msg: dict[str, Any]) -> bool:
    """A message carrying `linkId` came from the cloud's side. Echoing one made a Polar repeat a command
    for ever, so anything with it is never answered."""
    return "linkId" in msg


# ---- the time answer -------------------------------------------------------------------------------------

def _offset(tz: tzinfo, ts_ms: int) -> int:
    moment = datetime.fromtimestamp(ts_ms / 1000, tz)
    return int((moment.utcoffset() or timedelta(0)).total_seconds())


def dst_transitions(tz: tzinfo, after_ms: int, count: int = 2) -> list[tuple[int, int]]:
    """The next `count` changes of `tz`'s UTC offset after `after_ms`, as `(ts_ms, new_offset_seconds)`.

    Found by stepping six hours at a time for up to three years and bisecting each change to the minute,
    so it needs no table of rules and works for any `tzinfo`. A zone with no change returns fewer.
    """
    out: list[tuple[int, int]] = []
    step = 6 * 3600 * 1000
    t, cur = after_ms, _offset(tz, after_ms)
    end = after_ms + 3 * 366 * 24 * 3600 * 1000
    while t < end and len(out) < count:
        nxt = t + step
        off = _offset(tz, nxt)
        if off != cur:
            lo, hi = t, nxt
            while hi - lo > 60_000:
                mid = (lo + hi) // 2
                if _offset(tz, mid) == cur:
                    lo = mid
                else:
                    hi = mid
            out.append((hi // 60_000 * 60_000, off))
            cur = off
        t = nxt
    return out


def ntp_answer(tz: tzinfo, now_ms: int | None = None, msg_id: str | None = None) -> bytes:
    """The reply to a device's `NTP` request on `ntp/sub` (`reported`).

    The time, the zone in whole hours and in seconds, and the next two offset changes. `timezone` is the
    offset **truncated toward zero** to whole hours (+5:45 gives 5, -3:30 gives -3); how the real cloud
    rounds a half-hour zone is not known (`inferred`), and the seconds field carries the exact value. The
    answer follows whatever tz database the process has, so the zone passed in must come from the user's
    setting (Home Assistant's, or an option), never from a container that defaults to UTC. The real cloud sends
    the full set; for a zone with fewer than two changes the missing ones repeat the current offset with a
    transition time of 0, which changes nothing for the device (the exact value the cloud sends there is not
    known, `inferred`). `calibrationTag` stays false, as the cloud sends it to a Polar.
    """
    now = int(time.time() * 1000) if now_ms is None else now_ms
    cur = _offset(tz, now)
    nxt = dst_transitions(tz, now)
    first = nxt[0] if len(nxt) > 0 else (0, cur)
    second = nxt[1] if len(nxt) > 1 else (0, first[1] if nxt else cur)
    return message(
        "NTP", ts=now, msg_id=msg_id, code=0, calibrationTag=False,
        timezone=int(cur / 3600), timezoneOffsetSeconds=cur,
        nextDSTOffsetSeconds=first[1], nextDSTTransitionTs=first[0],
        secondNextDSTOffsetSeconds=second[1], secondNextDSTTransitionTs=second[0])


def ack(cmd: str, request: dict[str, Any], **fields: Any) -> bytes:
    """Acknowledge a device event: the same `cmd` and `msgId`, `code` 0, and any fields it must be repeated
    with (`execStep` for a feeder's output events)."""
    return message(cmd, msg_id=request.get("msgId"), code=0, **fields)


def attr_get(msg_id: str) -> bytes:
    """Ask a device for its attributes (`ATTR_GET_SERVICE`)."""
    return message("ATTR_GET_SERVICE", msg_id=msg_id)
