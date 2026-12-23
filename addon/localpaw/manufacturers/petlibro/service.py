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
import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import tzinfo
from typing import Any

from localpaw.core.commands import CommandReceipt, CommandRequest, CommandState
from localpaw.core.identity import DeviceIdentity
from localpaw.manufacturers.petlibro import clock, families, protocol, water_cap
from localpaw.manufacturers.petlibro.policy import INTERNAL_CLIENT_ID, INTERNAL_USER, Policy
from localpaw.manufacturers.petlibro.protocol import POST, SUB

log = logging.getLogger(__name__)

Reply = tuple[str, bytes]
#: How often a connected device is asked for its attributes again.
STATE_POLL_SECONDS = 300.0
#: The light schedule's attributes, logged once each when a device first reports them.
SCHEDULE_FIELDS = ("lightingStartTime", "lightingEndTime", "lightingStartTimeUtc", "lightingEndTimeUtc", "lightingTimes")
#: A command with no evidence after this long is recorded `unknown`, never resent.
COMMAND_EVIDENCE_SECONDS = 90.0

@dataclass
class _Pending:
    receipt: CommandReceipt
    serial: str
    key: str
    expected: Any
    sent_at: float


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
    #: What was decided about this device's clock last (words), and when a correction was last sent.
    clock_note: str = ""
    clock_corrected_at: float = 0.0
    clock_code: str = ""


def _same(reported: Any, expected: Any) -> bool:
    """A report matches what was asked only if it is the same value of the same kind (True is not 1)."""
    return type(reported) is type(expected) and reported == expected


def _advance(receipt: CommandReceipt, state: CommandState, **kw: Any) -> None:
    """Move a receipt on and say so in the log: a hardware test is read from it (the receipt itself is only
    reachable through the panel API)."""
    before = receipt.state
    receipt.advance(state, **kw)
    log.info("Petlibro command %s %s: %s -> %s (%s)", receipt.request_id[:8],
             receipt.device.native_id, before.value, state.value, kw.get("detail", ""))


class Service:
    def __init__(self, tz: tzinfo, on_update: Callable[[DeviceState], Awaitable[None]] | None = None,
                 clock: Callable[[], float] = time.time) -> None:
        self._tz = tz
        self._on_update = on_update
        self._clock = clock
        self._ids = itertools.count(1)
        self.devices: dict[str, DeviceState] = {}
        #: Where receipts are recorded (anything with `record(receipt)`), and how a message reaches the broker.
        self.command_log: Any = None
        self._publish: Callable[[str, bytes], Awaitable[None]] | None = None
        #: Called with every device message before it is handled (proxy mode mirrors it to the cloud). It must not
        #: block or raise; the service ignores whatever it does.
        self.mirror: Callable[[str, bytes], None] | None = None
        #: Called with (state, the keys the report just parsed carried) so history samples only what was reported.
        self.on_readings: Callable[[DeviceState, set[str]], Awaitable[None]] | None = None
        #: Called with (serial, drink) when a fountain's water reports add up to a finished drink (`water_cap.Tracker`).
        #: It must not block or raise; a failure is logged and never reaches the device.
        self.on_drink: Callable[[str, dict[str, Any]], None] | None = None
        #: One tracker per fountain that sends `WATER_CAP_EVENT`, so a device that never does has none.
        self.trackers: dict[str, water_cap.Tracker] = {}
        self._pending: dict[str, _Pending] = {}
        #: The reading keys the message being handled carried (a report's evidence, see `_settle`).
        self._fresh: set[str] = set()
        self._sampled: set[str] = set()
        #: `(serial, from_s, to_s) -> bool | None`: is a scheduled feed inside that stretch of true time? None means
        #: the schedule is not known, which holds every correction (no feeder plan is kept here yet).
        self.feeds_between: Callable[[str, float, float], bool | None] = lambda serial, a, b: None

    async def publish_raw(self, topic: str, body: bytes) -> None:
        """Publish one already-built message to a device. Only proxy mode's relay uses this, after its allowlist."""
        if self._publish is None:
            raise RuntimeError("the service is not connected to its broker")
        self._debug_out(topic, body)
        await self._publish(topic, body)

    def _msg_id(self) -> str:
        return f"lp{next(self._ids)}"

    def _state(self, ref: protocol.TopicRef) -> DeviceState:
        st = self.devices.get(ref.serial)
        if st is None:
            st = self.devices[ref.serial] = DeviceState(ref.serial, ref.model)
            log.info("Petlibro device %s (%s) is talking to LocalPaw", ref.serial, ref.model)
        st.online, st.last_seen = True, self._clock()
        return st

    def attach_publisher(self, publish: Callable[[str, bytes], Awaitable[None]] | None) -> None:
        """The broker connection `run` holds (None while it is down), so a command can go out."""
        self._publish = publish

    async def command(self, serial: str, control: str, on: Any) -> CommandReceipt:
        """Set a control: a switch on or off (`on` a bool), or a flow control (a mode name or minutes). Always
        returns a receipt; never raises, never retries.

        Refused before anything is sent when the device is unknown, silent, not a fountain, or the broker link is
        down: a command left for later could fire at a moment nobody chose. `sent` is the most a publish proves;
        the device's reply makes it `acknowledged` and the report showing the new value `confirmed`.
        """
        now = self._clock()
        st = self.devices.get(serial)
        family = families.family_of(st.model) if st else None
        spec = family.controls.get(control) if family else None
        request = CommandRequest(device=DeviceIdentity("petlibro", serial),
                                 capability=spec.capability if spec else "x-petlibro.unknown",
                                 action=f"{control}:{('on' if on else 'off') if isinstance(on, bool) else on}",
                                 arguments={"on": on} if isinstance(on, bool) else {"value": on}, issued_at=now)
        receipt = CommandReceipt.for_request(request)
        if self.command_log is not None:
            self.command_log.record(receipt)

        def refuse(why: str) -> CommandReceipt:
            _advance(receipt, CommandState.REJECTED, at=now, detail=why)
            return receipt

        if st is None or family is None:
            return refuse("not a connected Petlibro device")
        if spec is None:
            known = families.control_named(control) is not None
            return refuse(f"this {family.name} has no {control!r} control" if known else f"unknown control {control!r}")
        if control in family.unsupported.get(st.model, ()):
            return refuse(f"a {st.model} has no {control!r} control")
        if not st.online or now - st.last_seen > 300:
            return refuse("the device has not been heard from in the last five minutes")
        if self._publish is None:
            return refuse("LocalPaw's Petlibro broker is not connected")
        if spec.actuator and any(p.serial == serial and p.key == spec.key and not p.receipt.is_terminal
                                 for p in self._pending.values()):
            return refuse("the last one has not been answered yet; wait for it to finish before asking again")
        msg_id = self._msg_id()
        try:
            out_topic = protocol.topic(st.model, serial, "service", SUB)
            out_body = spec.build(on, msg_id, {**st.readings, "_model": st.model, "_tz": self._tz})
            self._debug_out(out_topic, out_body)
            await self._publish(out_topic, out_body)
        except protocol.Refused as exc:
            return refuse(str(exc))
        except Exception as exc:  # noqa: BLE001 - a transport failure is a failed command, not a crash
            _advance(receipt, CommandState.FAILED, at=now, transport="mqtt", detail=f"publish failed: {type(exc).__name__}")
            return receipt
        _advance(receipt, CommandState.SENT, at=now, transport="mqtt", detail="published; the device has not answered yet")
        self._pending[msg_id] = _Pending(receipt, serial, spec.key, on, now)
        return receipt

    def _settle(self, msg: dict[str, Any], st: DeviceState | None, fresh: set[str]) -> list[Reply]:
        """Turn device evidence into receipt states. Returns the replies to publish.

        The device's reply to a command carries its `msgId` and a `code`: 0 makes the receipt `acknowledged`,
        anything else `failed`. Only a report that *carries the attribute* and shows the value we asked for makes
        it `confirmed`; a heartbeat, or a report that does not mention the attribute, proves nothing, even if an
        old reading happens to match.
        """
        out: list[Reply] = []
        now = self._clock()
        msg_id = msg.get("msgId")
        pending = self._pending.get(msg_id) if isinstance(msg_id, str) else None
        if pending is not None and isinstance(msg.get("code"), int) and not isinstance(msg.get("code"), bool):
            code = msg["code"]
            if code == 0 and pending.receipt.state == CommandState.SENT:
                _advance(pending.receipt, CommandState.ACKNOWLEDGED, at=now, detail="the device accepted it (code 0)")
                if (ask := self.request_state(pending.serial)) is not None:
                    out.append(ask)  # the quickest evidence of the effect is the device's own report
            elif code != 0 and not pending.receipt.is_terminal:
                _advance(pending.receipt, CommandState.FAILED, at=now, detail=f"the device refused it (code {code})")
                del self._pending[msg_id]
        if st is not None and fresh:
            for mid, p in list(self._pending.items()):
                if p.serial == st.serial and not p.receipt.is_terminal and p.key in fresh \
                        and _same(st.readings.get(p.key), p.expected):
                    _advance(p.receipt, CommandState.CONFIRMED, at=now, detail="the device reports the new value")
                    del self._pending[mid]
        return out

    def expire_pending(self) -> None:
        """Commands that never got evidence become `unknown` (still open to late evidence), then are forgotten."""
        now = self._clock()
        for mid, p in list(self._pending.items()):
            if now - p.sent_at > COMMAND_EVIDENCE_SECONDS:
                if not p.receipt.is_terminal and p.receipt.state != CommandState.UNKNOWN:
                    _advance(p.receipt, CommandState.UNKNOWN, at=now, detail="no reply or report within 90 s")
                if now - p.sent_at > 4 * COMMAND_EVIDENCE_SECONDS:
                    del self._pending[mid]

    @staticmethod
    def _debug_out(topic: str, body: bytes) -> None:
        if log.isEnabledFor(logging.DEBUG):
            log.debug("Petlibro -> %s %s", topic, body.decode("utf-8", "replace")[:600])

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
        if ref is None or msg is None or ref.direction != POST or ref.model not in protocol.models_for_serial(ref.serial):
            return []
        if protocol.is_cloud_echo(msg):
            return []  # echoing one made a Polar repeat a command for ever
        st = self._state(ref)
        cmd = msg.get("cmd")
        if log.isEnabledFor(logging.DEBUG):
            log.debug("Petlibro <- %s %s", topic, json.dumps(protocol.redact(msg), separators=(",", ":"))[:600])
        self._note_fields(st, ref.channel, cmd, msg)
        out: list[Reply] = []
        changed = False
        self._fresh = set()
        self._sampled = set()
        if ref.channel == "heart" and cmd == "HEARTBEAT":
            rssi = msg.get("rssi")
            st.rssi = rssi if isinstance(rssi, int) and not isinstance(rssi, bool) else st.rssi
            changed, out = self._check_clock(ref, st, msg, True)
        elif ref.channel == "ntp" and cmd == "NTP":
            out.append((protocol.topic(ref.model, ref.serial, "ntp", SUB),
                        protocol.ntp_answer(self._tz, msg_id=msg.get("msgId"))))
        elif ref.channel == "event":
            changed, out = self._event(ref, st, cmd, msg)
        elif ref.channel == "service":
            changed = self._attributes(st, msg)
        out.extend(self._settle(msg, st, self._fresh))
        if self._sampled and self.on_readings is not None:
            try:
                await self.on_readings(st, set(self._sampled))
            except Exception:  # noqa: BLE001 - history must never fail a device message
                log.exception("Petlibro readings hook failed for %s", st.serial)
        if changed and self._on_update is not None:
            await self._on_update(st)
        return out

    def _check_clock(self, ref: protocol.TopicRef, st: DeviceState, msg: dict[str, Any],
                     changed: bool) -> tuple[bool, list[Reply]]:
        """Measure the device's clock from a heartbeat's `ts` and, for a feeder only, set it right when that is safe.

        The offset is shown for every model (a diagnostic, read only). A correction is the time answer sent without
        being asked (`inferred`: that a device accepts it unasked is not confirmed), and goes only to a feeder, only
        past 30 s, only when no scheduled feed lies in between, and at most once in ten minutes. A fountain is never
        sent one: nothing is sent to it unasked.
        """
        now = self._clock()
        offset = clock.offset_seconds(msg.get("ts"), now)
        if offset is None:
            return changed, []
        rounded = round(offset)
        if st.readings.get("clock_offset_s") != rounded:
            st.readings["clock_offset_s"] = rounded
            changed = True
        family = families.family_of(st.model)
        feeder = bool(family and family.sets_clock)
        start, end = clock.crossed_window(offset, now)
        verdict = clock.decide(offset, self.feeds_between(st.serial, start, end) if feeder else None,
                               correctable=feeder)
        st.clock_note = verdict.reason
        if verdict.code != st.clock_code:  # the line is written when the reason changes, not each time the seconds do
            st.clock_code = verdict.code
            if verdict.reason:
                log.info("Petlibro %s: %s", st.serial, verdict.reason)
        # A wall clock that stepped back (NTP on this host) gives a negative gap; that counts as time passed, so the
        # cooldown can never wedge.
        recent = 0 <= now - st.clock_corrected_at < clock.MIN_BETWEEN_CORRECTIONS
        if verdict.action != "correct" or recent:
            return changed, []
        st.clock_corrected_at = now
        log.info("Petlibro %s: setting its clock (%s)", st.serial, verdict.reason)
        return changed, [(protocol.topic(ref.model, ref.serial, "ntp", SUB), protocol.ntp_answer(self._tz, now_ms=int(now * 1000)))]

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
        family = families.family_of(st.model)
        if family is not None and isinstance(cmd, str) and cmd in family.events:
            if cmd == "WATER_CAP_EVENT":
                self._drinks(st.serial, msg)
            fresh = family.events[cmd](msg)
            completed = fresh.pop("feed_completed", False)
            if completed:
                st.readings["last_fed_at"] = self._clock()  # our clock: the device's may be wrong (LPW-110)
            if fresh.get("last_feed_source") == "feed now":
                self._settle_feed(st.serial, completed)
            st.readings.update(fresh)
            self._sampled |= set(fresh)
            self._derive(st)
            # A device that expects an acknowledgement (a dispense event repeats until it gets one) gets exactly the
            # fields the family says to repeat, and never one for a message that carries a `linkId` (handled above).
            replies: list[Reply] = []
            if cmd in family.acks:
                replies.append((sub, protocol.ack(cmd, msg, **{k: msg[k] for k in family.acks[cmd] if k in msg})))
            return bool(fresh), replies
        return False, []

    def _drinks(self, serial: str, msg: dict[str, Any]) -> None:
        """Feed a water report to the fountain's tracker and hand on the drinks it finished."""
        tracker = self.trackers.setdefault(serial, water_cap.Tracker())
        try:
            finished = tracker.feed(msg.get("content"))
        except Exception:
            log.exception("Petlibro %s: the drink tracker failed on a water report", serial)
            return
        for drink in finished:
            log.info("Petlibro %s: drink of %s g over %s s", serial, drink.get("fluctuatingWeight"),
                     drink.get("fluctuatingSeconds"))
            if self.on_drink is not None:
                try:
                    self.on_drink(serial, drink)
                except Exception:
                    log.exception("Petlibro %s: recording a drink failed", serial)

    def _settle_feed(self, serial: str, completed: bool) -> None:
        """A dispense event of type "feed now" is the only evidence a Feed Now did anything: it settles the receipt
        still open for that feeder (the one in flight; a second cannot be, see `command`)."""
        now = self._clock()
        for mid, p in list(self._pending.items()):
            if p.serial != serial or p.key != "feed_now" or p.receipt.is_terminal:
                continue
            if completed:
                _advance(p.receipt, CommandState.CONFIRMED, at=now, detail="the feeder reports the portions dispensed")
            else:
                _advance(p.receipt, CommandState.FAILED, at=now, detail="the feeder reported the dispense did not complete")
            del self._pending[mid]

    def _attributes(self, st: DeviceState, msg: dict[str, Any]) -> bool:
        """Merge the attributes of a push or of the reply to `ATTR_GET_SERVICE`.

        The reply's exact shape is `inferred` (top-level keys, or under `data`); both are read, and an
        attribute that is not there is left alone, never reset.
        """
        attrs = dict(msg)
        if isinstance(msg.get("data"), dict):
            attrs.update(msg["data"])
        schedule = {k: attrs[k] for k in SCHEDULE_FIELDS if k in attrs and f"schedule.{k}" not in st.seen_keys}
        if schedule:
            # The schedule's time format has not been seen on a device (LPW-116); a time of day is not private, so the
            # first value of each field is logged and the format can be read from there.
            st.seen_keys.update(f"schedule.{k}" for k in schedule)
            log.info("Petlibro %s reports its light schedule fields: %s", st.serial,
                     ", ".join(f"{k}={str(v)[:40]!r}" for k, v in sorted(schedule.items())))
        family = families.family_of(st.model)
        fresh = family.decode_attributes(attrs) if family else {}
        if msg.get("cmd") == "ATTR_GET_SERVICE":
            # Every such reply Petlibro Local captured said "mains" while genuinely on mains, but it was never seen
            # mid-outage, so the power source is trusted only from a push the device made on its own.
            fresh.pop("power_type", None)
        st.readings.update(fresh)
        self._fresh |= set(fresh)
        self._sampled |= set(fresh)
        self._derive(st)
        return bool(fresh)

    @staticmethod
    def _derive(st: DeviceState) -> None:
        family = families.family_of(st.model)
        if family is not None:
            st.readings.update(family.derive({**st.readings, "_model": st.model}))


async def run(service: Service, host: str, port: int, policy: Policy) -> None:
    """Connect to the Petlibro broker as the internal client and serve until cancelled; reconnect on loss."""
    import aiomqtt  # noqa: PLC0415 - only needed when Petlibro is in use

    while True:
        try:
            async with aiomqtt.Client(host, port, identifier=INTERNAL_CLIENT_ID, username=INTERNAL_USER,
                                      password=policy.internal_password) as client:
                await client.subscribe("dl/+/+/device/+/post")
                service.attach_publisher(client.publish)
                poller = asyncio.create_task(_poll(service, client))
                try:
                    async for message in client.messages:
                        await _serve_one(service, client, message)
                finally:
                    service.attach_publisher(None)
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
        if service.mirror is not None:
            service.mirror(str(message.topic), bytes(message.payload or b""))
        for topic, body in await service.handle(str(message.topic), bytes(message.payload or b"")):
            service._debug_out(topic, body)  # noqa: SLF001
            await client.publish(topic, body)
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001
        log.exception("Petlibro service could not handle a message on %s", message.topic)


async def _poll(service: Service, client: Any) -> None:
    """Every 15 s settle commands that got no evidence; every `STATE_POLL_SECONDS` ask each device for its state."""
    waited = 0.0
    while True:
        await asyncio.sleep(15)
        waited += 15
        service.expire_pending()
        if waited < STATE_POLL_SECONDS:
            continue
        waited = 0.0
        for serial, st in list(service.devices.items()):
            if st.online and (reply := service.request_state(serial)):
                service._debug_out(*reply)  # noqa: SLF001
                await client.publish(*reply)
