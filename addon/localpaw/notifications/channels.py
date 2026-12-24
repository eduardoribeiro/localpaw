"""Where a message goes. Each channel is the owner's own destination; there is none by default."""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Protocol
from urllib.parse import urlsplit

import aiohttp

log = logging.getLogger(__name__)

TIMEOUT_SECONDS = 10
ATTEMPTS = 3
RETRY_DELAY = 2.0


class Channel(Protocol):
    name: str

    async def send(self, message: dict[str, Any]) -> bool: ...


def valid_url(url: Any) -> bool:
    """Only an `http(s)` URL with a host is a destination."""
    if not isinstance(url, str) or len(url) > 2048:
        return False
    parts = urlsplit(url.strip())
    return parts.scheme in ("http", "https") and bool(parts.hostname)


class Webhook:
    """POSTs the message as JSON. The URL is a secret: it is never logged, only the failure class is."""

    def __init__(self, name: str, url: str, *, retry_delay: float = RETRY_DELAY) -> None:
        self.name = name
        self._url = url.strip()
        self._retry_delay = retry_delay

    async def send(self, message: dict[str, Any]) -> bool:
        timeout = aiohttp.ClientTimeout(total=TIMEOUT_SECONDS)
        for attempt in range(1, ATTEMPTS + 1):
            try:
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    async with session.post(self._url, json=message) as resp:
                        if resp.status < 300:
                            return True
                        failure = f"HTTP {resp.status}"
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
                failure = type(exc).__name__
            log.warning("Notification channel %s failed (%s), attempt %d of %d",
                        self.name, failure, attempt, ATTEMPTS)
            if attempt < ATTEMPTS:
                await asyncio.sleep(self._retry_delay)
        return False


def build(entry: dict[str, Any]) -> Channel | None:
    """A channel from its saved entry, or None for one that is malformed (never raises)."""
    if not isinstance(entry, dict) or entry.get("enabled") is False:
        return None
    name = str(entry.get("name") or entry.get("type") or "channel")[:60]
    if entry.get("type") == "webhook" and valid_url(entry.get("url")):
        return Webhook(name, entry["url"])
    return None
