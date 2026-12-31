"""A direct Bluetooth link through Home Assistant's own Bluetooth (ADR-0015, route B).

An ESPHome Bluetooth proxy answers only the one client that subscribed to it, and on a proxy Home Assistant uses
that client is Home Assistant, so LocalPaw cannot share it. This backend asks Home Assistant to carry the bytes
instead: LocalPaw is a client of HA's WebSocket API and the companion integration (`custom_components/localpaw_ble`,
installed with HACS) opens a plain GATT link through HA's adapters and proxies. Every frame, secret and handshake
stays here (`gatt.py`); the integration knows no PetKit.

Reached as an add-on at `ws://supervisor/core/websocket` with the Supervisor token (`homeassistant_api: true`),
otherwise at the configured Home Assistant URL with a long-lived access token. Neither is ever logged.
"""
from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Callable
from typing import Any

from localpaw.devices.ble.esphome import Advert
from localpaw.devices.ble.gatt import NOTIFY_UUID, WRITE_UUID, LinkError

log = logging.getLogger(__name__)

SUPERVISOR_URL = "ws://supervisor/core/websocket"
NOT_INSTALLED = ("Home Assistant does not have the LocalPaw Bluetooth integration. Install it with HACS "
                 "(custom repository eduardoribeiro/localpaw, category Integration), add it under Settings > "
                 "Devices & services, and try again")
REQUEST_TIMEOUT = 15.0


def websocket_url(url: str) -> str:
    """The WebSocket endpoint of a Home Assistant at `url` (http(s)://host:8123, ws(s)://, or already complete)."""
    url = url.strip().rstrip("/")
    if url.endswith("/websocket"):
        return url
    if url.startswith("https://"):
        url = "wss://" + url[len("https://"):]
    elif url.startswith("http://"):
        url = "ws://" + url[len("http://"):]
    elif not url.startswith(("ws://", "wss://")):
        url = "ws://" + url
    return url + "/api/websocket"


class _HALink:
    """A `GattLink` over one `localpaw_ble/open` subscription."""

    def __init__(self, backend: HomeAssistantBackend, sub: int) -> None:
        self._backend = backend
        self._sub = sub
        self._callback: Callable[[bytes], None] | None = None
        #: Notifications that arrived before anyone listened (a CTW3 pushes its status right after connecting).
        self._early: list[bytes] = []
        self._closed = False
        self.dropped = asyncio.Event()

    def set_notify(self, callback: Callable[[bytes], None]) -> None:
        self._callback = callback
        early, self._early = self._early, []
        for data in early:
            callback(data)

    def _event(self, event: dict[str, Any]) -> None:
        kind = event.get("type")
        if kind == "notify":
            try:
                data = bytes.fromhex(str(event.get("data", "")))
            except ValueError:
                log.debug("Home Assistant sent a notification that is not hex")
                return
            if self._callback is not None:
                self._callback(data)
            elif len(self._early) < 32:
                self._early.append(data)
        elif kind == "closed":
            self.dropped.set()

    async def write(self, data: bytes) -> None:
        if self._closed or self.dropped.is_set():
            raise LinkError("the Bluetooth link to the accessory is down")
        await self._backend._call({"type": "localpaw_ble/write", "link": self._sub, "data": data.hex()})

    async def close(self) -> None:
        """Hang up. Bounded, idempotent, and it never raises."""
        if self._closed:
            return
        self._closed = True
        self._backend._links.pop(self._sub, None)
        try:
            await asyncio.wait_for(self._backend._call({"type": "unsubscribe_events", "subscription": self._sub}), 5)
        except Exception:  # noqa: BLE001
            log.debug("Could not release the Home Assistant Bluetooth link", exc_info=True)


class HomeAssistantBackend:
    name = "homeassistant"
    host = "Home Assistant"

    def __init__(self, url: str = "", token: str = "", session_factory: Callable[[], Any] | None = None) -> None:
        self._url = websocket_url(url) if url.strip() else SUPERVISOR_URL
        self._token = token.strip() or os.environ.get("SUPERVISOR_TOKEN", "")
        self._session_factory = session_factory
        self._session: Any = None
        self._ws: Any = None
        self._reader: asyncio.Task[None] | None = None
        self._next = 0
        self._pending: dict[int, asyncio.Future[Any]] = {}
        self._links: dict[int, _HALink] = {}
        self._lock = asyncio.Lock()
        #: Events of an `open` still waiting for its first `connected` / `failed`.
        self._opening: dict[int, asyncio.Queue[dict[str, Any]]] = {}

    # ---- the WebSocket -------------------------------------------------------------------------------
    async def _ensure(self) -> Any:
        async with self._lock:
            if self._ws is not None and not self._ws.closed:
                return self._ws
            await self._teardown()
            if not self._token:
                raise LinkError("LocalPaw has no way to sign in to Home Assistant: run it as the add-on (with "
                                "Home Assistant API access) or set the Home Assistant URL and an access token")
            import aiohttp  # noqa: PLC0415  (lazy: a broken import costs this feature and nothing else)
            self._session = self._session_factory() if self._session_factory else aiohttp.ClientSession()
            try:
                ws = await asyncio.wait_for(self._session.ws_connect(self._url, heartbeat=30), 10)
                hello = await asyncio.wait_for(ws.receive_json(), 10)
                if hello.get("type") != "auth_required":
                    raise LinkError(f"Home Assistant did not ask for authentication ({hello.get('type')})")
                await ws.send_json({"type": "auth", "access_token": self._token})
                answer = await asyncio.wait_for(ws.receive_json(), 10)
            except LinkError:
                await self._teardown()
                raise
            except Exception as exc:  # noqa: BLE001
                await self._teardown()
                raise LinkError(_unreachable(self._url, exc)) from exc
            if answer.get("type") != "auth_ok":
                await ws.close()
                await self._teardown()
                raise LinkError("Home Assistant refused the access token: check the long-lived access token "
                                "(or, as an add-on, that Home Assistant API access is allowed)")
            self._ws = ws
            self._reader = asyncio.create_task(self._read(ws))
            return ws

    async def _teardown(self) -> None:
        if self._reader is not None and self._reader is not asyncio.current_task():
            self._reader.cancel()
        self._reader = None
        ws, session, self._ws, self._session = self._ws, self._session, None, None
        for closer in (ws, session):
            if closer is not None:
                try:
                    await closer.close()
                except Exception:  # noqa: BLE001
                    pass
        self._fail_all("the connection to Home Assistant was lost")

    def _fail_all(self, reason: str) -> None:
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(LinkError(reason))
        self._pending.clear()
        for link in self._links.values():
            link.dropped.set()
        self._links.clear()
        for queue in self._opening.values():
            queue.put_nowait({"type": "closed", "reason": reason})

    async def _read(self, ws: Any) -> None:
        try:
            async for msg in ws:
                if msg.type != 1:  # aiohttp.WSMsgType.TEXT
                    continue
                data = msg.json()
                mid = data.get("id")
                if data.get("type") == "result" and mid in self._pending:
                    fut = self._pending.pop(mid)
                    if not fut.done():
                        fut.set_result(data)
                elif data.get("type") == "event":
                    event = data.get("event") or {}
                    if mid in self._opening:
                        self._opening[mid].put_nowait(event)
                    elif mid in self._links:
                        self._links[mid]._event(event)  # noqa: SLF001
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.debug("Home Assistant WebSocket reader stopped", exc_info=True)
        finally:
            self._ws = None
            self._fail_all("the connection to Home Assistant was lost")

    async def _send(self, payload: dict[str, Any],
                    opening: asyncio.Queue[dict[str, Any]] | None = None) -> tuple[int, asyncio.Future[Any]]:
        ws = await self._ensure()
        self._next += 1
        mid = self._next
        fut: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._pending[mid] = fut
        if opening is not None:  # registered before the send, so no event can be routed past it
            self._opening[mid] = opening
        await ws.send_json({"id": mid, **payload})
        return mid, fut

    async def _call(self, payload: dict[str, Any], timeout: float = REQUEST_TIMEOUT) -> Any:
        mid, fut = await self._send(payload)
        try:
            data = await asyncio.wait_for(fut, timeout)
        except TimeoutError as exc:
            self._pending.pop(mid, None)
            raise LinkError("Home Assistant did not answer in time") from exc
        if not data.get("success"):
            raise _error_of(data.get("error") or {})
        return data.get("result")

    # ---- the backend interface -----------------------------------------------------------------------
    async def status(self) -> dict[str, Any]:
        """Can LocalPaw reach Home Assistant's Bluetooth right now, and through what. Never raises."""
        try:
            info = await self._call({"type": "localpaw_ble/info"})
        except LinkError as exc:
            return {"configured": True, "connected": False, "host": self.host, "error": str(exc)}
        scanners = [s.get("name") or s.get("source") for s in (info or {}).get("scanners", [])]
        return {"configured": True, "connected": True, "host": self.host, "error": "",
                "name": ", ".join(str(s) for s in scanners) or "no Bluetooth adapter or proxy",
                "integration": (info or {}).get("version", "")}

    async def scan(self, seconds: float = 8.0) -> list[Advert]:
        """What Home Assistant has heard (it listens all the time, so this answers at once)."""
        result = await self._call({"type": "localpaw_ble/scan"})
        return [Advert(str(d["address"]).upper(), str(d.get("name") or ""), int(d.get("rssi") or -127), 0, self.host)
                for d in (result or {}).get("devices", []) if d.get("address")]

    async def connect(self, mac: str, timeout: float = 20.0) -> _HALink:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        mid, fut = await self._send({"type": "localpaw_ble/open", "address": mac.upper(), "notify": NOTIFY_UUID,
                                     "write": WRITE_UUID, "timeout": timeout}, queue)
        try:
            try:
                data = await asyncio.wait_for(fut, timeout + 5)
            except TimeoutError as exc:
                self._pending.pop(mid, None)
                raise LinkError(f"Home Assistant did not answer while connecting to {mac}") from exc
            if not data.get("success"):
                raise _error_of(data.get("error") or {})
            link = _HALink(self, mid)
            self._links[mid] = link
            while True:  # the first event is `connected`; notifications may follow at once
                try:
                    event = await asyncio.wait_for(queue.get(), 5)
                except TimeoutError as exc:
                    raise LinkError("Home Assistant opened the link but never confirmed it") from exc
                if event.get("type") == "closed":
                    raise LinkError(str(event.get("reason") or "the link closed while connecting"))
                if event.get("type") == "connected":
                    log.info("Connected to %s through Home Assistant (%s, %s dBm)", mac,
                             event.get("source") or "its Bluetooth", event.get("rssi"))
                    break
                link._event(event)  # noqa: SLF001
            while not queue.empty():
                link._event(queue.get_nowait())  # noqa: SLF001
            return link
        except BaseException:
            link = self._links.pop(mid, None)
            if link is not None:
                await link.close()
            raise
        finally:
            self._opening.pop(mid, None)

    async def close(self) -> None:
        await self._teardown()


#: What a proxy in front of Home Assistant (the Supervisor, a reverse proxy) answers while Core is not up.
NOT_READY_STATUSES = (502, 503, 504)


def _unreachable(url: str, exc: BaseException) -> str:
    """Why the WebSocket could not be opened, in words. A 502/503/504 means Home Assistant is starting or restarting."""
    status = getattr(exc, "status", None)
    if status in NOT_READY_STATUSES:
        return ("Home Assistant is not ready (it is starting or restarting, answered "
                f"{status}); LocalPaw will try again on the next reading")
    return f"cannot reach Home Assistant at {url}: {exc}"


def _error_of(error: dict[str, Any]) -> LinkError:
    code, message = str(error.get("code") or ""), str(error.get("message") or "")
    if code == "unknown_command":
        return LinkError(NOT_INSTALLED)
    if code == "unauthorized":
        return LinkError("Home Assistant says this access token is not an administrator's: LocalPaw Bluetooth "
                         "commands need an administrator")
    return LinkError(message or code or "Home Assistant refused the request")
