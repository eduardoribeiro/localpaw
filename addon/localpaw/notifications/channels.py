"""Where a message goes. Each channel is the owner's own destination; there is none by default.

A destination's URL and token are secrets: they are never logged (only the failure class is), and the settings
API never returns them.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
from typing import Any, Protocol
from urllib.parse import urlsplit

import aiohttp

log = logging.getLogger(__name__)

TIMEOUT_SECONDS = 10
ATTEMPTS = 3
RETRY_DELAY = 2.0
#: The Home Assistant API as the Supervisor proxies it to an add-on. Only reachable with `homeassistant_api: true`.
SUPERVISOR_API = "http://supervisor/core/api"
TYPES = ("webhook", "ntfy", "homeassistant")
#: ntfy priorities by severity: 3 default, 4 high, 5 urgent.
NTFY_PRIORITY = {"info": 3, "warning": 4, "problem": 5}
_SERVICE = re.compile(r"^[a-z0-9_]{1,64}$")


class Channel(Protocol):
    name: str

    async def send(self, message: dict[str, Any]) -> bool: ...


def valid_url(url: Any) -> bool:
    """Only an `http(s)` URL with a host is a destination."""
    if not isinstance(url, str) or len(url) > 2048:
        return False
    parts = urlsplit(url.strip())
    return parts.scheme in ("http", "https") and bool(parts.hostname)


def mask_url(url: Any) -> str:
    """`https://ntfy.sh/…`: enough to recognise a destination, never the topic, path or query that is the secret."""
    if not valid_url(url):
        return ""
    parts = urlsplit(str(url).strip())
    return f"{parts.scheme}://{parts.hostname}" + (f":{parts.port}" if parts.port else "") + "/…"


def service_name(raw: Any) -> str | None:
    """`mobile_app_phone` from `notify.mobile_app_phone` or the bare name; '' for the persistent notification;
    None when it is not a service name."""
    text = str(raw or "").strip().lower()
    if text.startswith("notify."):
        text = text[len("notify."):]
    if not text:
        return ""
    return text if _SERVICE.match(text) else None


#: Services under the `notify` domain that are not a place to send a message to: `send_message` needs an entity (the newer
#: entity-based form) and `persistent_notification` is what an empty service already does.
_NOT_TARGETS = frozenset({"send_message", "persistent_notification"})


def notify_targets(domains: Any) -> list[str]:
    """The `notify.<name>` services Home Assistant offers, as bare names, from its `GET /api/services` answer. Anything that
    is not shaped like that answer gives an empty list (never raises)."""
    if not isinstance(domains, list):
        return []
    names: set[str] = set()
    for entry in domains:
        if not isinstance(entry, dict) or entry.get("domain") != "notify" or not isinstance(entry.get("services"), dict):
            continue
        names.update(n for n in entry["services"] if isinstance(n, str) and n not in _NOT_TARGETS and service_name(n))
    return sorted(names)


async def list_notify_services() -> list[str] | None:
    """The notify services Home Assistant offers to this add-on, or None when it cannot be asked (not the add-on, or Home
    Assistant is not answering). Reads names only; nothing is sent."""
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        return None
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=TIMEOUT_SECONDS)) as session:
            async with session.get(f"{SUPERVISOR_API}/services", headers={"Authorization": f"Bearer {token}"}) as response:
                if response.status != 200:
                    return None
                return notify_targets(await response.json(content_type=None))
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
        log.warning("Could not list Home Assistant's notify services (%s)", type(exc).__name__)
        return None


async def _post(name: str, url: str, *, json: dict[str, Any], headers: dict[str, str] | None = None,
                retry_delay: float = RETRY_DELAY) -> bool:
    """POST JSON, retrying a bounded number of times. Logs the class of a failure, never the URL."""
    timeout = aiohttp.ClientTimeout(total=TIMEOUT_SECONDS)
    for attempt in range(1, ATTEMPTS + 1):
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(url, json=json, headers=headers) as resp:
                    if resp.status < 300:
                        return True
                    failure = f"HTTP {resp.status}"
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
            failure = type(exc).__name__
        log.warning("Notification channel %s failed (%s), attempt %d of %d", name, failure, attempt, ATTEMPTS)
        if attempt < ATTEMPTS:
            await asyncio.sleep(retry_delay)
    return False


class Webhook:
    """POSTs the message as JSON."""

    def __init__(self, name: str, url: str, *, retry_delay: float = RETRY_DELAY) -> None:
        self.name = name
        self._url = url.strip()
        self._retry_delay = retry_delay

    async def send(self, message: dict[str, Any]) -> bool:
        return await _post(self.name, self._url, json=message, retry_delay=self._retry_delay)


class Ntfy:
    """Publishes to an ntfy topic. `url` is the topic URL (`https://ntfy.sh/my-topic`); `token` is optional.

    Published as JSON to the server root, so a title or message with accents or emoji needs no header encoding.
    """

    def __init__(self, name: str, url: str, token: str = "", *, retry_delay: float = RETRY_DELAY) -> None:
        self.name = name
        parts = urlsplit(url.strip())
        self._server = f"{parts.scheme}://{parts.netloc}/"
        self._topic = parts.path.strip("/").split("/")[-1]
        self._token = token.strip()
        self._retry_delay = retry_delay

    async def send(self, message: dict[str, Any]) -> bool:
        body = {"topic": self._topic, "title": str(message.get("title") or "LocalPaw"),
                "message": str(message.get("message") or ""),
                "priority": NTFY_PRIORITY.get(str(message.get("severity")), 3),
                "tags": ["white_check_mark" if message.get("active") is False else "paw_prints"]}
        headers = {"Authorization": f"Bearer {self._token}"} if self._token else None
        return await _post(self.name, self._server, json=body, headers=headers, retry_delay=self._retry_delay)


def home_assistant_available() -> bool:
    """True only as the add-on, where the Supervisor will carry a call to Home Assistant."""
    return bool(os.environ.get("SUPERVISOR_TOKEN"))


class HomeAssistant:
    """A persistent notification in Home Assistant, or a `notify.<service>` the owner names, via the Supervisor.

    The persistent notification is keyed by device and kind, so a condition that comes back updates its card
    instead of stacking another.
    """

    def __init__(self, name: str, service: str = "", *, retry_delay: float = RETRY_DELAY) -> None:
        self.name = name
        self._service = service
        self._retry_delay = retry_delay

    async def send(self, message: dict[str, Any]) -> bool:
        token = os.environ.get("SUPERVISOR_TOKEN")
        if not token:
            log.warning("Notification channel %s needs Home Assistant API access (run as the add-on)", self.name)
            return False
        title, text = str(message.get("title") or "LocalPaw"), str(message.get("message") or "")
        device = message.get("device") or {}
        if self._service:
            url, body = f"{SUPERVISOR_API}/services/notify/{self._service}", {"title": title, "message": text}
        else:
            key = re.sub(r"[^a-z0-9_]", "_", f"localpaw_{device.get('manufacturer')}_{device.get('id')}_{message.get('kind')}".lower())
            url = f"{SUPERVISOR_API}/services/persistent_notification/create"
            body = {"title": title, "message": text, "notification_id": key}
        return await _post(self.name, url, json=body, headers={"Authorization": f"Bearer {token}"},
                           retry_delay=self._retry_delay)


def build(entry: dict[str, Any]) -> Channel | None:
    """A channel from its saved entry, or None for one that is malformed (never raises)."""
    if not isinstance(entry, dict) or entry.get("enabled") is False:
        return None
    name = str(entry.get("name") or entry.get("type") or "channel")[:60]
    kind = entry.get("type")
    if kind == "webhook" and valid_url(entry.get("url")):
        return Webhook(name, entry["url"])
    if kind == "ntfy" and valid_url(entry.get("url")):
        return Ntfy(name, entry["url"], str(entry.get("token") or ""))
    if kind == "homeassistant":
        service = service_name(entry.get("service"))
        if service is not None:
            return HomeAssistant(name, service)
    return None
