"""Petlibro proxy mode: the real cloud, on the device's behalf (ADR-0013 decision 3, LPW-13).

Off by default and configured **only from the panel** (no add-on option, no CLI flag), like PetKit's proxy mode.
With it on, LocalPaw opens one MQTT connection per enrolled device to Petlibro's broker, using the device's own
client id and the credentials LocalPaw learned from it, because the device itself stays blocked from the internet.

Two modes:

- **observe**: the device's messages are mirrored to the cloud so the cloud answers as it normally would, and what
  the cloud sends back is *recorded and screened but never delivered*. LocalPaw's own service keeps answering the
  device. This is how the gaps in `docs/protocols/petlibro.md` get closed from evidence.
- **relay**: observe, plus a **short allowlist** of what the cloud may say to the device. Only a fountain's pump,
  light and flow-mode writes and the state request pass, each value range-checked, and what the device receives is
  rebuilt from allowlisted keys, never the cloud's own bytes. Feeders receive nothing, so no cloud message can
  dispense food. Everything else is recorded as not delivered, with the reason; LocalPaw's service still answers the
  device's time requests and acknowledgements itself.

Rules that hold in every mode, and that a test pins:

- Nothing here ever gives the device an upstream credential, server address or firmware. Screening is keyed on
  **content**, not on topic, so a hostile field is caught on a channel nobody expected it on.
- An unreachable, slow or refusing upstream changes nothing for the device: the local answer is the only answer.
- The upstream address must resolve to a public address. A DNS rule that points the real name at LocalPaw would
  make this connect to itself; that is refused with a plain message instead of looping.
- Only **blocked** rules are persisted. Everything else is kept in memory, bounded.
"""
from __future__ import annotations

import asyncio
import collections
import ipaddress
import json
import logging
import os
import re
import socket
import time
from dataclasses import dataclass, field
from typing import Any

from localpaw.manufacturers.petlibro import dockstream, protocol
from localpaw.utils.jsonio import atomic_write_json, read_json

log = logging.getLogger(__name__)

MODES = ("off", "observe", "relay")
BUILT_MODES = ("off", "observe", "relay")
DEFAULT_HOST = "mqtt.us.petlibro.com"
DEFAULT_PORT = 1883
LEARNED_MAX = 200
BLOCKED_MAX = 100
QUEUE_MAX = 200
BODY_MAX = 1200
RECONNECT_MIN, RECONNECT_MAX = 5.0, 300.0
CONNECT_TIMEOUT = 10.0

_HOST_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")

# ---- screening ----------------------------------------------------------------------------------------------

#: Words in a key (split on case and punctuation) that name an address, a credential or firmware.
_SECRET_WORDS = frozenset({
    "host", "hostname", "server", "servers", "addr", "address", "ip", "url", "uri", "domain", "mqtt", "broker",
    "dns", "gateway", "user", "username", "pass", "password", "pwd", "token", "secret", "key", "auth", "ssid",
    "psk", "firmware", "fw", "upgrade", "ota",
})
_WORD_RE = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+")
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
#: A dotted name whose last label is a word, so a version like `1.2.3` is not taken for a host.
_HOSTNAME_RE = re.compile(r"^(?=.{4,253}$)([A-Za-z0-9-]{1,63}\.)+[A-Za-z]{2,24}$")


def _key_words(key: str) -> set[str]:
    return {w.lower() for w in _WORD_RE.findall(str(key))}


def _looks_like_address(value: str) -> bool:
    text = value.strip()
    return "://" in text or bool(_IPV4_RE.search(text)) or bool(_HOSTNAME_RE.match(text))


@dataclass
class Verdict:
    """What screening found in one cloud message. `allowed` is True only when nothing had to be touched."""

    channel: str
    cmd: str
    rules: list[str] = field(default_factory=list)
    cleaned: Any = None

    @property
    def allowed(self) -> bool:
        return not self.rules


def _clean(node: Any, rules: list[str]) -> Any:
    if isinstance(node, dict):
        out: dict[str, Any] = {}
        for key, value in node.items():
            if _key_words(key) & _SECRET_WORDS:
                rules.append("field:" + "_".join(sorted(_key_words(key) & _SECRET_WORDS)))
                continue
            out[key] = _clean(value, rules)
        return out
    if isinstance(node, list):
        kept = []
        for item in node[:50]:
            if isinstance(item, str) and _looks_like_address(item):
                rules.append("value:address")
                continue
            kept.append(_clean(item, rules))
        return kept
    if isinstance(node, str) and _looks_like_address(node):
        rules.append("value:address")
        return None
    return node


def screen(channel: str, msg: Any) -> Verdict:
    """Decide whether one message from the cloud could ever be passed to a device, and say why not.

    The channel `ota` is never passed. Any field named for an address, a credential or firmware, and any value
    that looks like an address, is removed from `cleaned` and named in `rules`. The message is `allowed` only
    when nothing was removed; a later slice decides what a relay does with a cleaned one.
    """
    cmd = str(msg.get("cmd") or "") if isinstance(msg, dict) else ""
    verdict = Verdict(channel=channel, cmd=cmd)
    if channel == "ota":
        verdict.rules.append("channel:ota")
    verdict.cleaned = _clean(msg, verdict.rules)
    verdict.rules = sorted(set(verdict.rules))
    return verdict


# ---- what relay may deliver ---------------------------------------------------------------------------------------

#: Keys every message carries. Everything else a relayed message holds must be on the allowlist for its command.
_ENVELOPE = ("cmd", "ts", "msgId", "linkId", "code")
RELAY_RATE_PER_MINUTE = 12
_SEEN_IDS = 64


def _bit(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value in (0, 1)


def _minutes(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 1440


#: The fountain attributes the cloud may set, and what each accepts. These are the same ones LocalPaw's own controls
#: write (`dockstream.py`); the light schedule, the filter and anything unknown are deliberately not here.
_FOUNTAIN_ATTRS: dict[str, Any] = {
    "waterStopSwitch": _bit, "lightSwitch": _bit, "useWaterType": _bit,
    "useWaterDuration": _minutes, "useWaterInterval": _minutes,
}


def relay_decision(model: str, channel: str, msg: Any, verdict: Verdict) -> tuple[dict[str, Any] | None, str, bool]:
    """May this cloud message reach a device? Returns `(rebuilt message or None, why not, persist the refusal)`.

    A message is built only from allowlisted keys, so nothing the cloud adds can ride along. A feeder never gets
    one, because every feeder command either dispenses or schedules dispensing.
    """
    if model not in protocol.FOUNTAIN_MODELS:
        return None, "only fountains receive relayed commands; a feeder never does", True
    if not isinstance(msg, dict) or not verdict.allowed:
        return None, "screening would have removed something from it", False
    if channel != "service":
        return None, "the local service answers this channel itself", False
    cmd = verdict.cmd
    if cmd not in ("ATTR_GET_SERVICE", "ATTR_SET_SERVICE"):
        return None, "this command is not on the relay allowlist", True
    attrs = {k: v for k, v in msg.items() if k not in _ENVELOPE}
    if cmd == "ATTR_SET_SERVICE":
        if not attrs:
            return None, "a write with nothing to write", False
        for key, value in attrs.items():
            check = _FOUNTAIN_ATTRS.get(key)
            if check is None:
                return None, f"attribute {key!r} is not on the relay allowlist", True
            smart = key == "useWaterType" and value == 2 and model in dockstream.SMART_MODELS
            if not smart and not check(value):
                return None, f"the value for {key!r} is not one this fountain accepts", False
    elif attrs:
        return None, "a state request carries nothing else", False
    out = {k: msg[k] for k in _ENVELOPE if k in msg}
    out.update(attrs)
    return out, "", False


# ---- settings, the learned log and the persisted blocked rules ---------------------------------------------------

class ProxySettings:
    """`{mode, host, port}`, persisted. Panel-only: nothing else writes it."""

    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self._path = str(path) if path else None
        self.mode = "off"
        self.host = DEFAULT_HOST
        self.port = DEFAULT_PORT
        raw = read_json(self._path, {}) if self._path else {}
        if isinstance(raw, dict):
            if raw.get("mode") in BUILT_MODES:
                self.mode = raw["mode"]
            if isinstance(raw.get("host"), str) and _HOST_RE.match(raw["host"]):
                self.host = raw["host"]
            if isinstance(raw.get("port"), int) and not isinstance(raw["port"], bool) and 0 < raw["port"] < 65536:
                self.port = raw["port"]

    def update(self, mode: Any = None, host: Any = None, port: Any = None) -> None:
        """Validate everything first, then apply, so a bad request changes nothing."""
        new_mode, new_host, new_port = self.mode, self.host, self.port
        if mode is not None:
            if mode not in MODES:
                raise ValueError("mode must be off, observe or relay")
            new_mode = mode
        if host is not None:
            if not isinstance(host, str) or not _HOST_RE.match(host.strip()):
                raise ValueError("that is not a host name")
            new_host = host.strip()
        if port is not None:
            if isinstance(port, bool) or not isinstance(port, int) or not 0 < port < 65536:
                raise ValueError("port must be a number from 1 to 65535")
            new_port = port
        self.mode, self.host, self.port = new_mode, new_host, new_port
        if self._path:
            os.makedirs(os.path.dirname(self._path) or ".", exist_ok=True)
            atomic_write_json(self._path, {"mode": self.mode, "host": self.host, "port": self.port})

    def view(self) -> dict[str, Any]:
        return {"mode": self.mode, "host": self.host, "port": self.port}


class Blocked:
    """Blocked rules only, counted by `(rule, channel, cmd)`; this is the one thing proxy mode writes to disk."""

    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self._path = str(path) if path else None
        self._rows: dict[tuple[str, str, str], dict[str, Any]] = {}
        raw = read_json(self._path, []) if self._path else []
        for row in raw if isinstance(raw, list) else []:
            if isinstance(row, dict) and all(isinstance(row.get(k), str) for k in ("rule", "channel", "cmd")):
                self._rows[(row["rule"], row["channel"], row["cmd"])] = row

    def add(self, rule: str, channel: str, cmd: str, now: float) -> None:
        key = (rule, channel, cmd)
        row = self._rows.get(key)
        if row is None:
            if len(self._rows) >= BLOCKED_MAX:
                return
            row = {"rule": rule, "channel": channel, "cmd": cmd, "first_seen": now, "count": 0}
            self._rows[key] = row
        row["last_seen"] = now
        row["count"] = int(row.get("count", 0)) + 1

    def save(self) -> None:
        if self._path:
            os.makedirs(os.path.dirname(self._path) or ".", exist_ok=True)
            atomic_write_json(self._path, list(self._rows.values()))

    def rows(self) -> list[dict[str, Any]]:
        return sorted(self._rows.values(), key=lambda r: -float(r.get("last_seen", 0)))


# ---- one device's upstream session -------------------------------------------------------------------------------

@dataclass
class _Session:
    serial: str
    task: asyncio.Task[None] | None = None
    queue: asyncio.Queue[tuple[str, bytes]] = field(default_factory=lambda: asyncio.Queue(QUEUE_MAX))
    connected: bool = False
    last_error: str = ""
    since: float = 0.0
    sent: int = 0
    received: int = 0


class UpstreamRelay:
    """Owns every device's upstream session, the settings, the learned log and the blocked rules."""

    def __init__(self, data_dir: str, policy: Any, *, clock: Any = time.time, client_factory: Any = None,
                 allow_private: bool = False) -> None:
        self.settings = ProxySettings(f"{data_dir}/petlibro_proxy.json")
        self.blocked = Blocked(f"{data_dir}/petlibro_proxy_blocked.json")
        self._policy = policy
        self._clock = clock
        #: Tests inject a client; production builds an aiomqtt one. `allow_private` is for tests only.
        self._client_factory = client_factory
        self._allow_private = allow_private
        self.sessions: dict[str, _Session] = {}
        #: Publishes `(topic, body)` to a device through LocalPaw's own broker. Set by the runtime.
        self.deliver: Any = None
        self._seen: dict[str, collections.deque[str]] = {}
        self._delivered_at: dict[str, collections.deque[float]] = {}
        self.learned: collections.deque[dict[str, Any]] = collections.deque(maxlen=LEARNED_MAX)

    # ---- the device's side ------------------------------------------------------------------------------------
    def mirror(self, topic: str, payload: bytes) -> None:
        """Queue one device message for the cloud. Never blocks and never raises: the local answer is what counts."""
        try:
            if self.settings.mode == "off":
                return
            ref = protocol.parse_topic(topic)
            if ref is None or ref.direction != protocol.POST:
                return
            session = self.sessions.get(ref.serial)
            if session is None:
                return
            if session.queue.full():
                session.queue.get_nowait()  # the oldest is the least useful
            session.queue.put_nowait((topic, bytes(payload)))
        except Exception:  # noqa: BLE001 - mirroring must never disturb the local service
            log.debug("Petlibro proxy could not queue a message", exc_info=True)

    # ---- the cloud's side -----------------------------------------------------------------------------------------
    def record(self, serial: str, topic: str, payload: bytes, delivered: bool = False, why: str = "") -> Verdict | None:
        """Screen and remember one message the cloud sent. This never delivers anything by itself."""
        ref = protocol.parse_topic(topic)
        msg = protocol.decode(payload)
        if ref is None or ref.serial != serial or ref.direction != protocol.SUB or msg is None:
            return None
        verdict = screen(ref.channel, msg)
        now = self._clock()
        body = json.dumps(protocol.redact(verdict.cleaned), separators=(",", ":"))[:BODY_MAX]
        self.learned.appendleft({"ts": now, "serial": serial, "channel": ref.channel, "cmd": verdict.cmd,
                                 "allowed": verdict.allowed, "rules": verdict.rules, "body": body,
                                 "delivered": delivered, "why": why})
        if verdict.rules:
            for rule in verdict.rules:
                self.blocked.add(rule, ref.channel, verdict.cmd, now)
            self.blocked.save()
        return verdict

    async def handle_cloud(self, serial: str, topic: str, payload: bytes) -> None:
        """One message from the cloud: record it, and in relay mode pass it on only if the allowlist says so."""
        ref = protocol.parse_topic(topic)
        msg = protocol.decode(payload)
        if ref is None or ref.serial != serial or ref.direction != protocol.SUB or msg is None:
            return
        verdict = screen(ref.channel, msg)
        if self.settings.mode != "relay":
            self.record(serial, topic, payload, False, "observe mode delivers nothing")
            return
        out, why, persist = relay_decision(ref.model, ref.channel, msg, verdict)
        if out is not None:
            why = self._throttle(serial, str(out.get("msgId") or ""))
        if out is not None and not why:
            try:
                if self.deliver is None:
                    raise RuntimeError("the local broker is not connected")
                await self.deliver(topic, json.dumps(out, separators=(",", ":")).encode())
                log.info("Petlibro proxy: relayed %s (%s) to %s", verdict.cmd,
                         ", ".join(sorted(k for k in out if k not in _ENVELOPE)) or "no attributes", serial)
                self.record(serial, topic, payload, True, "")
                return
            except Exception as exc:  # noqa: BLE001 - a failed delivery is recorded, never raised into the session
                why = f"could not publish to the device ({exc.__class__.__name__})"
        entry = self.record(serial, topic, payload, False, why)
        if persist and entry is not None:
            self.blocked.add("relay:" + ("feeder" if "feeder" in why else "not-allowed"), ref.channel, verdict.cmd,
                             self._clock())
            self.blocked.save()

    def _throttle(self, serial: str, msg_id: str) -> str:
        """'' to go ahead, or why not: at-most-once per message id, and a ceiling per minute."""
        seen = self._seen.setdefault(serial, collections.deque(maxlen=_SEEN_IDS))
        if msg_id and msg_id in seen:
            return "the same message id was already relayed (never delivered twice)"
        now = self._clock()
        times = self._delivered_at.setdefault(serial, collections.deque())
        while times and now - times[0] > 60:
            times.popleft()
        if len(times) >= RELAY_RATE_PER_MINUTE:
            return "more than %d relayed messages in a minute" % RELAY_RATE_PER_MINUTE
        times.append(now)
        if msg_id:
            seen.append(msg_id)
        return ""

    # ---- sessions ----------------------------------------------------------------------------------------------------
    async def reconcile(self) -> None:
        """Make the sessions match the settings and the enrolled devices. Safe to call as often as wanted."""
        wanted = set(self._policy.enrolled()) if self.settings.mode != "off" else set()
        for serial in list(self.sessions):
            if serial not in wanted:
                await self._stop(serial)
        for serial in wanted:
            session = self.sessions.get(serial)
            if session is None or session.task is None or session.task.done():
                session = self.sessions[serial] = session or _Session(serial)
                session.task = asyncio.create_task(self._run(session), name=f"petlibro-upstream-{serial[-4:]}")

    async def _stop(self, serial: str) -> None:
        session = self.sessions.pop(serial, None)
        if session and session.task:
            session.task.cancel()
            await asyncio.gather(session.task, return_exceptions=True)

    async def supervise(self) -> None:
        """Runs for the life of the runtime: keeps the sessions in step, and ends them all when cancelled."""
        try:
            while True:
                await self.reconcile()
                await asyncio.sleep(10)
        finally:
            for serial in list(self.sessions):
                await self._stop(serial)

    async def _resolve_ok(self, host: str, port: int) -> str:
        """'' when `host` resolves only to public addresses, otherwise the plain reason it must not be used."""
        if self._allow_private:
            return ""
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError as exc:
            return f"the name could not be resolved ({exc.__class__.__name__})"
        for info in infos:
            addr = ipaddress.ip_address(info[4][0])
            if (addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_unspecified
                    or addr.is_multicast or addr.is_reserved):
                return ("the name resolves to a private address, probably the DNS rule that points the device "
                        "at LocalPaw; the upstream must be the real, public one")
        return ""

    def _make_client(self, session: _Session, host: str, port: int, username: str, password: str) -> Any:
        if self._client_factory is not None:
            return self._client_factory(session.serial, host, port, username, password)
        import aiomqtt  # noqa: PLC0415 - only needed when proxy mode is on
        return aiomqtt.Client(host, port, identifier=session.serial, username=username, password=password,
                              timeout=CONNECT_TIMEOUT)

    async def _run(self, session: _Session) -> None:
        delay = RECONNECT_MIN
        while True:
            host, port = self.settings.host, self.settings.port
            creds = self._policy.credentials(session.serial)
            try:
                if creds is None:
                    raise RuntimeError("no learned credentials for this device")
                if why := await self._resolve_ok(host, port):
                    raise RuntimeError(why)
                model = protocol.model_for_serial(session.serial) or ""
                async with self._make_client(session, host, port, *creds) as client:
                    await client.subscribe(f"dl/{model}/{session.serial}/device/+/{protocol.SUB}")
                    session.connected, session.last_error, session.since = True, "", self._clock()
                    delay = RECONNECT_MIN
                    log.info("Petlibro proxy: %s is connected upstream (%s)", session.serial, self.settings.mode)
                    sender = asyncio.create_task(self._send(session, client))
                    try:
                        async for message in client.messages:
                            session.received += 1
                            await self.handle_cloud(session.serial, str(message.topic), bytes(message.payload or b""))
                    finally:
                        sender.cancel()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - an upstream that fails must never reach the device
                # Never put the exception text in a place a credential could be: only its class and our own wording.
                session.last_error = str(exc) if isinstance(exc, RuntimeError) else f"{exc.__class__.__name__}"
            finally:
                session.connected = False
            await asyncio.sleep(delay)
            delay = min(delay * 2, RECONNECT_MAX)

    async def _send(self, session: _Session, client: Any) -> None:
        while True:
            topic, payload = await session.queue.get()
            try:
                await asyncio.wait_for(client.publish(topic, payload), timeout=CONNECT_TIMEOUT)
                session.sent += 1
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - dropped, not retried; the next message goes out on its own
                log.debug("Petlibro proxy could not send a message upstream", exc_info=True)

    # ---- what the panel may know -------------------------------------------------------------------------------------
    def view(self) -> dict[str, Any]:
        return {
            **self.settings.view(),
            "built_modes": list(BUILT_MODES),
            "sessions": [{"serial": s.serial, "connected": s.connected, "error": s.last_error,
                          "since": s.since or None, "sent": s.sent, "received": s.received}
                         for s in self.sessions.values()],
            "blocked": self.blocked.rows(),
            "learned": list(self.learned),
        }
