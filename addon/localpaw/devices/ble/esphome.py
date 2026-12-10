"""A direct Bluetooth link through an ESPHome Bluetooth proxy (`aioesphomeapi`).

An ESPHome device flashed with `bluetooth_proxy: {active: true}` offers its radio over the network: a
client asks it to connect to a Bluetooth address and then reads, writes and listens to GATT
characteristics through it. Home Assistant is one such client; this is another, so LocalPaw can reach a
fountain without a PetKit device relaying for it and without a Bluetooth adapter on its own host.

`aioesphomeapi` is imported lazily, inside the functions that need it: LocalPaw runs without a proxy
configured, and a missing or broken import must cost this feature and nothing else.

What the current library requires, learned from its source and not assumed:

* an **address type** for every connection (it raises without one), which a proxy only knows once it
  has heard the device advertise. `connect` therefore listens briefly first, which also answers the
  question people actually have, "can this proxy see my fountain?", with its signal strength.
* a proxy with **remote caching**, meaning ESPHome 2022.12 or later, and **active connections**, meaning
  `bluetooth_proxy: active: true` in its configuration.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from localpaw.devices.ble.gatt import (
    NOTIFY_UUID,
    SERVICE_UUID,
    WRITE_UUID,
    GattLink,
    LinkError,
)

log = logging.getLogger(__name__)

#: `BluetoothProxyFeature` values from ESPHome's API (`tests/test_ble_esphome.py` checks them against
#: the installed library, so a renumbering cannot slip by).
FEATURE_ACTIVE_CONNECTIONS = 1 << 1
FEATURE_REMOTE_CACHING = 1 << 2

#: Why a scan is refused while LocalPaw does not listen on a proxy.
NOT_LISTENING = ("LocalPaw is not listening on this Bluetooth proxy, so it cannot scan: listening takes the proxy "
                 "from Home Assistant and drops its Bluetooth connections. Add the accessory by its address, or "
                 "turn on `ble_proxy_listen` for a proxy only LocalPaw uses")

#: How long `connect` listens for the device to advertise before giving up on finding it.
DISCOVERY_SECONDS = 4.0
FEATURE_RAW_ADVERTISEMENTS = 1 << 5
#: Address types to try when the proxy has not been heard to say (0 public, 1 random).
ADDRESS_TYPES = (0, 1)
#: A default BLE link carries 20 bytes per write; a longer MTU raises it (MTU - 3 for the ATT header).
DEFAULT_MTU = 23
#: Connecting to the proxy's API must not hold the shared radio lock for ever if the host swallows packets.
API_CONNECT_TIMEOUT = 30.0
#: Hanging up must not either: a dead proxy never answers a disconnect.
RELEASE_TIMEOUT = 10.0
#: Errors that mean the API connection to the proxy itself is gone (it rebooted, the network dropped),
#: as opposed to an error about one Bluetooth device. After one of these the next try starts a fresh
#: connection instead of reusing a dead client.
_API_DOWN = frozenset({"SocketClosedAPIError", "ConnectionNotEstablishedAPIError", "PingFailedAPIError",
                       "TimeoutAPIError", "HandshakeAPIError", "ResolveAPIError", "ResolveTimeoutAPIError"})


def api_is_down(exc: BaseException) -> bool:
    return isinstance(exc, (OSError, asyncio.TimeoutError, TimeoutError)) or type(exc).__name__ in _API_DOWN


def _is_timeout(exc: BaseException) -> bool:
    return isinstance(exc, (asyncio.TimeoutError, TimeoutError)) or type(exc).__name__ == "TimeoutAPIError"


def as_link_error(exc: BaseException, context: str = "") -> LinkError:
    """The library's or the network's exception, as the `LinkError` the rest of LocalPaw handles."""
    if isinstance(exc, LinkError):
        return exc
    text = explain(exc)
    return LinkError(f"{context}: {text}" if context else text)


@dataclass(frozen=True)
class Advert:
    """One Bluetooth device a proxy has heard."""

    address: str          # "AA:BB:CC:DD:EE:FF"
    name: str
    rssi: int
    address_type: int
    via: str = ""       # which proxy heard it, when there are several


def parse_adv_name(data: bytes) -> str:
    """The local name in raw advertisement data (AD types 0x09 complete, 0x08 shortened), or ''."""
    i, name = 0, ""
    while i + 1 < len(data):
        size = data[i]
        if size == 0 or i + 1 + size > len(data):
            break
        kind, body = data[i + 1], data[i + 2:i + 1 + size]
        if kind == 0x09:
            return body.decode(errors="replace")
        if kind == 0x08 and not name:
            name = body.decode(errors="replace")
        i += 1 + size
    return name


def format_mac(address: int) -> str:
    """The proxy's integer address as the colon-separated form the registry stores."""
    text = f"{address:012X}"
    return ":".join(text[i:i + 2] for i in range(0, 12, 2))


def parse_mac(mac: str) -> int:
    return int(mac.replace(":", "").replace("-", ""), 16)


def explain(exc: BaseException) -> str:
    """Turn what the library or the network raised into a sentence somebody can act on."""
    name = type(exc).__name__
    text = str(exc) or name
    if name in ("InvalidEncryptionKeyAPIError", "RequiresEncryptionAPIError", "HandshakeAPIError"):
        return ("the proxy refused the encryption key: check `ble_proxy_key` against the `api: "
                f"encryption: key:` in its ESPHome configuration ({name})")
    if name == "InvalidAuthAPIError":
        return "the proxy rejected the password: check `ble_proxy_password`"
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)) or "Timeout" in name:
        return f"the proxy did not answer in time ({text})"
    if isinstance(exc, OSError):
        return f"cannot reach the proxy: {text}"
    return f"{name}: {text}"


class _EspLink:
    """A `GattLink` over one proxy connection."""

    def __init__(self, client: Any, address: int, write_handle: int, notify_handle: int,
                 mtu: int, on_api_down: Callable[[], None] | None = None) -> None:
        self._client = client
        self._on_api_down = on_api_down
        self._address = address
        self._write_handle = write_handle
        self._notify_handle = notify_handle
        self._chunk = max(20, mtu - 3)
        self._callback: Callable[[bytes], None] | None = None
        self._stop_notify: Callable[[], Any] | None = None
        self._unsub_state: Callable[[], None] | None = None
        self._closed = False
        self.dropped = asyncio.Event()

    def set_notify(self, callback: Callable[[bytes], None]) -> None:
        self._callback = callback

    def _on_data(self, handle: int, data: bytes) -> None:
        if self._callback is not None:
            self._callback(bytes(data))

    def _fail(self, exc: BaseException, what: str) -> LinkError:
        if api_is_down(exc) and self._on_api_down is not None:
            self._on_api_down()
        return as_link_error(exc, what)

    async def start(self) -> None:
        try:
            stop, _remove = await self._client.bluetooth_gatt_start_notify(
                self._address, self._notify_handle, self._on_data)
        except Exception as exc:  # noqa: BLE001
            raise self._fail(exc, "could not listen to the accessory") from exc
        self._stop_notify = stop

    async def write(self, data: bytes) -> None:
        if self._closed or self.dropped.is_set():
            raise LinkError("the Bluetooth link to the accessory is down")
        # Write without response, in pieces that fit one ATT packet. The accessory frames its own
        # stream (`FrameAssembler` does the same on the way in), so splitting is invisible to it.
        try:
            for i in range(0, len(data), self._chunk):
                await self._client.bluetooth_gatt_write(
                    self._address, self._write_handle, data[i:i + self._chunk], False)
        except Exception as exc:  # noqa: BLE001
            raise self._fail(exc, "the write to the accessory failed") from exc

    async def close(self) -> None:
        """Release the Bluetooth slot. Bounded, idempotent, and it never raises."""
        if self._closed:
            return
        self._closed = True
        await _release(self._client, self._address, self._stop_notify, self._unsub_state)


async def _release(client: Any, address: int, stop_notify: Callable[[], Any] | None,
                   unsub: Callable[[], None] | None) -> None:
    """Stop notifications, disconnect from the accessory and forget the callbacks.

    Each step is attempted whatever the others did, the whole thing is bounded by `RELEASE_TIMEOUT` (a
    dead proxy never answers), and nothing raises: this runs in `finally` blocks and during cancellation,
    where an exception would leave the slot held.
    """
    async def steps() -> None:
        if stop_notify is not None:
            try:
                await stop_notify()
            except Exception:  # noqa: BLE001
                log.debug("stopping notifications failed", exc_info=True)
        try:
            await client.bluetooth_device_disconnect(address)
        except Exception:  # noqa: BLE001
            log.debug("disconnecting failed", exc_info=True)
        if unsub is not None:
            try:
                unsub()
            except Exception:  # noqa: BLE001
                pass
    try:
        await asyncio.wait_for(steps(), RELEASE_TIMEOUT)
    except Exception:  # noqa: BLE001 - includes the timeout
        log.warning("Releasing the Bluetooth connection did not finish; the proxy will time it out")


class ESPHomeBackend:
    """Reaches accessories through one ESPHome Bluetooth proxy."""

    name = "esphome"

    def __init__(self, host: str, port: int = 6053, noise_psk: str = "", password: str = "",
                 *, client_factory: Callable[[], Any] | None = None, listen: bool = False) -> None:
        self.host = host
        #: May this backend subscribe to the proxy's advertisements? A proxy has ONE subscriber: a new one
        #: replaces the old and the proxy drops every connection it holds, so subscribing on a proxy Home
        #: Assistant uses cuts Home Assistant's Bluetooth and leaves it with nothing to hear (LPW-142). False
        #: unless the owner said the proxy is LocalPaw's own (`ble_proxy_listen`).
        self.listen = listen
        self.port = int(port or 6053)
        self._psk = noise_psk or None
        self._password = password or None
        self._factory = client_factory or self._default_factory
        self._client: Any = None
        self._flags = 0
        self._proxy_name = ""
        self._types: dict[int, int] = {}
        #: The signal strength (dBm) of the last advertisement heard from an address, for the connect log line.
        self._rssi: dict[int, int] = {}
        self._lock = asyncio.Lock()
        self.last_error = ""

    def _default_factory(self) -> Any:
        from aioesphomeapi import APIClient  # noqa: PLC0415 - lazy on purpose, see the module docstring

        return APIClient(self.host, self.port, self._password, noise_psk=self._psk,
                         client_info="LocalPaw")

    # ---- the API connection to the proxy ----------------------------------------------------------
    def _on_stop(self, expected: bool) -> Any:
        async def stop() -> None:
            self._client = None
            if not expected:
                log.warning("The Bluetooth proxy %s dropped its connection", self.host)
        return stop()

    async def _ensure(self) -> Any:
        async with self._lock:
            if self._client is not None:
                return self._client
            client = self._factory()
            try:
                async def open_api() -> tuple[Any, int]:
                    await client.connect(on_stop=self._on_stop, login=True)
                    info = await client.device_info()
                    return info, info.bluetooth_proxy_feature_flags_compat(client.api_version)
                info, flags = await asyncio.wait_for(open_api(), API_CONNECT_TIMEOUT)
            except Exception as exc:  # noqa: BLE001
                await _quiet_disconnect(client)
                text = explain(exc)
                if text != self.last_error:  # a polling panel must not repeat the same line
                    log.warning("Cannot reach the Bluetooth proxy %s:%d: %s", self.host, self.port, text)
                self.last_error = text
                raise LinkError(self.last_error) from exc
            if not flags & FEATURE_ACTIVE_CONNECTIONS:
                await _quiet_disconnect(client)
                self.last_error = (
                    f"{info.name or self.host} is not an active Bluetooth proxy: add "
                    "`bluetooth_proxy: active: true` to its ESPHome configuration")
                raise LinkError(self.last_error)
            if not flags & FEATURE_REMOTE_CACHING:
                await _quiet_disconnect(client)
                self.last_error = (f"{info.name or self.host} runs an ESPHome older than 2022.12; "
                                   "update it")
                raise LinkError(self.last_error)
            self._client, self._flags, self._proxy_name = client, flags, info.name or self.host
            self.last_error = ""
            log.info("Connected to Bluetooth proxy %s at %s:%d (ESPHome %s, active connections, "
                     "%s advertisements, up to %s connections)", self._proxy_name, self.host, self.port,
                     getattr(info, "esphome_version", "?"),
                     "raw" if flags & FEATURE_RAW_ADVERTISEMENTS else "parsed",
                     getattr(info, "bluetooth_proxy_slots", None) or "?")
            return client

    def _drop_client(self) -> None:
        """Forget the API client so the next operation connects afresh (the proxy rebooted, say)."""
        client, self._client = self._client, None
        if client is not None:
            asyncio.ensure_future(_quiet_disconnect(client))

    def _listen(self, client: Any, on_advert: Callable[[int, str, int, int], None]) -> Callable[[], None]:
        """Hear advertisements as `(address, name, rssi, address_type)`.

        A proxy that supports raw advertisements is asked for those: the parsed form is the legacy one
        and a current proxy may send nothing through it (which looks exactly like an accessory that is
        out of range). The name is read from the raw AD structures, and a name that arrives in a
        separate scan-response packet is kept from the earlier one.
        """
        if self._flags & FEATURE_RAW_ADVERTISEMENTS and hasattr(client, "subscribe_bluetooth_le_raw_advertisements"):
            names: dict[int, str] = {}

            def raw(msg: Any) -> None:
                for adv in msg.advertisements:
                    name = parse_adv_name(bytes(adv.data)) or names.get(adv.address, "")
                    names[adv.address] = name
                    on_advert(adv.address, name, int(adv.rssi), int(adv.address_type))
            return client.subscribe_bluetooth_le_raw_advertisements(raw)

        def parsed(adv: Any) -> None:
            name = adv.name.decode(errors="replace") if isinstance(adv.name, bytes) else str(adv.name or "")
            on_advert(adv.address, name, int(adv.rssi), int(adv.address_type))
        return client.subscribe_bluetooth_le_advertisements(parsed)

    async def status(self) -> dict[str, Any]:
        """Can LocalPaw reach the proxy right now, and what is it. Never raises."""
        try:
            await self._ensure()
        except LinkError as exc:
            return {"configured": True, "connected": False, "host": self.host, "error": str(exc)}
        return {"configured": True, "connected": True, "host": self.host,
                "name": self._proxy_name, "error": "", "listening": self.listen}

    # ---- hearing devices -----------------------------------------------------------------------------
    async def scan(self, seconds: float = 8.0) -> list[Advert]:
        """Every device the proxy hears for `seconds`, strongest first, one entry per address."""
        if not self.listen:
            raise LinkError(NOT_LISTENING)
        client = await self._ensure()
        heard: dict[int, Advert] = {}

        def on_advert(address: int, name: str, rssi: int, addr_type: int) -> None:
            prev = heard.get(address)
            heard[address] = Advert(format_mac(address), name or (prev.name if prev else ""), rssi, addr_type)
            self._types[address] = addr_type

        unsub = self._listen(client, on_advert)
        try:
            await asyncio.sleep(seconds)
        finally:
            unsub()
        log.info("Proxy %s heard %d Bluetooth devices in %.0f s (%s)", self.host, len(heard), seconds,
                 "raw advertisements" if self._flags & FEATURE_RAW_ADVERTISEMENTS else "parsed advertisements")
        return sorted(heard.values(), key=lambda a: a.rssi, reverse=True)

    async def _learn_type(self, client: Any, address: int, seconds: float) -> int | None:
        """The address type of `address`, from the proxy hearing it advertise. None if it did not."""
        if address in self._types:
            return self._types[address]
        if not self.listen:
            return None
        found = asyncio.Event()

        def on_advert(a: int, name: str, rssi: int, addr_type: int) -> None:
            self._types[a] = addr_type
            if a == address:
                self._rssi[a] = rssi
                found.set()

        unsub = self._listen(client, on_advert)
        try:
            await asyncio.wait_for(found.wait(), seconds)
        except asyncio.TimeoutError:
            pass
        finally:
            unsub()
        return self._types.get(address)

    # ---- a connection ------------------------------------------------------------------------------------
    async def connect(self, mac: str, timeout: float = 20.0) -> GattLink:
        client = await self._ensure()
        address = parse_mac(mac)
        learned = await self._learn_type(client, address, DISCOVERY_SECONDS)
        # Home Assistant may hold the proxy's advertisement listener, in which case nothing is heard
        # here even though the accessory is in range. The connection does not need the advert, only the
        # address type, so without one both are tried.
        types = [learned] if learned is not None else list(ADDRESS_TYPES)
        log.info("Connecting to %s through %s (%s)", mac, self._proxy_name,
                 f"heard it at {self._rssi[address]} dBm, address type {learned}"
                 if learned is not None and address in self._rssi
                 else f"heard it, address type {learned}" if learned is not None
                 else "did not hear it advertise, trying both address types" if self.listen
                 else "not listening on this proxy, trying both address types")
        failures = []
        for addr_type in types:
            try:
                return await self._connect_as(client, address, addr_type, mac,
                                              timeout if learned is not None else min(timeout, 12.0))
            except LinkError as exc:
                failures.append(str(exc))
                if self._client is None:  # the API connection itself went away: nothing more to try
                    break
        log.warning("Could not connect to %s through %s: %s", mac, self._proxy_name, failures[-1])
        if learned is None and not self.listen:
            # Not a verdict on range: without listening the proxy's answer goes to whoever listens (Home
            # Assistant, if it uses this proxy), so a time-out here is expected on a shared proxy.
            raise LinkError(f"could not connect to {mac} through {self._proxy_name} ({failures[-1]}). LocalPaw is "
                            "not listening on this proxy (`ble_proxy_listen`). If Home Assistant uses this proxy "
                            "it receives the connection's answer, not LocalPaw; use a proxy Home Assistant does "
                            "not use, or Home Assistant's own Bluetooth")
        if learned is None:
            raise LinkError(f"the proxy {self._proxy_name} did not hear {mac} and could not connect to it "
                            f"blind either ({failures[-1]}). Bring the proxy closer, check the accessory "
                            "is powered and not connected to a phone or another proxy")
        raise LinkError(failures[-1])

    async def _connect_as(self, client: Any, address: int, addr_type: int, mac: str,
                          timeout: float) -> GattLink:
        loop = asyncio.get_running_loop()
        first: asyncio.Future[tuple[bool, int]] = loop.create_future()
        holder: dict[str, Any] = {"link": None, "mtu": DEFAULT_MTU}

        def on_state(connected: bool, mtu: int, error: int) -> None:
            if connected:
                holder["mtu"] = mtu or DEFAULT_MTU
            if not first.done():
                first.set_result((connected, error))
            elif not connected and holder["link"] is not None:
                holder["link"].dropped.set()

        try:
            unsub = await client.bluetooth_device_connect(
                address, on_state, timeout=timeout, feature_flags=self._flags, has_cache=False,
                address_type=addr_type)
        except BaseException as exc:
            # Cancelled or failed mid-connect: the request may already be on the proxy, so ask it to let go.
            await asyncio.shield(_release(client, address, None, None))
            if not isinstance(exc, Exception):
                raise
            # A timeout here is the accessory not answering, not the proxy being gone.
            if api_is_down(exc) and not _is_timeout(exc):
                self._drop_client()
            raise as_link_error(exc, f"could not connect to {mac} through {self._proxy_name}") from exc
        link: _EspLink | None = None
        try:
            services = await client.bluetooth_gatt_get_services(address)
            write_h, notify_h = _find_handles(services)
            link = _EspLink(client, address, write_h, notify_h, holder["mtu"], self._drop_client)
            link._unsub_state = unsub
            holder["link"] = link
            await link.start()
            log.info("Connected to %s through %s (address type %d, MTU %d)", mac, self._proxy_name,
                     addr_type, holder["mtu"])
            return link
        except BaseException as exc:
            # However it ended (an error, or a cancellation), the slot must not stay held.
            await asyncio.shield(_release(client, address, link._stop_notify if link else None, unsub))
            if not isinstance(exc, Exception):
                raise
            if api_is_down(exc):
                self._drop_client()
            raise as_link_error(exc, "could not set up the Bluetooth link") from exc

    async def close(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            await _quiet_disconnect(client)


def _find_handles(services: Any) -> tuple[int, int]:
    """The write and notify handles of the accessory's `0xAAA0` service."""
    for svc in getattr(services, "services", []):
        if str(svc.uuid).lower() != SERVICE_UUID:
            continue
        write = notify = None
        for ch in svc.characteristics:
            uuid = str(ch.uuid).lower()
            if uuid == WRITE_UUID:
                write = ch.handle
            elif uuid == NOTIFY_UUID:
                notify = ch.handle
        if write is not None and notify is not None:
            return write, notify
    raise LinkError("the device has no PetKit service (0xAAA0): it is not a PetKit accessory, or it "
                    "is another model")


async def _quiet_disconnect(client: Any) -> None:
    try:
        await client.disconnect()
    except Exception:  # noqa: BLE001
        log.debug("disconnecting from the proxy failed", exc_info=True)
