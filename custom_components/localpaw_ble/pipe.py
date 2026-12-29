"""A plain GATT pipe: connect to an address, write bytes, deliver notifications, hang up.

Nothing here knows a PetKit frame, a secret or a handshake: LocalPaw owns the protocol and this carries bytes
(ADR-0015, route B). The radio (Home Assistant's Bluetooth) is injected, so the logic is tested without Home
Assistant. What made the community clients reliable, and is done here:

* wait (up to the caller's timeout) for a fresh *connectable* advertisement before connecting;
* connect with the service cache, retrying a few times (`radio.connect`);
* pause briefly after enabling notifications, so the accessory is ready for the first write;
* refresh the GATT cache once when the characteristic is missing (a firmware update changes the table).
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any, Protocol

_LOGGER = logging.getLogger(__name__)

#: How often to look for a connectable advertisement while waiting for one.
ADVERT_POLL_SECONDS = 0.5
#: After `start_notify` the accessory needs a moment before it accepts the first write.
NOTIFY_SETTLE_SECONDS = 0.3


class PipeError(Exception):
    """The link could not be opened or broke; the message says why, in words an owner can act on."""


class Radio(Protocol):
    def device(self, address: str) -> Any | None:
        """The current connectable BLE device for `address`, or None if no scanner hears it now."""

    def describe(self, device: Any) -> dict[str, Any]:
        """`{"source": ..., "rssi": ...}` of the scanner that last heard it."""

    async def connect(self, device: Any, name: str, on_disconnect: Callable[[], None]) -> Any:
        """Establish a connection (service cache, retries) and return a bleak-like client."""


class Link:
    """One open connection. `emit(event)` receives `notify` and `closed` events."""

    def __init__(self, client: Any, write_uuid: str, emit: Callable[[dict[str, Any]], None]) -> None:
        self._client = client
        self._write_uuid = write_uuid
        self._emit = emit
        self._closed = False

    @property
    def mtu(self) -> int:
        return int(getattr(self._client, "mtu_size", 23) or 23)

    def lost(self, reason: str = "the accessory disconnected") -> None:
        if not self._closed:
            self._closed = True
            self._emit({"type": "closed", "reason": reason})

    async def write(self, data: bytes) -> None:
        if self._closed:
            raise PipeError("the Bluetooth link is down")
        try:
            await self._client.write_gatt_char(self._write_uuid, data, response=False)
        except Exception as exc:  # noqa: BLE001
            raise PipeError(f"the write failed: {exc}") from exc

    async def close(self) -> None:
        """Hang up. Safe twice, and it never raises."""
        self._closed = True
        try:
            await self._client.disconnect()
        except Exception:  # noqa: BLE001
            _LOGGER.debug("disconnect failed", exc_info=True)


async def _wait_for_device(radio: Radio, address: str, timeout: float) -> Any:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        device = radio.device(address)
        if device is not None:
            return device
        if loop.time() >= deadline:
            raise PipeError(f"Home Assistant's Bluetooth does not hear {address}: no adapter or proxy has a "
                            "connectable advertisement from it. Bring a proxy closer, check it is powered and "
                            "not held by a phone or another proxy")
        await asyncio.sleep(ADVERT_POLL_SECONDS)


async def open_link(radio: Radio, address: str, notify_uuid: str, write_uuid: str, timeout: float,
                    emit: Callable[[dict[str, Any]], None]) -> tuple[Link, dict[str, Any]]:
    """Connect and start listening. Returns the link and what Home Assistant knows about the route."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    device = await _wait_for_device(radio, address, timeout)
    link: Link | None = None

    def on_disconnect() -> None:
        if link is not None:
            link.lost()

    try:
        client = await asyncio.wait_for(radio.connect(device, address, on_disconnect),
                                        max(1.0, deadline - loop.time()))
    except TimeoutError as exc:
        raise PipeError(f"timed out connecting to {address} through Home Assistant's Bluetooth") from exc
    except Exception as exc:  # noqa: BLE001
        raise PipeError(f"could not connect to {address}: {exc}") from exc
    link = Link(client, write_uuid, emit)

    def on_data(_sender: Any, data: bytearray) -> None:
        if not link._closed:  # noqa: SLF001
            emit({"type": "notify", "data": bytes(data).hex()})

    try:
        try:
            await client.start_notify(notify_uuid, on_data)
        except Exception as exc:  # noqa: BLE001
            # A firmware update changes the characteristic table, and a stale cache hides it: refresh once.
            clear = getattr(client, "clear_cache", None)
            if clear is None:
                raise
            _LOGGER.debug("start_notify failed (%s); refreshing the GATT cache once", exc)
            await clear()
            await client.start_notify(notify_uuid, on_data)
    except Exception as exc:  # noqa: BLE001
        await link.close()
        raise PipeError(f"could not listen to the accessory: {exc}") from exc
    await asyncio.sleep(NOTIFY_SETTLE_SECONDS)
    info = dict(radio.describe(device))
    info["mtu"] = link.mtu
    return link, info
