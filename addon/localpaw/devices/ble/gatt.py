"""The Bluetooth side of a direct link to an accessory: frames, the handshake, requests.

LocalPaw normally reaches a fountain through a PetKit device that relays for it (`mqtt/ble_relay.py`).
A direct link skips the relay: something near the fountain (an ESPHome Bluetooth proxy, or a Bluetooth
adapter on the host) carries the same frames to it. Nothing in this module knows how the bytes travel;
the backend hands it a `GattLink` and this speaks the accessory's protocol over it.

The protocol facts come from aavdberg/ha-petkit's `W5_BLE_PROTOCOL.md` (MIT), which credits mr-ransel's
reverse engineering. GATT service `0xAAA0`, write `0xAAA2`, notify `0xAAA1`, the frame
`FA FC FD | cmd | type | seq | len_lo | len_hi | data | FB` (see `framing.py`), and a handshake of:

    subscribe to 0xAAA1 -> CMD 86 verify (8-byte secret; data[0] == 1 is success) -> CMD 84 time sync
    -> reads (CMD 210 state; a CTW3 also pushes CMD 230 by itself)

Two things are deliberate:

* **CMD 73 does not exist here.** It writes a device id and secret into the accessory permanently,
  undone only by a physical factory reset. Initialising an accessory is the PetKit app's job, or an
  explicit and confirmed action of its own; a link that connects, reads and writes settings never needs
  it, and must not be able to do it by accident.
* **How a PetKit secret becomes 8 bytes is not proven.** The account hands out a 12-hex-digit secret (6
  bytes) and CMD 86 takes 8, "zero-padded". Which end the padding goes on is not documented, so
  `secret_candidates` offers the right-padded form first (what the reference does when it builds its
  own) and the left-padded one second, and the first real connection says which the accessory accepts.
"""
from __future__ import annotations

import asyncio
import logging
import struct
import time
from collections import namedtuple
from collections.abc import Callable
from typing import Protocol

from localpaw.devices.ble.framing import (
    BLE_FRAME_HEADER,
    BLE_FRAME_HEADER_LEN,
    BLE_FRAME_TRAILER,
    raw_ble_frame,
)
from localpaw.utils.timeutil import local_offset_hours

log = logging.getLogger(__name__)

SERVICE_UUID = "0000aaa0-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID = "0000aaa1-0000-1000-8000-00805f9b34fb"
WRITE_UUID = "0000aaa2-0000-1000-8000-00805f9b34fb"

CMD_TIME_SYNC = 84
CMD_VERIFY = 86
CMD_GET_DEVICE_INFO = 213
CMD_GET_FIRMWARE = 200
CMD_GET_STATE = 210
CMD_GET_CONFIG = 211
CMD_DEVICE_STATUS = 230
# CMD 73 (initialise the device) is deliberately absent. See the module docstring.

#: Seconds from the Unix epoch to the PetKit epoch, 2000-01-01 UTC.
PETKIT_EPOCH_OFFSET = 946_684_800
#: A frame this long is not one of ours: the biggest we know of is a few dozen bytes.
MAX_FRAME_DATA = 1024
#: How long to wait for the reply to one request. The reference allows 5 s.
REQUEST_TIMEOUT = 5.0
#: Closing a link must not hang on a dead proxy; the slot is the proxy's to time out after this.
CLOSE_TIMEOUT = 10.0

Frame = namedtuple("Frame", "cmd type seq data")


class LinkError(Exception):
    """The link could not be set up or broke; the message says why in terms a person can act on."""


class AuthRejected(LinkError):
    """The accessory answered CMD 86 with anything but success."""


class LinkTimeout(LinkError):
    """The accessory did not answer in time."""


class GattLink(Protocol):
    """One open connection to one accessory, as a backend provides it."""

    def set_notify(self, callback: Callable[[bytes], None]) -> None:
        """Deliver every notification on 0xAAA1 to `callback` (may be called from any context)."""

    async def write(self, data: bytes) -> None:
        """Write `data` to 0xAAA2, split to the link's size as the backend needs."""

    async def close(self) -> None:
        """Hang up. Safe to call twice and after the link already dropped."""


class FrameAssembler:
    """Turns the stream of notification fragments into whole frames.

    A BLE notification carries at most the link's MTU minus 3 (20 bytes on a default link), and a
    CTW3's status frame is longer, so one frame arrives in several pieces, and it can also arrive
    behind the tail of the previous one. This keeps what it has not yet finished and resynchronises on
    the `FA FC FD` header, so a dropped fragment costs one frame and not the whole session.
    """

    def __init__(self) -> None:
        self._buf = bytearray()

    def feed(self, data: bytes) -> list[Frame]:
        self._buf += data
        out: list[Frame] = []
        while True:
            i = self._buf.find(BLE_FRAME_HEADER)
            if i < 0:
                # no header in sight: keep at most the two bytes that could begin one
                del self._buf[:-2]
                return out
            if i:
                del self._buf[:i]
            if len(self._buf) < BLE_FRAME_HEADER_LEN:
                return out
            size = self._buf[6] | (self._buf[7] << 8)
            if size > MAX_FRAME_DATA:
                del self._buf[:3]  # not a real header; look for the next
                continue
            total = BLE_FRAME_HEADER_LEN + size + 1
            if len(self._buf) < total:
                return out
            if self._buf[total - 1] != BLE_FRAME_TRAILER:
                del self._buf[:3]
                continue
            out.append(Frame(self._buf[3], self._buf[4], self._buf[5],
                             bytes(self._buf[BLE_FRAME_HEADER_LEN:total - 1])))
            del self._buf[:total]


def secret_candidates(secret: str) -> list[bytes]:
    """The 8-byte secrets to try for CMD 86, most likely first. Empty if `secret` is not hex.

    No secret at all means a factory-fresh accessory, which accepts eight zero bytes. A short secret
    (the account's is 12 hex digits) is padded with zeros, at the end first and at the start second:
    see the module docstring for why there are two.
    """
    text = (secret or "").strip().lower()
    if not text:
        return [bytes(8)]
    try:
        raw = bytes.fromhex(text)
    except ValueError:
        return []
    if not raw:
        return [bytes(8)]
    if len(raw) > 8:
        return []
    if len(raw) == 8:
        return [raw]
    forms = [raw.ljust(8, b"\x00"), raw.rjust(8, b"\x00")]
    # Last resort: the characters of the account's secret taken as text, the first eight of them.
    ascii_form = text.encode()[:8]
    if len(ascii_form) == 8 and ascii_form not in forms:
        forms.append(ascii_form)
    return forms


def time_sync_payload(now: float | None = None, tz_hours: float | None = None) -> bytes:
    """CMD 84: `00`, seconds since 2000-01-01 UTC as a big-endian signed 32-bit int, UTC offset + 12."""
    moment = time.time() if now is None else now
    hours = local_offset_hours(moment) if tz_hours is None else tz_hours
    seconds = int(moment) - PETKIT_EPOCH_OFFSET
    return bytes([0]) + struct.pack(">i", seconds) + bytes([int(round(hours)) + 12 & 0xFF])


class GattSession:
    """Speaks the accessory's protocol over one `GattLink`."""

    def __init__(self, link: GattLink, *, timeout: float = REQUEST_TIMEOUT) -> None:
        self._link = link
        self._timeout = timeout
        self._assembler = FrameAssembler()
        self._frames: asyncio.Queue[Frame] = asyncio.Queue()
        self._seq = 0
        #: Frames that arrived while we were waiting for a different one (a CTW3's CMD 230 push).
        self.pushed: list[Frame] = []
        link.set_notify(self._on_notify)

    def _on_notify(self, data: bytes) -> None:
        for frame in self._assembler.feed(bytes(data)):
            log.debug("BLE <- cmd %d type %d seq %d %s", frame.cmd, frame.type, frame.seq,
                      frame.data.hex() or "(empty)")
            self._frames.put_nowait(frame)

    async def request(self, cmd: int, payload: bytes = b"", timeout: float | None = None) -> Frame | None:
        """Send one request and wait for the frame answering that command. None on timeout.

        Frames for other commands are kept in `pushed` and not mistaken for the answer: the CTW3
        sends CMD 230 whenever it likes, including between a request and its reply.
        """
        seq = self._seq
        self._seq = (seq + 1) & 0xFF
        log.debug("BLE -> cmd %d seq %d %s", cmd, seq, payload.hex() or "(empty)")
        await self._link.write(raw_ble_frame(cmd, seq, payload))
        loop = asyncio.get_running_loop()
        deadline = loop.time() + (self._timeout if timeout is None else timeout)
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                return None
            try:
                frame = await asyncio.wait_for(self._frames.get(), remaining)
            except asyncio.TimeoutError:
                return None
            if frame.cmd == cmd:
                return frame
            self.pushed.append(frame)

    async def listen(self, seconds: float) -> None:
        """Keep frames the accessory sends on its own for `seconds` (they land in `pushed`)."""
        loop = asyncio.get_running_loop()
        end = loop.time() + seconds
        while (remaining := end - loop.time()) > 0:
            try:
                self.pushed.append(await asyncio.wait_for(self._frames.get(), remaining))
            except asyncio.TimeoutError:
                return

    async def device_info(self, timeout: float = 3.0) -> int | None:
        """CMD 213: the accessory's 8-byte device id (big-endian), None if it did not answer.

        Zero means a factory-fresh accessory, which accepts an all-zero secret; anything else means it has
        been set up (by the PetKit app, or by another integration) and wants the secret written then.
        The reference does this before the secret check, and so do we.
        """
        reply = await self.request(CMD_GET_DEVICE_INFO, timeout=timeout)
        if reply is None or len(reply.data) < 8:
            return None
        return int.from_bytes(reply.data[:8], "big")

    async def verify(self, secret: bytes) -> None:
        """CMD 86. Raises `AuthRejected` unless the accessory answers with a leading `01`."""
        reply = await self.request(CMD_VERIFY, secret)
        if reply is None:
            raise LinkTimeout("the accessory did not answer the secret check")
        if reply.data[:1] != b"\x01":
            log.info("The accessory answered the secret check with %s", reply.data.hex() or "nothing")
            raise AuthRejected("the accessory rejected the pairing secret")

    async def time_sync(self) -> None:
        """CMD 84. A reading is refused until this has been done, so a miss is an error."""
        reply = await self.request(CMD_TIME_SYNC, time_sync_payload())
        if reply is None or reply.data[:1] != b"\x01":
            raise LinkTimeout("the accessory did not accept the time")

    def take_pushed(self) -> list[Frame]:
        out, self.pushed = self.pushed, []
        return out

    async def close(self) -> None:
        """Hang up, bounded, never raising: it runs in `finally` blocks, where a hang or an exception
        would leave the accessory's one connection held."""
        try:
            await asyncio.wait_for(self._link.close(), CLOSE_TIMEOUT)
        except Exception:  # noqa: BLE001 - includes the timeout
            log.warning("Closing the Bluetooth link did not finish cleanly")
