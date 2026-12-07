"""The cloud's part, played locally: answer a device and keep what it reports (ADR-0013).

`Service.handle` is pure: it takes a device's message and returns the replies to publish, updating the
device's state. `run` is the thin loop that connects to the Petlibro broker as the one internal client and
feeds `handle`. Without a proxy mode (not built) nothing leaves this machine.

A device expects what the cloud does for it (docs/protocols/petlibro.md): answer its time request,
acknowledge its start event, never echo anything that carries a `linkId`, and ask for its state.
"""
from __future__ import annotations

import asyncio
import itertools
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import tzinfo
from typing import Any

from localpaw.manufacturers.petlibro import dockstream, protocol
from localpaw.manufacturers.petlibro.policy import INTERNAL_CLIENT_ID, INTERNAL_USER, Policy
from localpaw.manufacturers.petlibro.protocol import POST, SUB

log = logging.getLogger(__name__)

Reply = tuple[str, bytes]
#: How often a connected device is asked for its attributes again.
STATE_POLL_SECONDS = 300.0


@dataclass
class DeviceState:
    serial: str
    model: str
    online: bool = False
    last_seen: float = 0.0
    rssi: int | None = None
    software: str = ""
    hardware: str = ""
    readings: dict[str, Any] = field(default_factory=dict)
    seen_keys: set[str] = field(default_factory=set)


class Service:
    def __init__(self, tz: tzinfo, on_update: Callable[[DeviceState], Awaitable[None]] | None = None,
                 clock: Callable[[], float] = time.time) -> None:
        self._tz = tz
        self._on_update = on_update
        self._clock = clock
        self._ids = itertools.count(1)
        self.devices: dict[str, DeviceState] = {}

    def _msg_id(self) -> str:
        return f"lp{next(self._ids)}"

    def _state(self, ref: protocol.TopicRef) -> DeviceState:
        st = self.devices.get(ref.serial)
        if st is None:
            st = self.devices[ref.serial] = DeviceState(ref.serial, ref.model)
            log.info("Petlibro device %s (%s) is talking to LocalPaw", ref.serial, ref.model)
        st.online, st.last_seen = True, self._clock()
        return st

    def request_state(self, serial: str) -> Reply | None:
        st = self.devices.get(serial)
        if st is None:
            return None
        return protocol.topic(st.model, serial, "service", SUB), protocol.attr_get(self._msg_id())

    def offline(self, serial: str) -> DeviceState | None:
        st = self.devices.get(serial)
        if st is not None:
            st.online = False
        return st

    async def handle(self, topic: str, payload: bytes | str) -> list[Reply]:
        """One device message in, the replies to publish out. Never raises on device input."""
        ref = protocol.parse_topic(topic)
        msg = protocol.decode(payload)
        if ref is None or msg is None or ref.direction != POST or ref.model != protocol.model_for_serial(ref.serial):
            return []
        if protocol.is_cloud_echo(msg):
            return []  # echoing one made a Polar repeat a command for ever
        st = self._state(ref)
        cmd = msg.get("cmd")
        self._note_fields(st, ref.channel, cmd, msg)
        out: list[Reply] = []
        changed = False
        if ref.channel == "heart" and cmd == "HEARTBEAT":
            rssi = msg.get("rssi")
            st.rssi = rssi if isinstance(rssi, int) and not isinstance(rssi, bool) else st.rssi
            changed = True
        elif ref.channel == "ntp" and cmd == "NTP":
            out.append((protocol.topic(ref.model, ref.serial, "ntp", SUB),
                        protocol.ntp_answer(self._tz, msg_id=msg.get("msgId"))))
        elif ref.channel == "event":
            changed, out = self._event(ref, st, cmd, msg)
        elif ref.channel == "service":
            changed = self._attributes(st, msg)
        if changed and self._on_update is not None:
            await self._on_update(st)
        return out

    @staticmethod
    def _note_fields(st: DeviceState, channel: str, cmd: Any, msg: dict[str, Any]) -> None:
        """Log each numeric or boolean field a device sends, once per field name, so what a model really reports
        can be read from a log. Strings are left out (a Wi-Fi name could be one); nothing here is a credential."""
        flat = dict(msg)
        if isinstance(msg.get("data"), dict):
            flat.update(msg["data"])
        new = {k: v for k, v in flat.items()
               if isinstance(v, (int, float)) and k not in ("ts", "msgId") and f"{cmd}.{k}" not in st.seen_keys}
        if new:
            st.seen_keys.update(f"{cmd}.{k}" for k in new)
            log.info("Petlibro %s sent %s/%s with %s", st.serial, channel, cmd,
                     ", ".join(f"{k}={v!r}" for k, v in sorted(new.items())[:20]))

    def _event(self, ref: protocol.TopicRef, st: DeviceState, cmd: Any,
               msg: dict[str, Any]) -> tuple[bool, list[Reply]]:
        sub = protocol.topic(ref.model, ref.serial, "event", SUB)
        if cmd == "DEVICE_START_EVENT":
            st.software = str(msg.get("softwareVersion") or st.software)
            st.hardware = str(msg.get("hardwareVersion") or st.hardware)
            ask = protocol.topic(ref.model, ref.serial, "service", SUB), protocol.attr_get(self._msg_id())
            return True, [(sub, protocol.ack("DEVICE_START_EVENT", msg)), ask]
        if cmd in ("ATTR_PUSH_EVENT", "ATTR_GET_SERVICE"):
            # The reply to our state request arrives on the event channel, attributes at the top level (seen on
            # a Dockstream 2 Cordless, 2026-12-07).
            return self._attributes(st, msg), []
        if cmd == "WATER_CAP_EVENT":
            fresh = dockstream.decode_water_cap(msg)
            st.readings.update(fresh)
            self._derive(st)
            return bool(fresh), []
        return False, []

    @staticmethod
    def _attributes(st: DeviceState, msg: dict[str, Any]) -> bool:
        """Merge the attributes of a push or of the reply to `ATTR_GET_SERVICE`.

        The reply's exact shape is `inferred` (top-level keys, or under `data`); both are read, and an
        attribute that is not there is left alone, never reset.
        """
        attrs = dict(msg)
        if isinstance(msg.get("data"), dict):
            attrs.update(msg["data"])
        fresh = dockstream.decode_attributes(attrs) if st.model in protocol.FOUNTAIN_MODELS else {}
        st.readings.update(fresh)
        Service._derive(st)
        return bool(fresh)

    @staticmethod
    def _derive(st: DeviceState) -> None:
        low = dockstream.low_water(st.readings)
        if low is not None:
            st.readings["low_water"] = low


async def run(service: Service, host: str, port: int, policy: Policy) -> None:
    """Connect to the Petlibro broker as the internal client and serve until cancelled; reconnect on loss."""
    import aiomqtt  # noqa: PLC0415 - only needed when Petlibro is in use

    while True:
        try:
            async with aiomqtt.Client(host, port, identifier=INTERNAL_CLIENT_ID, username=INTERNAL_USER,
                                      password=policy.internal_password) as client:
                await client.subscribe("dl/+/+/device/+/post")
                poller = asyncio.create_task(_poll(service, client))
                try:
                    async for message in client.messages:
                        await _serve_one(service, client, message)
                finally:
                    poller.cancel()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the broker stays up, so this loop must too, or devices
            #                       would connect and nobody would answer them
            log.warning("Petlibro service lost its broker (%s); retrying", exc)
            await asyncio.sleep(2)


async def _serve_one(service: Service, client: Any, message: Any) -> None:
    """One device message: answer it. A failure here (a bad message, a callback that raised) is logged and
    skipped; it never ends the service."""
    try:
        for topic, body in await service.handle(str(message.topic), bytes(message.payload or b"")):
            await client.publish(topic, body)
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001
        log.exception("Petlibro service could not handle a message on %s", message.topic)


async def _poll(service: Service, client: Any) -> None:
    while True:
        await asyncio.sleep(STATE_POLL_SECONDS)
        for serial, st in list(service.devices.items()):
            if st.online and (reply := service.request_state(serial)):
                await client.publish(*reply)
