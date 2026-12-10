"""Several Bluetooth proxies behind one backend.

A proxy has a handful of connection slots, and an accessory is only in range of some of the proxies in a
house. `ProxySet` presents any number of `ESPHomeBackend`s as one: a scan hears through all of them at once,
and a connection goes to the proxy that hears the accessory best, falling back to the others when that one
is full, out of range or down. Everything above it (`DirectBLE`, the panel) is unchanged: it still sees
one backend with `status`, `scan`, `connect` and `close`.
"""
from __future__ import annotations

import asyncio
import dataclasses
import logging
from typing import Any

from localpaw.devices.ble.esphome import Advert
from localpaw.devices.ble.gatt import GattLink, LinkError

log = logging.getLogger(__name__)

class ProxiesFailed(LinkError):
    """Every configured proxy tried and none connected. `failures` is `(proxy, reason)` per proxy, in the order tried."""

    def __init__(self, failures: list[tuple[str, str]]) -> None:
        self.failures = failures
        super().__init__("no Bluetooth proxy could connect: " + "; ".join(f"{h}: {m}" for h, m in failures))


#: How long a proxy that is not the last choice gets to connect before the next is tried.
FALLBACK_TIMEOUT = 10.0


class ProxySet:
    name = "esphome"

    def __init__(self, backends: list[Any]) -> None:
        self._backends = list(backends)
        #: Per accessory: the proxies that heard it, strongest first, from the last scan; and the one that
        #: last connected. A connection tries those before the rest.
        self._heard: dict[str, list[int]] = {}
        self._worked: dict[str, int] = {}

    @property
    def backends(self) -> list[Any]:
        return list(self._backends)

    def _label(self, backend: Any) -> str:
        return getattr(backend, "host", "") or "proxy"

    async def status(self) -> dict[str, Any]:
        results = await asyncio.gather(*(b.status() for b in self._backends), return_exceptions=True)
        proxies = []
        for b, r in zip(self._backends, results, strict=True):
            if isinstance(r, BaseException):
                r = {"configured": True, "connected": False, "host": self._label(b), "error": str(r)}
            proxies.append(r)
        up = [p for p in proxies if p.get("connected")]
        out: dict[str, Any] = {"configured": True, "connected": bool(up), "proxies": proxies}
        if len(proxies) == 1:
            out.update({k: v for k, v in proxies[0].items() if k not in ("configured", "connected")})
        elif up:
            out["name"] = ", ".join(str(p.get("name") or p.get("host")) for p in up)
            out["error"] = ""
        else:
            out["error"] = "; ".join(f"{p.get('host')}: {p.get('error')}" for p in proxies)
        return out

    async def scan(self, seconds: float = 8.0) -> list[Advert]:
        """Everything any proxy hears, one entry per address (the strongest signal), tagged with `via`."""
        results = await asyncio.gather(*(b.scan(seconds) for b in self._backends), return_exceptions=True)
        best: dict[str, Advert] = {}
        heard: dict[str, list[tuple[int, int]]] = {}
        errors = []
        for i, (b, r) in enumerate(zip(self._backends, results, strict=True)):
            if isinstance(r, BaseException):
                errors.append(f"{self._label(b)}: {r}")
                continue
            for a in r:
                heard.setdefault(a.address, []).append((a.rssi, i))
                cur = best.get(a.address)
                if cur is None or a.rssi > cur.rssi:
                    best[a.address] = dataclasses.replace(a, via=self._label(b)) if hasattr(a, "via") else a
        if errors and not best and len(errors) == len(self._backends):
            raise LinkError("; ".join(errors))
        for e in errors:
            log.warning("A Bluetooth proxy could not scan: %s", e)
        for mac, items in heard.items():
            self._heard[mac] = [i for _, i in sorted(items, reverse=True)]
        return sorted(best.values(), key=lambda a: a.rssi, reverse=True)

    def _order(self, mac: str) -> list[int]:
        order: list[int] = []
        for i in [self._worked.get(mac), *self._heard.get(mac, []), *range(len(self._backends))]:
            if i is not None and i not in order:
                order.append(i)
        return order

    async def connect(self, mac: str, timeout: float = 20.0) -> GattLink:
        failures = []
        order = self._order(mac)
        for n, i in enumerate(order):
            backend = self._backends[i]
            # A proxy that cannot reach it should not hold up the next one for the full wait.
            wait = timeout if n == len(order) - 1 else min(timeout, FALLBACK_TIMEOUT)
            try:
                link = await backend.connect(mac, wait)
            except LinkError as exc:
                failures.append((self._label(backend), str(exc)))
                log.debug("Proxy %s could not connect to %s: %s", self._label(backend), mac, exc)
                continue
            if self._worked.get(mac) != i:
                log.info("%s is reached through proxy %s", mac, self._label(backend))
            self._worked[mac] = i
            return link
        if len(failures) == 1:
            raise LinkError(failures[0][1])
        raise ProxiesFailed(failures)

    async def close(self) -> None:
        await asyncio.gather(*(b.close() for b in self._backends), return_exceptions=True)
