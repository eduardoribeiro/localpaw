"""Edge detection, throttling and rules (ADR-0019).

A message is said when a condition *becomes* active, and optionally when it clears. A "due" kind that stays
active repeats at most once a day. What was active when LocalPaw last ran is remembered on disk, so a restart
does not announce it again, and for a short grace after a start nothing is judged cleared or offline: a device
that has not reported yet is not a device that recovered or vanished.
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from localpaw.notifications import channels
from localpaw.notifications.conditions import DEFAULT_KINDS, Condition
from localpaw.utils import jsonio

log = logging.getLogger(__name__)

REPEAT_SECONDS = 24 * 3600
STARTUP_GRACE_SECONDS = 120
MAX_PENDING = 50
#: A condition that stopped being reported is dropped after this long, so a removed device does not stay "active".
STALE_SECONDS = 30 * 24 * 3600


class Notifier:
    """Feed it every manufacturer's conditions on a tick; it keeps the state and delivers what is new."""

    def __init__(self, path: str, *, clock: Callable[[], float] = time.time,
                 grace: float = STARTUP_GRACE_SECONDS,
                 build: Callable[[dict[str, Any]], channels.Channel | None] = channels.build) -> None:
        self._path = path
        self._clock = clock
        self._build = build
        self._started = clock()
        self._grace = grace
        self._pending: set[asyncio.Task[None]] = set()
        data = jsonio.read_json(path, {})
        self.config: dict[str, Any] = data if isinstance(data, dict) else {}
        active = self.config.get("active")
        self._active: dict[str, dict[str, float]] = active if isinstance(active, dict) else {}
        #: Every kind a source has reported since start, so the settings can list what there is to switch.
        self._kinds: set[str] = set()
        # A channel saved by hand (slice 1 had no settings API) has no id yet: give it one so it can be edited.
        entries = [e for e in self.config.get("channels", []) if isinstance(e, dict)] \
            if isinstance(self.config.get("channels"), list) else []
        if any(not e.get("id") for e in entries):
            for e in entries:
                e.setdefault("id", uuid.uuid4().hex[:8])
                e["id"] = e["id"] or uuid.uuid4().hex[:8]
            self._save()

    # -- rules ---------------------------------------------------------------------------------------------------

    def _list(self, name: str) -> set[str]:
        value = self.config.get(name)
        return {str(v) for v in value} if isinstance(value, list) else set()

    def enabled(self, cond: Condition) -> bool:
        if f"{cond.manufacturer}:{cond.device_id}" in self._list("disabled_devices"):
            return False
        if cond.kind in self._list("enabled_kinds"):
            return True
        return cond.kind in DEFAULT_KINDS and cond.kind not in self._list("disabled_kinds")

    def channels(self) -> list[channels.Channel]:
        raw = self.config.get("channels")
        built = [self._build(e) for e in raw] if isinstance(raw, list) else []
        return [c for c in built if c is not None]

    # -- evaluation ----------------------------------------------------------------------------------------------

    def _save(self) -> None:
        self.config["active"] = self._active
        try:
            jsonio.atomic_write_json(self._path, self.config)
        except OSError as exc:
            log.warning("Notification state could not be saved: %s", exc)

    def observe(self, conditions: list[Condition]) -> list[dict[str, Any]]:
        """Update the active set from `conditions` and return the messages to deliver now (also dispatched)."""
        now = self._clock()
        in_grace = now - self._started < self._grace
        notify_cleared = bool(self.config.get("notify_cleared"))
        messages: list[dict[str, Any]] = []
        changed = False
        for cond in conditions:
            self._kinds.add(cond.kind)
            if in_grace and cond.kind == "offline":
                continue
            entry = self._active.get(cond.key)
            if cond.active:
                if not self.enabled(cond):
                    continue
                if entry is None:
                    self._active[cond.key] = {"since": now, "sent": now, "seen": now}
                    messages.append(self._message(cond, now))
                    changed = True
                else:
                    entry["seen"] = now
                    if cond.repeats and now - entry.get("sent", 0) >= REPEAT_SECONDS:
                        entry["sent"] = now
                        messages.append(self._message(cond, now))
                        changed = True
            elif entry is not None and not in_grace:
                del self._active[cond.key]
                changed = True
                if notify_cleared and self.enabled(cond):
                    messages.append(self._message(cond, now))
        stale = [k for k, e in self._active.items() if now - float(e.get("seen", e.get("since", now))) > STALE_SECONDS]
        for key in stale:
            del self._active[key]
            changed = True
        if changed:
            self._save()
        for message in messages:
            self._dispatch(message)
        return messages

    @staticmethod
    def _message(cond: Condition, now: float) -> dict[str, Any]:
        """Name, condition and time only: never a credential, an address or a payload (ADR-0019 §5)."""
        return {
            "title": cond.title, "message": cond.message, "severity": cond.severity.value,
            "kind": cond.kind, "active": cond.active,
            "device": {"manufacturer": cond.manufacturer, "id": cond.device_id, "name": cond.device_name},
            "time": datetime.fromtimestamp(now, timezone.utc).isoformat(),
        }

    # -- delivery ------------------------------------------------------------------------------------------------

    def _dispatch(self, message: dict[str, Any]) -> None:
        targets = self.channels()
        if not targets:
            return
        if len(self._pending) >= MAX_PENDING:
            log.warning("Notification dropped: %d deliveries already waiting", len(self._pending))
            return
        try:
            task = asyncio.get_running_loop().create_task(self._deliver(targets, message))
        except RuntimeError:  # no loop (a test calling observe synchronously): deliver on the next tick instead
            return
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)

    @staticmethod
    async def _deliver(targets: list[channels.Channel], message: dict[str, Any]) -> None:
        results = await asyncio.gather(*(t.send(message) for t in targets), return_exceptions=True)
        for target, result in zip(targets, results, strict=True):
            if result is not True:
                log.warning("Notification %r was not delivered by channel %s", message.get("kind"), target.name)

    async def drain(self) -> None:
        """Wait for deliveries in flight (shutdown, and tests)."""
        if self._pending:
            await asyncio.gather(*self._pending, return_exceptions=True)

    # -- settings (ADR-0019 §6) ----------------------------------------------------------------------------------

    def view(self) -> dict[str, Any]:
        """The settings as the panel may see them. A destination's URL and token never leave: only a masked form
        of the address, and whether a token is set."""
        out: list[dict[str, Any]] = []
        for entry in self._entries():
            out.append({"id": entry.get("id", ""), "type": entry.get("type", ""), "name": entry.get("name", ""),
                        "enabled": entry.get("enabled") is not False, "url": channels.mask_url(entry.get("url")),
                        "token_set": bool(entry.get("token")), "service": entry.get("service", "")})
        kinds = sorted(self._kinds | set(DEFAULT_KINDS) | self._list("enabled_kinds") | self._list("disabled_kinds"))
        return {"channels": out, "notify_cleared": bool(self.config.get("notify_cleared")),
                "enabled_kinds": sorted(self._list("enabled_kinds")),
                "disabled_kinds": sorted(self._list("disabled_kinds")),
                "disabled_devices": sorted(self._list("disabled_devices")),
                "kinds": [{"kind": k, "default": k in DEFAULT_KINDS} for k in kinds],
                "types": list(channels.TYPES), "homeassistant_available": channels.home_assistant_available()}

    def _entries(self) -> list[dict[str, Any]]:
        raw = self.config.get("channels")
        return [e for e in raw if isinstance(e, dict)] if isinstance(raw, list) else []

    def update(self, body: dict[str, Any]) -> None:
        """Validate and save. Raises ValueError with a sentence for the owner and saves nothing when a value is
        not usable. A channel sent without its url or token keeps the stored one (they are never sent back)."""
        new: dict[str, Any] = {}
        if "channels" in body:
            new["channels"] = self._checked_channels(body["channels"])
        for key in ("enabled_kinds", "disabled_kinds", "disabled_devices"):
            if key in body:
                value = body[key]
                if not isinstance(value, list) or len(value) > 200 or not all(
                        isinstance(v, str) and 0 < len(v) <= 120 for v in value):
                    raise ValueError(f"{key} must be a list of names")
                new[key] = sorted(set(value))
        if "notify_cleared" in body:
            if not isinstance(body["notify_cleared"], bool):
                raise ValueError("notify_cleared must be true or false")
            new["notify_cleared"] = body["notify_cleared"]
        self.config.update(new)
        self._save()

    def _checked_channels(self, raw: Any) -> list[dict[str, Any]]:
        if not isinstance(raw, list) or len(raw) > 10:
            raise ValueError("channels must be a list of at most 10")
        stored = {e.get("id"): e for e in self._entries()}
        out: list[dict[str, Any]] = []
        for item in raw:
            if not isinstance(item, dict):
                raise ValueError("each channel must be an object")
            kind = item.get("type")
            if kind not in channels.TYPES:
                raise ValueError(f"a channel's type is one of {', '.join(channels.TYPES)}")
            cid = str(item.get("id") or "") or uuid.uuid4().hex[:8]
            if any(c["id"] == cid for c in out):
                raise ValueError("two channels share an id")
            old = stored.get(cid, {})
            entry: dict[str, Any] = {"id": cid, "type": kind, "enabled": item.get("enabled") is not False,
                                     "name": str(item.get("name") or kind).strip()[:60] or kind}
            if kind in ("webhook", "ntfy"):
                url = str(item.get("url") or "").strip() or str(old.get("url") or "")
                if not channels.valid_url(url):
                    raise ValueError(f"{entry['name']}: the address must be an http:// or https:// URL")
                entry["url"] = url
            if kind == "ntfy":
                token = str(item.get("token") or "").strip()
                entry["token"] = "" if item.get("clear_token") is True else (token or str(old.get("token") or ""))
            if kind == "homeassistant":
                service = channels.service_name(item.get("service"))
                if service is None:
                    raise ValueError(f"{entry['name']}: the notify service is a name like mobile_app_phone, or empty "
                                     "for a Home Assistant notification")
                if not channels.home_assistant_available():
                    raise ValueError(f"{entry['name']}: the Home Assistant channel needs LocalPaw to run as the add-on")
                entry["service"] = service
            out.append(entry)
        return out

    async def send_test(self, channel_id: str) -> bool:
        """Send a test message through one saved channel, whether or not it is enabled. KeyError for an unknown id."""
        entry = next((e for e in self._entries() if e.get("id") == channel_id), None)
        if entry is None:
            raise KeyError(channel_id)
        channel = self._build({**entry, "enabled": True})
        if channel is None:
            return False
        now = self._clock()
        message = {"title": "LocalPaw test", "message": "This is a test notification from LocalPaw.",
                   "severity": "info", "kind": "test", "active": True,
                   "device": {"manufacturer": "localpaw", "id": "test", "name": "LocalPaw"},
                   "time": datetime.fromtimestamp(now, timezone.utc).isoformat()}
        return await channel.send(message) is True
