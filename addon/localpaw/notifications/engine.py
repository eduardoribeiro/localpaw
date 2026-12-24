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
