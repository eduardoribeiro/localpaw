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
from datetime import datetime, tzinfo
from typing import Any

from localpaw.core.commands import CommandReceipt, CommandRequest, CommandState
from localpaw.core.identity import DeviceIdentity
from localpaw.manufacturers.petlibro import clock, display, dockstream, families, feeder, luma, pairing, protocol, water_cap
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
    #: Corrections sent without the clock coming right, when one was first held, and when to try again.
    clock_tries: int = 0
    clock_held_since: float = 0.0
    clock_backoff_until: float = 0.0
    #: Scheduled dispenses seen: (our clock, the plan id the feeder named). Lost on a restart, which only holds more.
    fed: list[tuple[float, int]] = field(default_factory=list)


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


#: A slow clock is held back for a meal it would skip for at most this long, then set anyway and the skipped meal
#: logged (the meal fires late meanwhile). A fast clock is never forced: waiting only costs a wrong clock, jumping back
#: can feed a meal twice (Petlibro Local, LPW-110).
CLOCK_SLOW_HOLD_MAX = 3600.0
#: A meal counts as fed when a scheduled dispense with its plan id came from a couple of minutes early (a fast clock)
#: to as late as a held slow clock can make it.
SERVED_EARLY = 120.0
SERVED_LATE = CLOCK_SLOW_HOLD_MAX + 900.0
#: Corrections that did not fix the clock before the device is left alone for a while.
CLOCK_MAX_TRIES = 3
CLOCK_BACKOFF = 3600.0
#: How many scheduled dispenses are remembered per feeder.
FED_KEPT = 50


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
        #: Told of every dispense a feeder reports, decoded (`feeds.FeedLog.record`), with whatever it ended as.
        self.on_feed: Callable[[str, dict[str, Any]], None] | None = None
        #: Told of every visit and cleaning a Luma finished (`luma.Tracker`), as plain data. Same rules as `on_feed`.
        self.on_litter: Callable[[str, dict[str, Any]], None] | None = None
        #: One tracker per Luma litter box.
        self.litter: dict[str, luma.Tracker] = {}
        #: What the owner stored for a device (`DeviceSettings.get`); a control's builder may read it as `_settings`.
        self.settings_of: Callable[[str], dict[str, Any]] | None = None
        #: One tracker per fountain that sends `WATER_CAP_EVENT`, so a device that never does has none.
        self.trackers: dict[str, water_cap.Tracker] = {}
        self._pending: dict[str, _Pending] = {}
        #: The reading keys the message being handled carried (a report's evidence, see `_settle`).
        self._fresh: set[str] = set()
        self._sampled: set[str] = set()
        #: `(serial, from_s, to_s) -> bool | None`: is a scheduled feed inside that stretch of true time? None means
        #: the schedule is not known, which holds every correction (no feeder plan is kept here yet).
        self.feeds_between: Callable[[str, float, float], bool | None] = lambda serial, a, b: None
        #: The feeder's meals in a stretch of epoch seconds as (time, plan id), or None when the plan the feeder holds
        #: is not known to LocalPaw (set by the runtime; it supersedes `feeds_between` and lets a meal already fed
        #: stop holding a correction).
        self.planned_feeds: Callable[[str, float, float], list[tuple[float, int]] | None] | None = None
        #: The `FEEDING_PLAN_SERVICE` items to answer a feeder's request for its plan with, or None to leave it alone.
        self.plan_wire: Callable[[str], list[dict[str, Any]] | None] | None = None
        #: The owner's saved display icons and animations (`display_library.DisplayLibrary`), for the controls that name them.
        self.display_library: Any = None
        #: Called with the serial when a feeder acknowledges a plan we sent.
        self.on_plan_acked: Callable[[str], None] | None = None
        #: A One RFID's answer to a collar pairing step (`pairing.COMMANDS`), whichever channel it used. It only settles the
        #: request with the same `msgId`.
        self.on_pairing_reply: Callable[[str, dict[str, Any]], None] | None = None

    async def publish_raw(self, topic: str, body: bytes) -> None:
        """Publish one already-built message to a device. Only proxy mode's relay uses this, after its allowlist."""
        if self._publish is None:
            raise RuntimeError("the service is not connected to its broker")
        self._debug_out(topic, body)
        await self._publish(topic, body)

    async def send_to(self, serial: str, cmd: str, msg_id: str, **fields: Any) -> bool:
        """One message to a known device's `service` topic under the caller's own `msgId` (the pairing steps, which match
        the answer by it). False when the device is unknown or silent or the broker is down; never raises."""
        st = self.devices.get(serial)
        if st is None or self._publish is None:
            return False
        topic, body = protocol.topic(st.model, serial, "service", SUB), protocol.message(cmd, msg_id=msg_id, **fields)
        try:
            self._debug_out(topic, body)
            await self._publish(topic, body)
        except Exception:  # noqa: BLE001 - a failed publish is the caller's "could not send"
            log.exception("Petlibro %s: could not send %s", serial, cmd)
            return False
        return True

    def _msg_id(self) -> str:
        return f"lp{next(self._ids)}"

    def _state(self, ref: protocol.TopicRef) -> DeviceState:
        st = self.devices.get(ref.serial)
        if st is None:
            st = self.devices[ref.serial] = DeviceState(ref.serial, ref.model)
            log.info("Petlibro device %s (%s) is talking to LocalPaw", ref.serial, ref.model)
        st.online, st.last_seen = True, self._clock()
        return st

    @property
    def connected(self) -> bool:
        """Whether the broker link is up (a command can go out)."""
        return self._publish is not None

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
            built = spec.build(on, msg_id, {**st.readings, "_model": st.model, "_tz": self._tz,
                                            "_library": self.display_library,
                                            "_settings": self.settings_of(serial) if self.settings_of else {}})
            bodies, gap = (built.bodies, built.gap) if isinstance(built, display.Burst) else ((built,), 0.0)
            for index, out_body in enumerate(bodies):  # a long text or an animation is several messages, one msgId
                if index:
                    await asyncio.sleep(gap)
                self._debug_out(out_topic, out_body)
                await self._publish(out_topic, out_body)
        except protocol.Refused as exc:
            return refuse(str(exc))
        except Exception as exc:  # noqa: BLE001 - a transport failure is a failed command, not a crash
            _advance(receipt, CommandState.FAILED, at=now, transport="mqtt", detail=f"publish failed: {type(exc).__name__}")
            return receipt
        _advance(receipt, CommandState.SENT, at=now, transport="mqtt", detail="published; the device has not answered yet")
        self._pending[msg_id] = _Pending(receipt, serial, spec.key, on, now)
        if spec.remember is not None:  # the device never reports it, so what we last sent is what is shown
            st.readings.update(spec.remember(spec.key, on))
        return receipt

    async def send_plan(self, serial: str, items: list[dict[str, Any]], *, allow_empty: bool = False) -> CommandReceipt:
        """Replace a feeder's whole plan with `items` (`plans.wire_items`; `reported`, unseen on a feeder). Always
        returns a receipt. Refused unless the feeder is connected and heard from in the last five minutes, and an
        empty plan is refused unless `allow_empty` (it erases the feeder's schedule: only pausing the schedules asks for
        it, and only for a plan LocalPaw holds and can send again). The device's `code` 0 reply is its evidence."""
        now = self._clock()
        st = self.devices.get(serial)
        family = families.family_of(st.model) if st else None
        request = CommandRequest(device=DeviceIdentity("petlibro", serial), capability="x-petlibro.feeding-plan",
                                 action=f"feeding_plan:{len(items)} entries", arguments={"entries": len(items)},
                                 issued_at=now)
        receipt = CommandReceipt.for_request(request)
        if self.command_log is not None:
            self.command_log.record(receipt)

        def refuse(why: str) -> CommandReceipt:
            _advance(receipt, CommandState.REJECTED, at=now, detail=why)
            return receipt

        if st is None or family is None or not family.corrects_clock(st.model):
            return refuse("not a connected Petlibro feeder")
        if not st.online or now - st.last_seen > 300:
            return refuse("the device has not been heard from in the last five minutes")
        if self._publish is None:
            return refuse("LocalPaw's Petlibro broker is not connected")
        msg_id = self._msg_id()
        try:
            topic, body = protocol.topic(st.model, serial, "service", SUB), feeder.plan_message(items, msg_id, allow_empty=allow_empty)
            self._debug_out(topic, body)
            await self._publish(topic, body)
        except protocol.Refused as exc:
            return refuse(str(exc))
        except Exception as exc:  # noqa: BLE001 - a transport failure is a failed command, not a crash
            _advance(receipt, CommandState.FAILED, at=now, transport="mqtt", detail=f"publish failed: {type(exc).__name__}")
            return receipt
        _advance(receipt, CommandState.SENT, at=now, transport="mqtt", detail="published; the feeder has not answered yet")
        self._pending[msg_id] = _Pending(receipt, serial, "feeding_plan", None, now)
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
        if pending is not None and pending.key == "scale_zero":
            return self._settle_scale(pending, msg_id, msg, now)
        if pending is not None and isinstance(msg.get("code"), int) and not isinstance(msg.get("code"), bool):
            code = msg["code"]
            if code == 0 and pending.receipt.state == CommandState.SENT:
                _advance(pending.receipt, CommandState.ACKNOWLEDGED, at=now, detail="the device accepted it (code 0)")
                if pending.key == "feeding_plan":
                    if self.on_plan_acked is not None:
                        self.on_plan_acked(pending.serial)
                    del self._pending[msg_id]  # a plan has no report to confirm it against: the device's answer is it
                    return out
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

    def _scale_reply(self, st: DeviceState, msg: dict[str, Any]) -> bool:
        """The device's answer to a scale zeroing, kept as a reading (`inferred` codes, see `dockstream.SCALE_ZERO_CODES`).
        The message text can carry the new baseline; it is not kept."""
        word = dockstream.scale_reply(msg)
        if word is None or st.readings.get("scale_calibration") == word:
            return False
        st.readings["scale_calibration"] = word
        return True

    def _settle_scale(self, pending: Any, msg_id: Any, msg: dict[str, Any], now: float) -> list[Reply]:
        """A zeroing is answered in steps (accepted, working, done) under one msgId, so the generic rule that any non-zero
        code is a refusal would fail it half way. Only 3003 confirms it, 3007 (container still on) and any other
        non-zero code refuse it."""
        code, receipt = msg.get("code"), pending.receipt
        if not isinstance(code, int) or isinstance(code, bool) or receipt.is_terminal:
            return []
        if code == 0 and receipt.state == CommandState.SENT:
            _advance(receipt, CommandState.ACKNOWLEDGED, at=now, detail="the device accepted it (code 0)")
        elif code == 3003:
            _advance(receipt, CommandState.CONFIRMED, at=now, detail="the device reports the scale zeroed (code 3003)")
            del self._pending[msg_id]
        elif code == 3007:
            _advance(receipt, CommandState.FAILED, at=now,
                     detail="the container is still on the scale: take it off, then try again (code 3007)")
            del self._pending[msg_id]
        elif code not in (0, 3001):
            _advance(receipt, CommandState.FAILED, at=now, detail=f"the device refused it (code {code})")
            del self._pending[msg_id]
        return []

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
        if isinstance(cmd, str) and cmd in pairing.COMMANDS and self.on_pairing_reply is not None:
            try:
                self.on_pairing_reply(st.serial, msg)
            except Exception:  # noqa: BLE001 - a pairing fault must not stop the device being served
                log.exception("Petlibro %s: a pairing reply could not be read", st.serial)
        out: list[Reply] = []
        changed = False
        self._fresh = set()
        self._sampled = set()
        if ref.channel == "heart" and cmd == "HEARTBEAT":
            rssi = msg.get("rssi")
            st.rssi = rssi if isinstance(rssi, int) and not isinstance(rssi, bool) else st.rssi
            changed, out = self._check_clock(ref, st, msg, True)
        elif ref.channel == "system" and cmd == "BINDING":
            changed, out = self._binding(ref, st, msg)
        elif ref.channel == "ntp" and cmd == "NTP":
            out.append((protocol.topic(ref.model, ref.serial, "ntp", SUB),
                        protocol.ntp_answer(self._tz, msg_id=msg.get("msgId"))))
        elif cmd == "WEIGHT_CLR_SERVICE" and st.model not in protocol.LITTERBOX_MODELS:
            changed = self._scale_reply(st, msg)
        elif ref.channel == "event" and st.model in protocol.LITTERBOX_MODELS:
            changed, out = self._litterbox(ref, st, cmd, msg)
        elif ref.channel == "event":
            changed, out = self._event(ref, st, cmd, msg)
        elif ref.channel == "service" and st.model in protocol.LITTERBOX_MODELS:
            changed, out = self._litterbox(ref, st, cmd, msg)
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

    def _served(self, st: DeviceState, at: float, plan_id: int, now: float) -> bool:
        """Whether the feeder already dispensed the meal at `at` (matched by plan id: a dispense with none can be a
        press of its own button, and taking that for the meal would skip the real one)."""
        return any(pid // 10 == plan_id // 10 and at - SERVED_EARLY <= d <= min(now, at + SERVED_LATE)
                   for d, pid in st.fed)

    def _crossing(self, st: DeviceState, offset: float, now: float, start: float, end: float,
                  feeder: bool) -> tuple[bool | None, list[float]]:
        """Whether a jump from the device's clock to ours would skip or repeat a meal, and which meals it would skip."""
        if not feeder:
            return None, []
        planned = self.planned_feeds(st.serial, start, end) if self.planned_feeds is not None else None
        if planned is None:
            return self.feeds_between(st.serial, start, end), []
        if offset < 0:  # slow: a meal already fed would be fed again by holding, so only meals not yet fed count
            meals = [t for t, pid in planned if not self._served(st, t, pid, now)]
        else:  # fast: jumping back replays the stretch, so a meal in it, or one just dispensed, would repeat
            meals = [t for t, _ in planned]
            if not meals and any(d >= now - (offset + 60) for d, _ in st.fed):
                return True, []
        return bool(meals), meals

    def _check_clock(self, ref: protocol.TopicRef, st: DeviceState, msg: dict[str, Any],
                     changed: bool) -> tuple[bool, list[Reply]]:
        """Measure the device's clock from a heartbeat's `ts` and, for a feeder only, set it right when that is safe.

        The offset is shown for every model (a diagnostic, read only). A correction is the time answer sent without
        being asked (`inferred`: that a device accepts it unasked is not confirmed), and goes only to a feeder, only
        past 30 s, only when no meal it has not yet fed lies in between, and at most once in ten minutes. A slow
        clock held for a meal is set anyway after an hour (the meal then fires late, never skipped meanwhile); a fast
        one is never forced. Three corrections that do not take leave the device alone for an hour. A fountain is
        never sent one: nothing is sent to it unasked.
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
        is_feeder = bool(family and family.corrects_clock(st.model))
        start, end = clock.crossed_window(offset, now)
        crossed, meals = self._crossing(st, offset, now, start, end, is_feeder)
        own = (self.settings_of(st.serial) if self.settings_of else {}).get("clock_threshold_secs")
        verdict = clock.decide(offset, crossed, correctable=is_feeder,
                               threshold=float(own) if isinstance(own, (int, float)) and not isinstance(own, bool) and own > 0
                               else clock.THRESHOLD_SECONDS)
        if verdict.action == "ok":
            st.clock_tries, st.clock_held_since = 0, 0.0
        if verdict.code == "feed-between" and offset < 0:
            st.clock_held_since = st.clock_held_since or now
            if now - st.clock_held_since > CLOCK_SLOW_HOLD_MAX:
                when = ", ".join(datetime.fromtimestamp(t, self._tz).strftime("%H:%M") for t in meals if t <= now)
                verdict = clock.Decision("correct", f"clock {abs(offset):.0f} s behind; held for an hour, so set now"
                                         + (f" and the {when} feed is skipped" if when else ""), "correct-held")
        elif verdict.code != "feed-between":
            st.clock_held_since = 0.0
        st.clock_note = verdict.reason
        if verdict.code != st.clock_code:  # the line is written when the reason changes, not each time the seconds do
            st.clock_code = verdict.code
            if verdict.reason:
                log.info("Petlibro %s: %s", st.serial, verdict.reason)
        # A wall clock that stepped back (NTP on this host) gives a negative gap; that counts as time passed, so the
        # cooldown can never wedge.
        recent = 0 <= now - st.clock_corrected_at < clock.MIN_BETWEEN_CORRECTIONS
        if verdict.action != "correct" or recent or now < st.clock_backoff_until:
            return changed, []
        if st.clock_tries >= CLOCK_MAX_TRIES:
            st.clock_tries, st.clock_backoff_until = 0, now + CLOCK_BACKOFF
            log.info("Petlibro %s: %d corrections did not set its clock; leaving it alone for an hour",
                     st.serial, CLOCK_MAX_TRIES)
            return changed, []
        st.clock_tries += 1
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
        if new and st.model in protocol.LITTERBOX_MODELS:
            # A Luma also sends cloud-storage keys and camera ids: its field NAMES are logged, never a value.
            st.seen_keys.update(f"{cmd}.{k}" for k in new)
            log.info("Petlibro %s sent %s/%s with %s", st.serial, channel, cmd, ", ".join(sorted(new)[:30]))
        elif new:
            st.seen_keys.update(f"{cmd}.{k}" for k in new)
            # A value whose key names something private (the owner's account number in BINDING) is logged as `***`.
            shown = protocol.redact(new)
            log.info("Petlibro %s sent %s/%s with %s", st.serial, channel, cmd,
                     ", ".join(f"{k}={shown[k]!r}" for k in sorted(new)[:20]))

    def _binding(self, ref: protocol.TopicRef, st: DeviceState, msg: dict[str, Any]) -> tuple[bool, list[Reply]]:
        """A device registering itself on `system/post`, which it does after its Wi-Fi was set up. It is answered, or an
        RFID fountain (firmware 1.0.21) hangs up after 20 s and returns to setup mode, and newer camera-feeder
        firmware (3.1.49 and later) is reported to wait for it before it starts. A message that already carries a `code`
        is itself an answer. A Luma is status only and is told nothing. Its `memberId` (the owner's Petlibro account
        number) is neither kept nor logged."""
        before = (st.software, st.hardware)
        st.software = str(msg.get("softwareVersion") or st.software)
        st.hardware = str(msg.get("hardwareVersion") or st.hardware)
        out: list[Reply] = []
        if "code" not in msg and st.model not in protocol.LITTERBOX_MODELS:
            out.append((protocol.topic(ref.model, ref.serial, "system", SUB), protocol.ack("BINDING", msg)))
            log.info("Petlibro %s asked to register (BINDING): answered", st.serial)
        return (st.software, st.hardware) != before, out

    def _litterbox(self, ref: protocol.TopicRef, st: DeviceState, cmd: Any,
                   msg: dict[str, Any]) -> tuple[bool, list[Reply]]:
        """A Luma's message: start-up is answered like every device's, everything else goes to its tracker, which keeps
        only the fields in `luma.KEEP`. What comes back are readings and the visits and cleanings it finished."""
        replies: list[Reply] = []
        if cmd == "DEVICE_START_EVENT":
            st.software = str(msg.get("softwareVersion") or st.software)
            st.hardware = str(msg.get("hardwareVersion") or st.hardware)
            replies = [(protocol.topic(ref.model, ref.serial, "event", SUB), protocol.ack("DEVICE_START_EVENT", msg)),
                       (protocol.topic(ref.model, ref.serial, "service", SUB), protocol.attr_get(self._msg_id()))]
        tracker = self.litter.setdefault(st.serial, luma.Tracker())
        try:
            finished = tracker.feed(cmd, msg) if isinstance(cmd, str) else []
        except Exception:  # noqa: BLE001 - a message nobody has seen must not stop the device being served
            log.exception("Petlibro %s: could not read a Luma message", st.serial)
            finished = []
        fresh = luma.readings(tracker.state, self._clock())
        changed = any(st.readings.get(k) != v for k, v in fresh.items()) or cmd == "DEVICE_START_EVENT"
        st.readings.update(fresh)
        self._sampled |= set(fresh)
        for event in finished:
            log.info("Petlibro %s: Luma %s", st.serial, event.get("type"))
            if self.on_litter is not None:
                try:
                    self.on_litter(st.serial, dict(event))
                except Exception:  # noqa: BLE001
                    log.exception("Petlibro %s: recording a Luma event failed", st.serial)
        return changed or bool(finished), replies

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
        if cmd == "GET_FEEDING_PLAN_EVENT":
            # The feeder asks for its plan (on boot or reconnect). It is answered only from a plan the owner stored
            # here; with none, nothing is said and the feeder keeps the plan it already holds. A plan whose schedules
            # are paused is answered with an empty list: that is the pause, and it must survive the feeder's reboot.
            items = self.plan_wire(st.serial) if self.plan_wire is not None else None
            if items is None:
                return False, []
            log.info("Petlibro %s asked for its feeding plan: answering with %d entries", st.serial, len(items))
            return False, [(sub, protocol.message("GET_FEEDING_PLAN_EVENT", msg_id=msg.get("msgId"), code=0,
                                                  plans=items))]
        family = families.family_of(st.model)
        if cmd == "WEIGHT_CHANGE_EVENT" and family is not None and family.category == "fountain":
            # The RFID fountain's older firmware reports a finished drink itself (grams, seconds, tags).
            drink = water_cap.from_weight_change(msg)
            return (self._finish_drink(st, drink) if drink is not None else False), []
        if family is not None and isinstance(cmd, str) and cmd in family.events:
            tag_changed = False
            if cmd == "WATER_CAP_EVENT":
                tag_changed = self._drinks(st, msg)
            fresh = family.events[cmd](msg)
            if self.on_feed is not None and cmd in ("GRAIN_OUTPUT_EVENT", "WET_GRAIN_OUTPUT_EVENT"):
                try:
                    self.on_feed(st.serial, dict(fresh))
                except Exception:
                    log.exception("Petlibro %s: recording a dispense failed", st.serial)
            completed = fresh.pop("feed_completed", False)
            if completed:
                st.readings["last_fed_at"] = self._clock()  # our clock: the device's may be wrong (LPW-110)
                if fresh.get("last_feed_source") == "scheduled":
                    plan_id = msg.get("planId")
                    st.fed.append((self._clock(), plan_id if isinstance(plan_id, int) and not isinstance(plan_id, bool)
                                   else -10))
                    del st.fed[:-FED_KEPT]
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
            return bool(fresh) or tag_changed, replies
        return False, []

    def _finish_drink(self, st: DeviceState, drink: dict[str, Any]) -> bool:
        """One finished drink: hand it on, and remember which tag was at the bowl. True if a reading changed."""
        log.info("Petlibro %s: drink of %s g over %s s", st.serial, drink.get("fluctuatingWeight"),
                 drink.get("fluctuatingSeconds"))
        if self.on_drink is not None:
            try:
                self.on_drink(st.serial, drink)
            except Exception:
                log.exception("Petlibro %s: recording a drink failed", st.serial)
        tag = water_cap.best_tag(drink)
        if tag is None or st.readings.get("last_drink_tag") == tag:
            return False
        st.readings["last_drink_tag"] = tag
        return True

    def _drinks(self, st: DeviceState, msg: dict[str, Any]) -> bool:
        """Feed a water report to the fountain's tracker and hand on the drinks it finished."""
        serial = st.serial
        tracker = self.trackers.setdefault(serial, water_cap.Tracker())
        try:
            finished = tracker.feed(msg.get("content"))
        except Exception:
            log.exception("Petlibro %s: the drink tracker failed on a water report", serial)
            return False
        return any([self._finish_drink(st, drink) for drink in finished])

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
        for name in (family.withheld.get(st.model, ()) if family else ()):
            fresh.pop(name, None)
        if msg.get("cmd") == "ATTR_GET_SERVICE":
            # Every such reply Petlibro Local captured said "mains" while genuinely on mains, but it was never seen
            # mid-outage, so the power source is trusted only from a push the device made on its own.
            fresh.pop("power_type", None)
        st.readings.update(fresh)
        self._fresh |= set(fresh)
        self._sampled |= set(fresh)
        self._derive(st)
        return bool(fresh)

    def _derive(self, st: DeviceState) -> None:
        family = families.family_of(st.model)
        if family is not None:
            st.readings.pop("water_ml", None)  # only there while the owner, or the model, has a container weight
            settings = self.settings_of(st.serial) if self.settings_of else {}
            st.readings.update(family.derive({**st.readings, "_model": st.model, "_settings": settings}))

    def rederive(self, serial: str) -> bool:
        """Work the derived readings out again (the owner changed a figure they depend on). False for an unknown device."""
        st = self.devices.get(serial)
        if st is None:
            return False
        self._derive(st)
        return True


async def run(service: Service, host: str, port: int, policy: Policy, *, username: str | None = None,
              password: str | None = None, tls: bool = False, admit: Callable[[str], bool] | None = None) -> None:
    """Connect to a Petlibro broker and serve until cancelled; reconnect on loss.

    With no `username` this is LocalPaw's own broker and the internal client. With one, it is the owner's broker
    (existing-broker mode, ADR-0013 decision 4): the same subscriptions and the same adapter, and `admit(serial)`
    decides which devices are listened to, because that broker, not ours, authenticated them.
    """
    import aiomqtt  # noqa: PLC0415 - only needed when Petlibro is in use

    external = username is not None
    context = None
    if tls:
        import ssl  # noqa: PLC0415
        context = ssl.create_default_context()
        context.check_hostname = False  # a broker on the owner's network, usually with a certificate of their own
        context.verify_mode = ssl.CERT_NONE
    while True:
        try:
            async with aiomqtt.Client(host, port, identifier=INTERNAL_CLIENT_ID,
                                      username=(username or None) if external else INTERNAL_USER,
                                      password=(password or None) if external else policy.internal_password,
                                      tls_context=context) as client:
                await client.subscribe("dl/+/+/device/+/post")
                send = guarded(client.publish)
                service.attach_publisher(send)
                poller = asyncio.create_task(_poll(service, client))
                try:
                    async for message in client.messages:
                        await _serve_one(service, client, message, admit)
                finally:
                    service.attach_publisher(None)
                    poller.cancel()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the broker stays up, so this loop must too, or devices
            #                       would connect and nobody would answer them
            log.warning("Petlibro service lost its broker (%s); retrying", exc)
            await asyncio.sleep(2)


def guarded(publish: Callable[[str, bytes], Awaitable[None]]) -> Callable[[str, bytes], Awaitable[None]]:
    """`publish`, except that nothing but `luma.allowed_outgoing` ever reaches a Luma litter box, whatever part of the
    app asks (a command, a plan, a relayed message): the one place that rule is kept, so no builder can forget it."""
    async def send(topic: str, body: bytes) -> None:
        ref = protocol.parse_topic(topic)
        if ref is not None and ref.model in protocol.LITTERBOX_MODELS:
            msg = protocol.decode(body)
            if not luma.allowed_outgoing(ref.channel, msg.get("cmd") if msg else None):
                log.warning("Petlibro: not sent to a Luma litter box, which is status only: %s on %s",
                            (msg or {}).get("cmd"), ref.channel)
                return
        await publish(topic, body)
    return send


async def _serve_one(service: Service, client: Any, message: Any,
                     admit: Callable[[str], bool] | None = None) -> None:
    """One device message: answer it. A failure here (a bad message, a callback that raised) is logged and
    skipped; it never ends the service."""
    try:
        if admit is not None:  # existing-broker mode: topic is dl/<model>/<serial>/device/<n>/post
            parts = str(message.topic).split("/")
            if len(parts) < 3 or not admit(parts[2]):
                return
        if service.mirror is not None:
            service.mirror(str(message.topic), bytes(message.payload or b""))
        for topic, body in await service.handle(str(message.topic), bytes(message.payload or b"")):
            service._debug_out(topic, body)  # noqa: SLF001
            await guarded(client.publish)(topic, body)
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
                await guarded(client.publish)(*reply)
