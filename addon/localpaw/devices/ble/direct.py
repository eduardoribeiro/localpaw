"""Reading and writing an accessory directly, instead of through a PetKit device that relays for it.

An accessory has a `transport`: `relay` (the default, `mqtt/ble_relay.py`) or `direct` (this module). A
direct accessory is reached by whatever backend is configured (an ESPHome Bluetooth proxy today,
`devices/ble/esphome.py`; a host adapter is the same shape), and the decoded frames land in the same
state, and so the same Home Assistant entities, as a relayed reading does.

The rules this keeps:

* **One radio operation at a time.** A proxy has a few connection slots and a fountain accepts one
  client. Every connection goes through one semaphore.
* **An accessory belongs to one transport.** A direct accessory is left out of its parent's
  `dev_ble_device` list (`BLERegistry.relay_for_parent`), so the parent stops scanning for it and does
  not fight us for the only connection the fountain will take.
* **Never initialise.** `gatt.py` has no CMD 73; a connection only verifies, syncs the time and reads
  or writes settings.
* **Say why.** Every failure is kept as a sentence for the panel ("the proxy cannot hear it", "the
  accessory rejected the pairing secret"), because from outside they all look like "nothing happened".
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any, Protocol

from localpaw.devices.ble import parser_for
from localpaw.devices.ble.gatt import (
    CMD_GET_CONFIG,
    CMD_GET_STATE,
    AuthRejected,
    Frame,
    GattLink,
    GattSession,
    LinkError,
    secret_candidates,
)
from localpaw.devices.ble.registry import BLEDevice, BLERegistry
from localpaw.devices.ble.relay_apply import apply_relayed_content

log = logging.getLogger(__name__)

#: Never poll an accessory more often than this, whatever its interval says: each reading is a Bluetooth
#: connection through a shared radio.
MIN_POLL_SECONDS = 60
#: After a failure, wait this multiple of the interval (capped) before trying again.
BACKOFF_CAP_SECONDS = 900
#: A CTW3 pushes its extended status (CMD 230) by itself shortly after connecting.
CTW3_LISTEN_SECONDS = 1.5
#: The reference pauses between handshake steps; so do we. CMD 213's reply is not waited for long.
STEP_DELAY = 0.3
INFO_TIMEOUT = 3.0
#: A CTW3 does not answer CMD 211 to a direct client (firmware 111), and each ask would cost a timeout.
SKIP_CONFIG = {"ctw3"}


class BleBackend(Protocol):
    """What a way of reaching Bluetooth provides. `devices/ble/esphome.py` is the one that exists."""

    name: str

    async def connect(self, mac: str, timeout: float = ...) -> GattLink: ...
    async def scan(self, seconds: float = ...) -> list[Any]: ...
    async def status(self) -> dict[str, Any]: ...
    async def close(self) -> None: ...


#: An accessory heard within this long counts as reachable, by whatever route. A parent that still relays one
#: reports about every 30 minutes (a D4 does), so this must be longer than that.
HEARD_RECENTLY_SECONDS = 5400

#: After this many failed attempts in a row the panel stops saying "will retry" and suggests what to try.
HINT_AFTER_FAILURES = 3

#: Said when a link keeps failing. Possibilities, not a diagnosis: from here they all look the same.
FAILURE_HINT = ("Several attempts in a row have failed. Check that the accessory is powered and within reach "
                "of a proxy (a proxy closer to it, or restarting the proxy, often helps), and that no other "
                "device is holding its one Bluetooth connection.")


def explain(error: str, proxies: list[tuple[str, str]]) -> str:
    """The one-sentence version of a failure for the panel; the raw reasons stay behind a disclosure."""
    if proxies:
        names = ", ".join(h for h, _ in proxies)
        return (f"No Bluetooth proxy could connect to it (tried {names}). It may be out of range, switched "
                "off, or already connected to another device.")
    return error


UpdateHook = Callable[[BLEDevice], Awaitable[None]]

#: What an accessory calls itself over the air, longest prefix first. Only what has been seen or
#: documented: a K3 is linked from its litter box, not reached directly, and is not here.
_NAME_TYPES = (("petkit_ctw3", "ctw3"), ("petkit_ctw2", "ctw2"), ("petkit_w5", "w5"), ("petkit_w4", "w4"))


def guess_ble_type(name: str) -> str | None:
    """`Petkit_CTW3_100` is a `ctw3`: the model, from the name the accessory advertises. None if unknown."""
    lowered = (name or "").lower()
    return next((kind for prefix, kind in _NAME_TYPES if lowered.startswith(prefix)), None)


class DirectBLE:
    """The manager for every accessory whose transport is `direct`."""

    def __init__(self, backend: BleBackend | None, ble_registry: BLERegistry | None,
                 on_update: UpdateHook | None = None) -> None:
        self._backend = backend
        self._registry = ble_registry
        self._on_update = on_update
        self._radio = asyncio.Semaphore(1)
        #: Which candidate form of an accessory's secret it accepted, so the next connection starts there.
        self._form: dict[str, int] = {}
        #: Per accessory id: `{ok, error, at}` of the last attempt, for the panel.
        self.last: dict[int, dict[str, Any]] = {}
        self._next_try: dict[int, float] = {}
        self._failures: dict[int, int] = {}
        #: Per accessory id: when it last answered, since this add-on started (`last` is overwritten by a failure).
        self._last_ok_at: dict[int, float] = {}

    @property
    def enabled(self) -> bool:
        return self._backend is not None

    async def set_backend(self, backend: BleBackend | None) -> None:
        """Swap the way Bluetooth is reached while running (the panel saved new settings). Failures start afresh."""
        old, self._backend = self._backend, backend
        self._next_try.clear()
        self._failures.clear()
        self.last.clear()
        if old is not None:
            await old.close()

    async def status(self) -> dict[str, Any]:
        if self._backend is None:
            return {"configured": False, "connected": False,
                    "error": "no Bluetooth proxy is configured (ble_proxy_host)"}
        return await self._backend.status()

    async def scan(self, seconds: float = 8.0) -> list[Any]:
        if self._backend is None:
            raise LinkError("no Bluetooth proxy is configured (ble_proxy_host)")
        async with self._radio:
            return await self._backend.scan(seconds)

    async def close(self) -> None:
        if self._backend is not None:
            await self._backend.close()

    # ---- a session ---------------------------------------------------------------------------------------
    @asynccontextmanager
    async def _open(self, mac: str, secret: str) -> AsyncIterator[GattSession]:
        """Connect, verify and sync the time; hang up on the way out.

        A rejected secret may drop the link (the reference says the device may disconnect), so the next
        candidate form of the secret gets a fresh connection.
        """
        if self._backend is None:
            raise LinkError("no Bluetooth proxy is configured (ble_proxy_host)")
        candidates = secret_candidates(secret)
        if not candidates:
            raise AuthRejected("the pairing secret is not made of hexadecimal digits")
        order = list(range(len(candidates)))
        first = self._form.get(mac.upper())
        if first in order:
            order.remove(first)
            order.insert(0, first)
        async with self._radio:
            rejected: AuthRejected | None = None
            for idx in order:
                link = await self._backend.connect(mac)
                session = GattSession(link)
                try:
                    device_id = await session.device_info(INFO_TIMEOUT)
                    log.info("%s: device id %s", mac,
                             "(no answer)" if device_id is None else
                             "0, factory-fresh" if device_id == 0 else f"{device_id}, set up already")
                    await asyncio.sleep(STEP_DELAY)
                    await session.verify(bytes(8) if device_id == 0 else candidates[idx])
                    await asyncio.sleep(STEP_DELAY)
                except AuthRejected as exc:
                    rejected = exc
                    log.info("%s rejected secret form %d of %d", mac, idx, len(candidates))
                    await session.close()
                    continue
                except BaseException:
                    await session.close()
                    raise
                if len(candidates) == 1:
                    log.info("%s accepted the pairing secret", mac)
                else:
                    log.info("%s accepted secret form %d of %d (0 is right-padded with zeros, 1 "
                             "left-padded)", mac, idx, len(candidates))
                self._form[mac.upper()] = idx
                try:
                    await session.time_sync()
                    yield session
                finally:
                    await session.close()
                return
            raise rejected or AuthRejected("the accessory rejected the pairing secret")

    # ---- decoding what came back --------------------------------------------------------------------------
    @staticmethod
    def _content(mac: str, frames: list[Frame]) -> dict[str, Any]:
        return {"device": {"mac": mac},
                "payload": [{"cmd": f.cmd, "data": f.data} for f in frames]}

    async def _apply(self, dev: BLEDevice, frames: list[Frame]) -> dict[str, dict]:
        """Merge `frames` into `dev`'s state exactly as a relayed reading would be, and publish."""
        if not frames:
            return {}
        _, fragment, _ = apply_relayed_content(self._registry, self._content(dev.mac, frames))
        if fragment:
            log.info("Decoded %s (id=%d) directly: %s", dev.ble_type.upper(), dev.petkit_id,
                     json.dumps(fragment)[:120])
            if self._on_update is not None:
                await self._on_update(dev)
        else:
            log.info("%s (id=%d) answered directly with frames this add-on cannot read yet: %s",
                     dev.ble_type.upper(), dev.petkit_id,
                     ", ".join(f"cmd {f.cmd} {f.data.hex() or '(empty)'}" for f in frames))
        return fragment

    async def _read_frames(self, session: GattSession, dev_type: str) -> list[Frame]:
        frames: list[Frame] = []
        state = await session.request(CMD_GET_STATE)
        if state is not None:
            frames.append(state)
        if dev_type not in SKIP_CONFIG:
            config = await session.request(CMD_GET_CONFIG)
            if config is not None:
                frames.append(config)
        if dev_type == "ctw3":
            await session.listen(CTW3_LISTEN_SECONDS)
        return frames + session.take_pushed()

    # ---- reads, writes, polling ------------------------------------------------------------------------------
    def _failed(self, dev: BLEDevice, what: str, exc: Exception) -> None:
        """Record a failure as a sentence. An expected `LinkError` is a warning; anything else is logged
        in full, because it is a bug and the sentence alone would hide it."""
        if isinstance(exc, LinkError):
            message = str(exc)
            log.warning("Direct %s of %s (id=%d) failed: %s", what, dev.ble_type.upper(),
                        dev.petkit_id, message)
        else:
            message = f"unexpected error: {type(exc).__name__}: {exc}"
            log.exception("Direct %s of %s (id=%d) failed unexpectedly", what, dev.ble_type.upper(),
                          dev.petkit_id)
        self._record(dev, False, message, list(getattr(exc, "failures", ())))

    def _record(self, dev: BLEDevice, ok: bool, error: str = "",
                proxies: list[tuple[str, str]] | None = None) -> None:
        now = time.time()
        self.last[dev.petkit_id] = {"ok": ok, "error": error, "at": now, "proxies": proxies or []}
        if ok:
            self._last_ok_at[dev.petkit_id] = now
            self._failures.pop(dev.petkit_id, None)
        else:
            self._failures[dev.petkit_id] = self._failures.get(dev.petkit_id, 0) + 1

    async def read(self, dev: BLEDevice) -> bool:
        """One reading, now. True if the accessory answered with something that decoded."""
        try:
            async with self._open(dev.mac, dev.secret) as session:
                frames = await self._read_frames(session, dev.ble_type)
            fragment = await self._apply(dev, frames)
        except Exception as exc:  # noqa: BLE001 - a LinkError is expected; anything else is a bug, kept too
            self._failed(dev, "reading", exc)
            return False
        if not fragment:
            self._record(dev, False, "the accessory connected but sent nothing this add-on can read")
            return False
        self._record(dev, True)
        # A reading the owner asked for counts as the poll: the next one is a full interval away.
        self._next_try[dev.petkit_id] = time.time() + max(MIN_POLL_SECONDS, int(dev.interval or 240))
        return True

    async def write(self, dev: BLEDevice, cmd: int, payload: bytes) -> bool:
        """Write one settings frame and read the state back in the same connection.

        True if the frame was sent. As with a relayed write, the accessory's reply is not proof that the
        setting applied, so the reading that follows is what updates the state; nothing is assumed.
        """
        try:
            async with self._open(dev.mac, dev.secret) as session:
                reply = await session.request(cmd, payload)
                # the reading that follows is the one a read would take, a CTW3's own push included
                frames = ([reply] if reply else []) + await self._read_frames(session, dev.ble_type)
            await self._apply(dev, frames)
        except Exception as exc:  # noqa: BLE001
            self._failed(dev, f"write of cmd {cmd}", exc)
            return False
        if reply is None:
            log.warning("%s (id=%d) did not acknowledge cmd %d; the next reading will say whether "
                        "it applied", dev.ble_type.upper(), dev.petkit_id, cmd)
        self._record(dev, True)
        return True

    async def probe(self, ble_type: str, mac: str, secret: str) -> dict[str, Any]:
        """Connect, verify and read once without registering anything: the wizard's "test it" step."""
        parse = parser_for(ble_type)
        log.info("Testing %s (%s) through the Bluetooth proxy", mac, ble_type.upper())
        try:
            async with self._open(mac, secret) as session:
                frames = await self._read_frames(session, ble_type)
        except LinkError as exc:
            log.warning("Testing %s failed: %s", mac, exc)
            return {"ok": False, "error": str(exc)}
        except Exception as exc:  # noqa: BLE001 - the wizard must get a sentence, not a 500
            log.exception("Probing %s failed unexpectedly", mac)
            return {"ok": False, "error": f"unexpected error: {type(exc).__name__}: {exc}"}
        fragment = parse(self._content(mac, frames)) if parse is not None else {}
        if not fragment:
            log.warning("Testing %s: connected and verified, but no frame it sent could be read as %s",
                        mac, ble_type.upper())
            return {"ok": False, "error": "it connected and accepted the secret, but sent nothing "
                                          "this add-on can read for that model; check the model"}
        log.info("Testing %s: ok, read %s", mac, ", ".join(sorted(fragment)) or "nothing")
        return {"ok": True, "reading": fragment}

    def due(self, dev: BLEDevice, now: float) -> bool:
        return now >= self._next_try.get(dev.petkit_id, 0.0)

    async def poll_once(self) -> int:
        """Read every direct accessory that is due. Returns how many were attempted."""
        if self._registry is None or not self.enabled:
            return 0
        tried = 0
        for dev in list(self._registry.all()):
            if dev.transport != "direct" or not self.due(dev, time.time()):
                continue
            try:
                ok = await self.read(dev)
            except Exception:  # noqa: BLE001 - `read` records its own failures; this is the last backstop
                log.exception("Direct reading of accessory %d raised", dev.petkit_id)
                ok = False
            tried += 1
            interval = max(MIN_POLL_SECONDS, int(dev.interval or 240))
            wait = interval if ok else min(
                interval * (2 ** min(self._failures.get(dev.petkit_id, 1), 4)), BACKOFF_CAP_SECONDS)
            self._next_try[dev.petkit_id] = time.time() + wait
        return tried

    async def poll_loop(self, period: float = 30.0) -> None:
        """Read every direct accessory on its interval, forever. Failures back off, never spin."""
        while True:
            await asyncio.sleep(period)
            try:
                await self.poll_once()
            except Exception:  # noqa: BLE001 - one bad pass must not end the loop
                log.exception("Direct Bluetooth poll failed")

    @staticmethod
    def heard_recently(dev: BLEDevice, now: float | None = None) -> bool:
        """True if anything from this accessory was merged lately, through this add-on's proxy or a parent.

        `last_seen` is stamped by `apply_relayed_content`, which both routes go through, so a parent that
        still relays an accessory we also try directly keeps it reachable here.
        """
        return bool(dev.last_seen) and (now or time.time()) - dev.last_seen <= HEARD_RECENTLY_SECONDS

    def reachable(self, dev: BLEDevice, now: float | None = None) -> bool:
        """Whether to show the accessory as available: the last direct try did not fail, or it was heard anyway."""
        last_ok = (self.last.get(dev.petkit_id) or {}).get("ok")
        return self.enabled and (last_ok is not False or self.heard_recently(dev, now))

    def view(self, dev: BLEDevice) -> dict[str, Any]:
        """What the panel shows about this accessory's direct link."""
        last = self.last.get(dev.petkit_id) or {}
        failures = self._failures.get(dev.petkit_id, 0)
        proxies = last.get("proxies") or []
        failed = last.get("ok") is False
        success_at = self._last_ok_at.get(dev.petkit_id)
        heard = self.heard_recently(dev)
        return {"enabled": self.enabled, "last_ok": last.get("ok"), "last_error": last.get("error", ""),
                "last_at": last.get("at"),
                "summary": explain(last.get("error", ""), proxies) if failed else "",
                "proxies": [{"proxy": h, "error": m} for h, m in proxies],
                "failures": failures, "last_success_at": success_at,
                "last_heard_at": dev.last_seen or None, "heard_recently": heard,
                # heard lately, but not by this add-on's own proxy: a parent device still relays it
                "heard_via_parent": heard and (success_at is None or dev.last_seen > success_at + 5),
                "next_try_at": self._next_try.get(dev.petkit_id) if self.enabled else None,
                "hint": FAILURE_HINT if failures >= HINT_AFTER_FAILURES else ""}
