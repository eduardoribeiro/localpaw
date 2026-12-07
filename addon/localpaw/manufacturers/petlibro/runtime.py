"""Petlibro's place in the running application: one object the lifecycle starts and the panel talks to.

Always built (so the panel can say "Petlibro is off"); it starts its broker and service only when enabled.
Nothing here ever returns a credential: `view` is what the panel and the cards get.
"""
from __future__ import annotations

import logging
import os
import time
from datetime import tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from localpaw.manufacturers.petlibro import protocol
from localpaw.manufacturers.petlibro.broker import start_broker
from localpaw.manufacturers.petlibro.policy import Policy
from localpaw.manufacturers.petlibro.service import DeviceState, Service
from localpaw.manufacturers.petlibro.service import run as run_service

log = logging.getLogger(__name__)

#: A device heartbeats about every 90 to 100 s; three missed beats is offline.
ONLINE_SECONDS = 300.0


def resolve_timezone(name: str = "") -> tuple[tzinfo, str]:
    """The zone the devices' clocks follow: the option, else the process's `TZ`, else UTC. Never raises.

    The label says where it came from, and the start-up log prints it: a container that quietly defaults
    to UTC is the way a feeder ends up an hour off.
    """
    from datetime import timezone  # noqa: PLC0415
    for source, value in (("option", name), ("TZ", os.environ.get("TZ", ""))):
        value = (value or "").strip()
        if not value:
            continue
        try:
            return ZoneInfo(value), f"{value} (from the {source})"
        except (ZoneInfoNotFoundError, ValueError, OSError):
            log.warning("Time zone %r (%s) is not known here; trying the next source", value, source)
    return timezone.utc, "UTC (no zone configured)"


class PetlibroRuntime:
    def __init__(self, data_dir: str, port: int, enabled: bool, timezone_name: str = "",
                 on_update: Any = None) -> None:
        self.enabled = enabled
        self.port = port
        self.policy = Policy(f"{data_dir}/petlibro.json")
        self.tz, self.tz_label = resolve_timezone(timezone_name)
        self.service = Service(self.tz, on_update)
        self._broker: Any = None
        self.error = ""

    async def run(self) -> None:
        """Start the broker, serve until cancelled, then stop it. Spawned by the lifecycle when enabled."""
        try:
            self._broker = await start_broker(self.port, self.policy)
        except Exception as exc:  # noqa: BLE001 - a busy port must not take the add-on down
            self.error = f"could not listen on port {self.port}: {exc}"
            log.error("Petlibro %s", self.error)
            return
        log.info("Petlibro enabled: broker on port %d, devices' clocks follow %s", self.port, self.tz_label)
        try:
            await run_service(self.service, "127.0.0.1", self.port, self.policy)
        finally:
            await self._broker.shutdown()
            self._broker = None

    # ---- what the panel may know ---------------------------------------------------------------------------
    def devices(self, now: float | None = None) -> list[dict[str, Any]]:
        """Every enrolled device, seen or not, as plain data. Credentials are not in the policy's view."""
        now = time.time() if now is None else now
        serials = sorted(set(self.policy.enrolled()) | set(self.service.devices))
        out = []
        for serial in serials:
            st: DeviceState | None = self.service.devices.get(serial)
            seen = st.last_seen if st else 0.0
            out.append({
                "serial": serial, "model": protocol.model_for_serial(serial) or "",
                "enrolled": self.policy.is_enrolled(serial),
                "online": bool(st and st.online and now - seen < ONLINE_SECONDS),
                "last_seen": seen or None, "rssi": st.rssi if st else None,
                "software": st.software if st else "", "hardware": st.hardware if st else "",
                "readings": dict(st.readings) if st else {},
            })
        return out

    def view(self) -> dict[str, Any]:
        return {"enabled": self.enabled, "port": self.port, "timezone": self.tz_label,
                "listening": self._broker is not None, "error": self.error,
                "enrolment": self.policy.enrolment(), "devices": self.devices()}

    def enrol(self, serial: str, seconds: float) -> dict[str, Any]:
        if not self.enabled:
            raise ValueError("Petlibro is not turned on (petlibro_enabled)")
        granted = self.policy.open_enrolment(serial, seconds)
        return {"ok": True, "seconds": granted, "enrolment": self.policy.enrolment()}

    def forget(self, serial: str) -> bool:
        self.service.devices.pop(serial, None)
        return self.policy.forget(serial)
