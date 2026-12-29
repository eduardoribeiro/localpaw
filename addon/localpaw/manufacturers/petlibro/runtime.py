"""Petlibro's place in the running application: one object the lifecycle starts and the panel talks to.

Always built (so the panel can say "Petlibro is off"); it starts its broker and service only when enabled.
Nothing here ever returns a credential: `view` is what the panel and the cards get.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import urllib.request
import time
from datetime import datetime, timedelta, timezone, tzinfo
from datetime import time as dtime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from localpaw.ai.pets import clean_links
from localpaw.manufacturers.petlibro import (
    audio, conditions, device_settings, display_library, drinks, families, feeds, history, luma, maintenance, migration, pairing, plans, polar, protocol,
    water_cap)
from localpaw.manufacturers.petlibro.broker import start_broker
from localpaw.manufacturers.petlibro.frontdoor import start_frontdoor
from localpaw.manufacturers.petlibro.policy import Policy
from localpaw.manufacturers.petlibro.service import DeviceState, Service
from localpaw.manufacturers.petlibro.service import run as run_service
from localpaw.manufacturers.petlibro.upstream import UpstreamRelay

log = logging.getLogger(__name__)

#: A device heartbeats about every 90 to 100 s; three missed beats is offline.
ONLINE_SECONDS = 300.0

#: A fountain's owner figures: the control Home Assistant and the panel write through -> the setting it keeps (LPW-228).
FOUNTAIN_FIGURES = {"empty_weight": "empty_weight_grams", "low_water_level": "low_water_grams",
                    "min_drink": "min_drink_grams"}


def supervisor_timezone() -> str:
    """Home Assistant's own time zone, from the Supervisor; empty when there is no Supervisor or it says nothing.

    This is the authoritative source inside an add-on: the container's `TZ` is whatever the image happened to
    carry. Never raises, and never blocks start-up for long.
    """
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        return ""
    try:
        req = urllib.request.Request("http://supervisor/info", headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=5) as resp:  # noqa: S310 - the Supervisor's fixed address
            return str((json.loads(resp.read()).get("data") or {}).get("timezone") or "").strip()
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not read Home Assistant's time zone from the Supervisor: %s", exc)
        return ""


def resolve_timezone(name: str = "") -> tuple[tzinfo, str]:
    """The zone the devices' clocks follow: the option, else the process's `TZ`, else UTC. Never raises.

    The label says where it came from, and the start-up log prints it: a container that quietly defaults
    to UTC is the way a feeder ends up an hour off.
    """
    for source, value in (("option", name), ("Home Assistant", supervisor_timezone() if not name else ""),
                          ("TZ", os.environ.get("TZ", ""))):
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
                 on_update: Any = None, reserved_ports: dict[int, str] | None = None,
                 command_log: Any = None, store: Any = None) -> None:
        self.enabled = enabled
        self.port = port
        #: Where custom feed sounds are stored, and the plain-HTTP address of the device API a feeder fetches them from
        #: (`audio.base_of(api_url)`, set when the server is wired). Empty until then: nothing can be pushed.
        self.data_dir = data_dir
        self.audio_base = ""
        self.policy = Policy(f"{data_dir}/petlibro.json")
        #: Feeding plans the owner keeps here. Stored and shown only: nothing sends one to a feeder yet.
        self.plans = plans.PlanStore(f"{data_dir}/petlibro_plans.json")
        self.pet_registry: Any = None
        #: RFID tag -> {"id", "name"} of the pet that owns it, refreshed every tick (`refresh_pets`).
        self.pet_tags: dict[str, dict[str, Any]] = {}
        self.pet_ids: set[int] = set()  # every pet LocalPaw has, tagged or not
        #: The portions Feed now will dispense, per feeder: what Home Assistant's number last said. Not kept across a restart.
        self.portions: dict[str, int] = {}
        # Only an enabled install asks the Supervisor anything.
        self.tz, self.tz_label = resolve_timezone(timezone_name) if enabled else (timezone.utc, "")
        #: Ports the rest of LocalPaw listens on, name by number. Petlibro never takes one of them.
        self._reserved = dict(reserved_ports or {})
        self._extra_update = on_update
        self.service = Service(self.tz, self._updated)
        self.service.command_log = command_log
        #: Shared history (LPW-16): fresh readings go to the event store under a local id issued once per serial.
        self.store = store
        self.history_ids = history.IdStore(f"{data_dir}/petlibro_history_ids.json")
        self.service.on_readings = self._sample
        #: Finished drinks (`water_cap.Tracker`), kept so today's and yesterday's water can be summed.
        self.drinks = drinks.DrinkLog(f"{data_dir}/petlibro_drinks.json")
        #: The dispenses a feeder reported, as it reported them, for the panel's Timeline (LPW-221). Never counted.
        self.feeds = feeds.FeedLog(f"{data_dir}/petlibro_feeds.json")
        self.service.on_feed = self._feed
        self.service.on_drink = self._drink
        #: The visits a Luma finished, so `visits_today` can be summed (LPW-219). Status only; never a count of record.
        self.visits = luma.VisitLog(f"{data_dir}/petlibro_visits.json")
        self.service.on_litter = self._litter
        #: Pairing a collar to a One RFID without the Petlibro app (LPW-223, early beta).
        self.pairing = pairing.Pairing(self.service.send_to, self._link_collar, lambda tag: self.pet_tags.get(tag))
        self.service.on_pairing_reply = self.pairing.on_reply
        #: The plan a feeder holds is known only once it acknowledged the one stored here (LPW-110), so a clock
        #: correction can tell which meals a jump would skip or repeat.
        self.service.planned_feeds = self._planned_feeds
        self.service.plan_wire = self._plan_wire
        self.service.on_plan_acked = lambda serial: self.plans.mark_sent(serial)
        #: Filter life, the cleaning interval and the last cleaning: kept here, the device has none of them.
        self.maintenance = maintenance.MaintenanceStore(f"{data_dir}/petlibro_maintenance.json")
        self.device_settings = device_settings.DeviceSettings(f"{data_dir}/petlibro_devices.json")
        self.display_library = display_library.DisplayLibrary(f"{data_dir}/petlibro_display.json")
        self.service.display_library = self.display_library
        self.service.settings_of = self.device_settings.get
        self._history_tasks: set[asyncio.Task[None]] = set()
        #: Proxy mode (LPW-13): off until the panel turns it on, and it only mirrors and records.
        self.upstream = UpstreamRelay(data_dir, self.policy)
        self.service.mirror = self.upstream.mirror
        self.upstream.deliver = self.service.publish_raw
        #: Home Assistant entities, when there is a publisher (set by `attach_ha`).
        self.ha: Any = None
        #: The shared notification layer (ADR-0019), when the add-on has one (set by `attach_notifier`).
        self.notifier: Any = None
        self._broker: Any = None
        self._door: Any = None
        #: Existing-broker mode (LPW-15): `{host, port, username, password, tls}` of a broker the devices already use, or None
        #: when LocalPaw runs its own. Set by the wiring before `run`; the password never leaves this object.
        self.external: dict[str, Any] | None = None
        self.error = ""

    def attach_ha(self, exporter: Any, publisher: Any = None) -> None:
        """Publish this runtime's devices to Home Assistant through `exporter` (see `ha.PetlibroHA`)."""
        self.ha = exporter
        if publisher is not None:
            async def replay() -> None:
                exporter.reset()
                if not self.enabled:  # switched off: show what is left as unavailable, not frozen at its last value
                    await exporter.mark_offline(self.policy.enrolled())
                await exporter.sync(self.devices())
            publisher.add_replay_hook(replay)

            async def route(topic: str, payload: bytes) -> None:
                await exporter.handle_command(topic, payload, self.command)
            publisher.add_command_route("localpaw/petlibro/", "localpaw/petlibro/+/cmd/+", route)

    def attach_notifier(self, notifier: Any) -> None:
        """Report this runtime's conditions to the shared notification layer on every tick."""
        self.notifier = notifier

    def _notify(self) -> None:
        if self.notifier is None:
            return
        found: list[Any] = []
        for dev in self.devices():
            found.extend(conditions.conditions(dev))
        self.notifier.observe(found)

    def _feed(self, serial: str, fresh: dict[str, Any]) -> None:
        """A decoded dispense: kept in the Timeline's log, and (for a model whose report has run on real hardware) filed in
        the shared history. Only the first sighting of one dispense is filed (`FeedLog` drops a repeat)."""
        now = time.time()
        if not self.feeds.record(serial, fresh, now):
            return
        st = self.service.devices.get(serial)
        row = history.feed_event(st.model if st else protocol.model_for_serial(serial) or "", fresh, now)
        if row is not None:
            self._file(serial, st.model if st else "", row, now)

    def _drink(self, serial: str, drink: dict[str, Any]) -> None:
        now, tag = time.time(), water_cap.best_tag(drink)
        if not self.drinks.record(serial, drink.get("fluctuatingWeight"), drink.get("fluctuatingSeconds"), now, tag,
                                  min_grams=self.device_settings.get(serial).get("min_drink_grams")):
            return
        st = self.service.devices.get(serial)
        pet = self.pet_tags.get(tag) if tag else None
        self._file(serial, st.model if st else "", history.drink_event(drink, tag, now), now,
                   pet_id=pet.get("id") if pet else None)

    def _litter(self, serial: str, event: dict[str, Any]) -> None:
        now = time.time()
        if event.get("type") == "litter_visit":
            self.visits.record(serial, now)
        row = history.litter_event(event, now)
        if row is not None:
            st = self.service.devices.get(serial)
            self._file(serial, st.model if st else luma.MODEL, row, now)

    def _file(self, serial: str, model: str, row: dict[str, Any], now: float, pet_id: Any = None) -> None:
        """Write one report to the shared history without blocking the broker: a task, kept so it is not collected."""
        if self.store is None:
            return
        task = asyncio.get_running_loop().create_task(history.record_event(
            self.store, self.history_ids, serial, model, row, now, pet_id=pet_id if isinstance(pet_id, int) else None))
        self._history_tasks.add(task)
        task.add_done_callback(self._history_tasks.discard)

    def attach_pets(self, registry: Any) -> None:
        """Know the pets (LocalPaw's own, with their photos and profiles) so a tag can be named. A pet owns a tag by
        a link `{manufacturer: "petlibro", ref: <tag>}` in its profile; no second pet store."""
        self.pet_registry = registry

    async def refresh_pets(self) -> None:
        """Re-read which tag belongs to which pet. Never raises: a registry fault leaves the last answer in place."""
        if self.pet_registry is None:
            return
        try:
            rows = await self.pet_registry.all()
        except Exception:  # noqa: BLE001 - a pets fault must not stop Home Assistant syncing
            log.exception("Petlibro could not read the pets")
            return
        tags: dict[str, dict[str, Any]] = {}
        self.pet_ids = {pet["id"] for pet in rows if isinstance(pet.get("id"), int)}
        for pet in rows:
            try:
                links = json.loads(pet.get("links_json") or "[]")
            except (TypeError, ValueError):
                continue
            for link in links if isinstance(links, list) else []:
                if isinstance(link, dict) and link.get("manufacturer") == "petlibro" and link.get("ref"):
                    tags[str(link["ref"])] = {"id": pet.get("id"), "name": str(pet.get("name") or "Unnamed pet")}
        self.pet_tags = tags

    async def migration(self, raw: Any, apply_to: list[str] | None = None, *, overwrite_plans: bool = False,
                        link_pets: bool = False) -> dict[str, Any]:
        """Petlibro Local's data file (`raw`: bytes, text or the parsed object): what importing would do, or, with
        `apply_to` (serials), the import itself. Raises `migration.MigrationError` for a file that is not theirs.
        Plans and upkeep are written to LocalPaw's own stores. Its pets are matched to ours by name; with `link_pets`
        (only when importing) a matched pet gets the collar tag as a `petlibro` link, keeping the links it has. A pet is
        never created. Nothing is sent to a device and nothing returned is a credential."""
        export = migration.parse(raw)
        rows: list[dict[str, Any]] = []
        if self.pet_registry is not None:
            try:
                rows = await self.pet_registry.all()
            except Exception:  # noqa: BLE001 - the report does not need the pets
                log.exception("Petlibro could not read the pets for the migration report")
        today = datetime.now(self.tz).date()
        out = migration.report(export, tz=self.tz, today=today, known_pets=rows,
                               has_plan=lambda serial: self.plans.get(serial) is not None)
        if apply_to is not None:
            out["applied"] = migration.apply(export, apply_to, tz=self.tz, today=today, plan_store=self.plans,
                                             upkeep=self.maintenance, overwrite_plans=overwrite_plans,
                                             settings=self.device_settings)
            out["linked"] = await self._link_pet_tags(out["pets"], rows) if link_pets else []
        return out

    async def pair_collar(self, serial: str, pet_id: Any = None) -> dict[str, Any]:
        """Start pairing the next collar held to a One RFID feeder (`pairing`, early beta). Raises `pairing.PairingError`
        (its text is safe to show) for anything that stops it: another model, a silent feeder, an unknown pet, one already
        running. Returns at once; poll `pair_status`."""
        if not self.enabled:
            raise pairing.PairingError("Petlibro is not turned on")
        if (protocol.model_for_serial(serial) or "") != pairing.MODEL or not self.policy.is_enrolled(serial):
            raise pairing.PairingError("Collar pairing is only available on an enrolled One RFID feeder.")
        st = self.service.devices.get(serial)
        if st is None or not st.online or time.time() - st.last_seen > ONLINE_SECONDS:
            raise pairing.PairingError("The feeder is offline.")
        pid = None
        if pet_id not in (None, "", 0):
            await self.refresh_pets()
            if isinstance(pet_id, bool) or not isinstance(pet_id, int) or pet_id not in self.pet_ids:
                raise pairing.PairingError("Unknown pet.")
            pid = pet_id
        return self.pairing.start(serial, pid)

    def pair_status(self, serial: str) -> dict[str, Any]:
        return self.pairing.status(serial)

    def pair_cancel(self, serial: str, attempt: Any) -> None:
        self.pairing.cancel(serial, attempt)

    async def _link_collar(self, pet_id: int, tag: str) -> dict[str, Any]:
        """After the feeder confirmed: give the pet the tag as a `petlibro` link, if that is still right. The pets are read
        again, as they may have changed while the owner held the collar to the feeder."""
        if self.pet_registry is None:
            return {"pet_linked": False, "pet_note": "no_registry"}
        await self.refresh_pets()
        rows = await self.pet_registry.all()
        row = next((r for r in rows if r.get("id") == pet_id), None)
        if row is None:
            return {"pet_linked": False, "pet_note": "pet_removed"}
        owner = self.pet_tags.get(tag)
        if owner is not None and owner.get("id") != pet_id:
            return {"pet_linked": False, "pet_note": "tag_taken"}
        try:
            links = json.loads(row.get("links_json") or "[]")
        except (TypeError, ValueError):
            links = []
        links = links if isinstance(links, list) else []
        if not any(isinstance(link, dict) and link.get("manufacturer") == "petlibro" and link.get("ref") == tag
                   for link in links):
            links.append({"manufacturer": "petlibro", "ref": tag, "label": "Paired from LocalPaw"})
            try:
                await self.pet_registry.update(pet_id, links_json=json.dumps(clean_links(links)))
            except Exception:  # noqa: BLE001 - say it was not linked rather than that pairing failed
                log.exception("Petlibro could not link a paired collar to a pet")
                return {"pet_linked": False, "pet_note": "save_failed"}
        await self.refresh_pets()
        return {"pet_linked": self.pet_tags.get(tag, {}).get("id") == pet_id}

    async def _link_pet_tags(self, pets: list[dict[str, Any]], rows: list[dict[str, Any]]) -> list[str]:
        """Add each matched pet's Petlibro Local collar tag as a `petlibro` link, keeping every link it already has."""
        by_id = {row.get("id"): row for row in rows}
        linked: list[str] = []
        for pet in pets:
            row = by_id.get(pet.get("pet_id"))
            if not pet.get("matched") or not pet.get("tag") or row is None or self.pet_registry is None:
                continue
            try:
                links = json.loads(row.get("links_json") or "[]")
            except (TypeError, ValueError):
                links = []
            links = links if isinstance(links, list) else []
            if any(isinstance(link, dict) and link.get("manufacturer") == "petlibro" and link.get("ref") == pet["tag"]
                   for link in links):
                continue
            links.append({"manufacturer": "petlibro", "ref": pet["tag"], "label": "From Petlibro Local"})
            try:
                await self.pet_registry.update(row["id"], links_json=json.dumps(clean_links(links)))
                linked.append(pet["name"])
            except Exception:  # noqa: BLE001 - one pet's link failing must not stop the others
                log.exception("Petlibro could not link a tag to a pet")
        await self.refresh_pets()
        return linked

    async def _sample(self, st: DeviceState, fresh: set[str]) -> None:
        await history.record_readings(self.store, self.history_ids, st.serial, st.model, st.readings, fresh)

    async def _updated(self, st: DeviceState) -> None:
        if self._extra_update is not None:
            await self._extra_update(st)
        if self.ha is not None:
            await self.ha.sync(self.devices())

    async def _ha_loop(self) -> None:
        """Offline is the absence of news, so something has to look: re-sync every 30 s."""
        while True:
            await self.refresh_pets()
            await asyncio.sleep(30)
            try:
                self._notify()
            except Exception:  # noqa: BLE001 - a notification fault must not stop Home Assistant syncing
                log.exception("Petlibro notifications could not be evaluated")
            if self.ha is not None:
                await self.ha.sync(self.devices())

    async def run(self) -> None:
        """Start the broker, serve until cancelled, then stop it. Spawned by the lifecycle when enabled.

        Whatever goes wrong here ends this task with a logged reason and touches nothing else: the PetKit
        broker, the panel and the registries are other tasks and carry on.
        """
        if self.external is not None:
            await self._run_existing()
            return
        clash = self._reserved.get(self.port)
        if clash or not 0 < self.port < 65536:
            self.error = (f"petlibro_port {self.port} is already used by {clash}; choose another"
                          if clash else f"petlibro_port {self.port} is not a valid port")
            log.error("Petlibro is not started: %s", self.error)
            return
        # The broker itself listens on loopback only; the public port is the front door, which lets a device that
        # speaks MQTT 3.1 (the Dockstream 2 Cordless does) through to a broker that only speaks 3.1.1.
        try:
            self._broker = await start_broker(0, self.policy, bind="127.0.0.1")
            inner = self._inner_port(self._broker)
            self._door = await start_frontdoor(self.port, inner)
        except Exception as exc:  # noqa: BLE001 - a busy port must not take the add-on down
            self.error = f"could not listen on port {self.port}: {exc}"
            log.error("Petlibro %s", self.error)
            if self._broker is not None:
                await self._broker.shutdown()
                self._broker = None
            return
        log.info("Petlibro enabled: listening on port %d, devices' clocks follow %s", self.port, self.tz_label)
        ticker = asyncio.create_task(self._ha_loop())
        proxy = asyncio.create_task(self.upstream.supervise())
        try:
            await run_service(self.service, "127.0.0.1", inner, self.policy)
        finally:
            await self.pairing.close()
            ticker.cancel()
            proxy.cancel()
            await asyncio.gather(proxy, return_exceptions=True)
            self._door.close()
            await self._door.wait_closed()
            self._door = None
            await self._broker.shutdown()
            self._broker = None

    async def _run_existing(self) -> None:
        """Existing-broker mode: no broker, no port and no front door. LocalPaw is a client of the owner's broker, so
        nothing changes for the devices and nothing LocalPaw does can restart a broker they are connected to. Which
        devices are listened to is the enrolment window (`Policy.enrol_seen`), since that broker authenticated them."""
        ext = self.external or {}
        log.info("Petlibro enabled: joining the existing broker at %s:%s, devices' clocks follow %s",
                 ext.get("host"), ext.get("port"), self.tz_label)
        ticker = asyncio.create_task(self._ha_loop())
        proxy = asyncio.create_task(self.upstream.supervise())
        try:
            await run_service(self.service, str(ext["host"]), int(ext["port"]), self.policy,
                              username=str(ext.get("username") or ""), password=str(ext.get("password") or ""),
                              tls=bool(ext.get("tls")), admit=self.policy.enrol_seen)
        finally:
            await self.pairing.close()
            ticker.cancel()
            proxy.cancel()
            await asyncio.gather(proxy, return_exceptions=True)

    @staticmethod
    def _inner_port(broker: Any) -> int:
        for server in broker._servers.values():  # noqa: SLF001 - amqtt exposes no public address
            for sock in server.instance.sockets:
                return sock.getsockname()[1]
        raise RuntimeError("the Petlibro broker has no listening socket")

    # ---- what the panel may know ---------------------------------------------------------------------------
    def devices(self, now: float | None = None) -> list[dict[str, Any]]:
        """Every enrolled device, seen or not, as plain data. Credentials are not in the policy's view."""
        now = time.time() if now is None else now
        serials = sorted(set(self.policy.enrolled()) | set(self.service.devices))
        out = []
        for serial in serials:
            st: DeviceState | None = self.service.devices.get(serial)
            seen = st.last_seen if st else 0.0
            readings = dict(st.readings) if st else {}
            if self.visits.known(serial):
                readings.update(self.visits.figures(serial, self.tz, now))
            if serial in self.service.trackers or self.drinks.known(serial):
                readings.update(self.drinks.figures(serial, self.tz, now))  # figures roll over at local midnight
            if st is not None and (family := families.family_of(protocol.model_for_serial(serial))) is not None \
                    and family.name == "fountain":
                readings.update(self.maintenance.figures(serial, readings.get("filter_due_ms"), now))
            if (st.model if st else "") in maintenance.FEEDER_UPKEEP_MODELS or \
                    protocol.model_for_serial(serial) in maintenance.FEEDER_UPKEEP_MODELS:
                readings.update(self.maintenance.feeder_figures(serial, now))
            if (pet := self.pet_tags.get(str(readings.get("last_drink_tag") or ""))) is not None:
                readings["last_drink_by"] = pet["name"]
            if readings.get("audio_url"):  # the address stays here; the panel gets only which stored sound it is
                readings["feed_sound"] = audio.name_of(str(readings["audio_url"]))
                readings["has_custom_sound"] = True
            if serial in self.portions:
                readings["feed_portions"] = self.portions[serial]
            if (meals := self.plans.get(serial)) is not None:
                paused = self.plans.is_paused(serial)
                readings["schedules_on"] = not paused
                readings["skip_next"] = any(m.enabled and m.skip_end_ms and m.skip_end_ms > now * 1000 for m in meals)
                if not paused and (nxt := plans.next_meal(meals, self.tz, now)):
                    readings["next_meal_at"] = nxt[0]
            out.append({
                "serial": serial, "model": (st.model if st else "") or protocol.model_for_serial(serial) or "",
                "enrolled": self.policy.is_enrolled(serial),
                "online": bool(st and st.online and now - seen < ONLINE_SECONDS),
                "last_seen": seen or None, "rssi": st.rssi if st else None,
                "software": st.software if st else "", "hardware": st.hardware if st else "",
                "readings": readings,
                "clock_note": st.clock_note if st else "",
                "settings": self.device_settings.get(serial),
                "display_icons": self.display_library.icon_names(), "display_animations": self.display_library.animation_names(),
                # The id its history is filed under (None until it has reported something worth keeping).
                "history_id": self.history_ids.known(serial),
            })
        return out

    def timeline(self, serial: str, day: str | None = None, now: float | None = None) -> dict[str, Any]:
        """One local day of what a device did, newest first: its drinks (with the pet when the tag is a pet's) and the
        dispenses a feeder reported. The day is cut at LOCAL midnight in the zone the add-on resolved, the end of it the next
        midnight localized, never `start + 86400`. Raises `ValueError` for a device that is not enrolled or a bad date."""
        if not self.enabled:
            raise ValueError("Petlibro is not turned on (petlibro_enabled)")
        if not self.policy.is_enrolled(serial):
            raise ValueError("that device is not enrolled")
        now = time.time() if now is None else now
        try:
            date = datetime.fromisoformat(day).date() if day else datetime.fromtimestamp(now, self.tz).date()
        except ValueError as exc:
            raise ValueError("the date is YYYY-MM-DD") from exc
        start = datetime.combine(date, dtime.min, tzinfo=self.tz).timestamp()
        end = datetime.combine(date + timedelta(days=1), dtime.min, tzinfo=self.tz).timestamp()
        events: list[dict[str, Any]] = []
        for drink in self.drinks.between(serial, start, end):
            pet = self.pet_tags.get(drink["tag"]) if drink["tag"] else None
            events.append({"kind": "drink", "ts": drink["ts"], "ml": drink["ml"], "seconds": drink["seconds"],
                           "pet": pet["name"] if pet else None, "tag": None if pet else drink["tag"]})
        for feed in self.feeds.between(serial, start, end):
            events.append({"kind": "feed", **feed})
        events.sort(key=lambda e: e["ts"], reverse=True)
        return {"serial": serial, "date": date.isoformat(), "timezone": self.tz_label, "events": events,
                "note": "As the device reported it, filed when LocalPaw heard it. Not a count."}

    def pets(self, now: float | None = None) -> dict[str, Any]:
        """Who drank, per fountain: each tag seen with its pet (when a pet owns the tag), today's and the last seven days'
        drinks and water, and the last drink. A tag nobody owns is listed with `pet: null`, so it can be given to one."""
        now = time.time() if now is None else now
        fountains = []
        for serial in sorted(set(self.policy.enrolled()) | set(self.service.devices)):
            family = families.family_of(protocol.model_for_serial(serial))
            if family is None or family.category != "fountain":
                continue
            tags = []
            for tag, figures in sorted(self.drinks.by_tag(serial, self.tz, now).items()):
                pet = self.pet_tags.get(tag)
                tags.append({"tag": tag, "pet": pet, **figures})
            if tags:
                fountains.append({"serial": serial, "tags": tags})
        return {"timezone": self.tz_label, "fountains": fountains}

    def view(self) -> dict[str, Any]:
        existing = self.external is not None
        return {"enabled": self.enabled, "port": self.port, "timezone": self.tz_label,
                # In existing-broker mode there is nothing of ours to listen on: it is whether the broker link is up.
                "mode": "existing" if existing else "dedicated",
                "broker": {"host": self.external["host"], "port": self.external["port"]} if existing else None,
                "listening": self.service.connected if existing else self._broker is not None, "error": self.error,
                "enrolment": self.policy.enrolment(), "devices": self.devices() if self.enabled else [],
                "proxy": self.upstream.settings.view()}

    def enrol(self, serial: str, seconds: float, model: str = "") -> dict[str, Any]:
        if not self.enabled:
            raise ValueError("Petlibro is not turned on (petlibro_enabled)")
        granted = self.policy.open_enrolment(serial, seconds, model)
        return {"ok": True, "seconds": granted, "enrolment": self.policy.enrolment()}

    async def command(self, serial: str, control: str, on: Any) -> dict[str, Any]:
        """Set `control` (a switch, the flow mode or its minutes) of an enrolled device. Returns the receipt as plain data."""
        if not self.enabled:
            raise ValueError("Petlibro is not turned on (petlibro_enabled)")
        if not self.policy.is_enrolled(serial):
            raise ValueError("that device is not enrolled")
        if control in maintenance.LOCAL_CONTROLS:
            return await self._maintenance(serial, control, on)
        if control == "clock_threshold":
            return self._clock_threshold(serial, on)
        if control in FOUNTAIN_FIGURES:
            return self._fountain_figure(serial, control, on)
        if control in polar.ALIASES or control in ("polar_unit", "polar_duration"):
            return await self._polar(serial, control, on)
        if control in ("feed_portions", "feed_press", "send_plan_press"):
            return await self._feeding(serial, control, on)
        if control in ("run_schedules", "skip_next"):
            try:
                if control == "run_schedules":
                    return await self.set_paused(serial, not on)
                return await self.set_skip(serial, bool(on))
            except (ValueError, plans.PlanError) as exc:
                return {"state": "rejected", "detail": str(exc), "control": control, "serial": serial}
        return (await self.service.command(serial, control, on)).to_dict()

    def sounds(self) -> dict[str, Any]:
        """`GET /api/petlibro/sounds`: the stored feed sounds, and whether a feeder could fetch one."""
        return {"sounds": audio.listing(self.data_dir), "serving": bool(self.audio_base)}

    async def add_sound(self, name: str, data: bytes) -> dict[str, Any]:
        """Convert and store an upload. Raises `audio.AudioError` (shown to the owner) when it cannot be used."""
        return await audio.save(self.data_dir, name, data)

    def remove_sound(self, name: str) -> bool:
        return audio.delete(self.data_dir, name)

    async def push_sound(self, serial: str, name: str) -> dict[str, Any]:
        """Tell a feeder to play the stored sound `name`, or its own when `name` is empty. Rejected, not raised, for
        anything that is wrong (no such sound, no address, not a feeder that has this), like every other control."""
        def answer(detail: str) -> dict[str, Any]:
            return {"state": "rejected", "detail": detail, "control": "feed_sound", "serial": serial}

        if name:
            try:
                if not os.path.isfile(audio.file_path(self.data_dir, name)):
                    return answer("there is no stored sound by that name")
                url = audio.url_for(self.audio_base, name)
            except audio.AudioError as exc:
                return answer(str(exc))
        else:
            url = ""
        return await self.command(serial, "feed_sound", url)

    def _clock_threshold(self, serial: str, value: Any) -> dict[str, Any]:
        """A feeder's clock threshold (LPW-224): how many seconds off its clock may be before LocalPaw sets it. Kept here;
        nothing is sent. Rejected for a model whose clock is never set."""
        def answer(state: str, detail: str) -> dict[str, Any]:
            return {"state": state, "detail": detail, "control": "clock_threshold", "serial": serial}

        family = families.family_of(protocol.model_for_serial(serial) or "")
        if family is None or not family.corrects_clock(protocol.model_for_serial(serial) or ""):
            return answer("rejected", "only a feeder whose clock LocalPaw sets has a threshold")
        try:
            self.device_settings.update(serial, {"clock_threshold_secs": value})
        except (ValueError, device_settings.SettingsError) as exc:
            return answer("rejected", str(exc))
        return answer("applied", "kept here; nothing is sent to the feeder")

    def _fountain_figure(self, serial: str, control: str, value: Any) -> dict[str, Any]:
        """A fountain's owner figures (empty container, low-water level, smallest drink): kept here, nothing is sent. The
        readings that depend on them are worked out again at once, so the change shows without waiting for a report."""
        def answer(state: str, detail: str) -> dict[str, Any]:
            return {"state": state, "detail": detail, "control": control, "serial": serial}

        family = families.family_of(protocol.model_for_serial(serial) or "")
        if family is None or family.name != "fountain":
            return answer("rejected", "only a fountain has this")
        try:
            self.device_settings.update(serial, {FOUNTAIN_FIGURES[control]: value})
        except (ValueError, device_settings.SettingsError) as exc:
            return answer("rejected", str(exc))
        self.service.rederive(serial)
        return answer("applied", "kept here; nothing is sent to the fountain")

    async def _polar(self, serial: str, control: str, value: Any) -> dict[str, Any]:
        """The Polar's serve, stop, lid and plate buttons (sent through the same path as every control, so they keep its
        rules: never retried, one in flight) and its two local settings, the duration's unit and length (kept here,
        nothing is sent). Rejected, not raised, for a device that is not a Polar."""
        def answer(state: str, detail: str) -> dict[str, Any]:
            return {"state": state, "detail": detail, "control": control, "serial": serial}

        if (protocol.model_for_serial(serial) or "") != polar.MODEL:
            return answer("rejected", "only a Polar has these controls")
        if control in ("polar_unit", "polar_duration"):
            key = "polar_duration_unit" if control == "polar_unit" else "polar_serve_duration"
            try:
                self.device_settings.update(serial, {key: value})
            except (ValueError, device_settings.SettingsError) as exc:
                return answer("rejected", str(exc))
            return answer("applied", "kept here; nothing is sent to the feeder")
        name, argument = polar.ALIASES[control]
        return (await self.service.command(serial, name, argument)).to_dict()

    async def _feeding(self, serial: str, control: str, value: Any) -> dict[str, Any]:
        """The Home Assistant feeding controls. `feed_portions` only remembers the number chosen (nothing is sent);
        `feed_press` dispenses that many portions once, through the same path as the command API, so it keeps that path's
        rules (refused when the feeder is silent or already feeding, never retried); `send_plan_press` sends the stored plan."""
        def answer(state: str, detail: str) -> dict[str, Any]:
            return {"state": state, "detail": detail, "control": control, "serial": serial}

        model = protocol.model_for_serial(serial) or ""
        family = families.family_of(model)
        if family is None or family.category != "feeder":
            return answer("rejected", "only a feeder feeds")
        limit = plans.PORTION_LIMITS.get(model)
        if limit is None:  # the Polar has plates, not portions: nothing here feeds it or sends it a plan
            return answer("rejected", "this model has no known portion range, so it is not fed or given a plan from here")
        if control == "feed_portions":
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= limit:
                return answer("rejected", f"portions are a whole number from 1 to {limit}")
            self.portions[serial] = value
            return answer("applied", "kept here; nothing is sent until Feed now is pressed")
        if control == "send_plan_press":
            try:
                return await self.send_plan(serial)
            except ValueError as exc:
                return answer("rejected", str(exc))
        return (await self.service.command(serial, "feed_now", min(self.portions.get(serial, 1), limit))).to_dict()

    async def _maintenance(self, serial: str, control: str, value: Any) -> dict[str, Any]:
        """Mark cleaned, reset the filter, or change the filter's life or the cleaning interval.

        Only a fountain has these. Resetting the filter is the one that reaches the device (it writes the new due date);
        the rest are kept here, so they answer `applied` and nothing is sent. Never raises for a bad value: it answers
        `rejected` with the reason, like every other control.
        """
        now = time.time()
        family = families.family_of(protocol.model_for_serial(serial))

        def answer(state: str, detail: str, **more: Any) -> dict[str, Any]:
            return {"state": state, "detail": detail, "control": control, "serial": serial, **more}

        item = next((i for i in maintenance.FEEDER_ITEMS if control in (f"mark_{i}", f"{i}_interval")), None)
        if item is not None:
            model = protocol.model_for_serial(serial)
            st = self.service.devices.get(serial)
            if model not in maintenance.FEEDER_UPKEEP_MODELS and (st.model if st else "") not in maintenance.FEEDER_UPKEEP_MODELS:
                return answer("rejected", f"this feeder has no {item} upkeep")
            try:
                if control == f"mark_{item}":
                    self.maintenance.mark_item(serial, item, now)
                    return answer("applied", "recorded here; nothing is sent to the device")
                days = self.maintenance.set_item_interval(serial, item, value)
                return answer("applied", f"{item} interval set to {days} days; kept here")
            except ValueError as exc:
                return answer("rejected", str(exc))
        if family is None or family.name != "fountain":
            return answer("rejected", "only a fountain has filter and cleaning upkeep")
        try:
            if control == "mark_cleaned":
                self.maintenance.mark_cleaned(serial, now)
                detail = "recorded here; nothing is sent to the device"
            elif control == "filter_life":
                detail = f"filter life set to {self.maintenance.set_filter_life(serial, value)} days; kept here"
            elif control == "cleaning_interval":
                detail = f"cleaning interval set to {self.maintenance.set_cleaning_interval(serial, value)} days; kept here"
            else:  # reset_filter: the device's own due date is the source, so it is written there
                due_ms = int((now + self.maintenance.filter_life_days(serial) * 86400) * 1000)
                receipt = (await self.service.command(serial, "filter_due", due_ms)).to_dict()
                if receipt.get("state") not in ("rejected", "failed"):
                    st = self.service.devices.get(serial)
                    if st is not None:  # a firmware that never reports it back would leave the date blank
                        st.readings["filter_due_ms"] = due_ms
                return receipt
        except ValueError as exc:
            return answer("rejected", str(exc))
        return answer("applied", detail)

    def proxy_view(self) -> dict[str, Any]:
        """Proxy mode's settings, sessions, blocked rules and what the cloud has said. No credential is in it."""
        return {"enabled": self.enabled, **self.upstream.view()}

    async def set_proxy(self, mode: Any = None, host: Any = None, port: Any = None) -> dict[str, Any]:
        """Change proxy mode from the panel. Validation happens first; a bad request changes nothing."""
        if not self.enabled:
            raise ValueError("Petlibro is not turned on (petlibro_enabled)")
        self.upstream.settings.update(mode=mode, host=host, port=port)
        await self.upstream.reconcile()
        return self.proxy_view()

    def forget(self, serial: str) -> bool:
        self.service.devices.pop(serial, None)
        self.plans.forget(serial)
        self.device_settings.forget(serial)
        return self.policy.forget(serial)

    async def forget_device(self, serial: str) -> bool:
        """Forget a device and take its entities and retained topics out of Home Assistant (LPW-161)."""
        removed = self.forget(serial)
        if removed and self.ha is not None:
            await self.ha.remove(serial, protocol.model_for_serial(serial) or "")
        return removed

    def _planned_feeds(self, serial: str, start: float, end: float) -> list[tuple[float, int]] | None:
        """The meals in `[start, end]` of the plan the feeder was last told, or None when that is not known."""
        meals = self.plans.get(serial)
        if meals is None or not self.plans.is_sent(serial):
            return None
        if self.plans.is_paused(serial):
            return []  # the feeder holds an empty plan, so no meal is due and none can be skipped by a clock change
        return [(at, plans.plan_id_of(meals, meal) or 0) for at, meal in plans.occurrences(meals, self.tz, start, end)]

    def _plan_wire(self, serial: str) -> list[dict[str, Any]] | None:
        """The stored plan as the feeder takes it, or None when none is stored or it has no enabled meal. While the
        schedules are paused it is an EMPTY list: the stored meals are kept here and the feeder runs none of them."""
        meals = self.plans.get(serial)
        if not meals:
            return None
        if self.plans.is_paused(serial):
            return []
        now = time.time()
        return plans.wire_items(meals, self.tz, datetime.fromtimestamp(now, self.tz).date(), int(now * 1000)) or None

    async def send_plan(self, serial: str) -> dict[str, Any]:
        """Send the stored plan to the feeder, replacing the plan it holds. Explicit: nothing sends it unasked.
        Raises `ValueError` when there is nothing safe to send; otherwise returns the command's receipt."""
        if not self.enabled:
            raise ValueError("Petlibro is not turned on (petlibro_enabled)")
        if not self.policy.is_enrolled(serial):
            raise ValueError("that device is not enrolled")
        items = self._plan_wire(serial)
        if items is None:
            raise ValueError("no plan with an enabled meal is stored for this feeder")
        return (await self.service.send_plan(serial, items, allow_empty=not items)).to_dict()

    async def _push_plan(self, serial: str, undo: Any) -> dict[str, Any]:
        """Send the stored plan after a pause or a skip changed it. The feeder is the only evidence of what it runs, so
        a refusal (silent, busy, broker down) or a failure puts the change back with `undo()`: what Home Assistant shows
        is then what the feeder holds, never a pause it did not hear."""
        receipt = await self.send_plan(serial)
        if receipt.get("state") in ("rejected", "failed"):
            undo()
        return receipt

    def _stored_plan(self, serial: str) -> list[plans.Meal]:
        if not self.enabled:
            raise ValueError("Petlibro is not turned on (petlibro_enabled)")
        if not self.policy.is_enrolled(serial):
            raise ValueError("that device is not enrolled")
        meals = self.plans.get(serial)
        if not meals or not any(m.enabled for m in meals):
            raise ValueError("store a feeding plan with an enabled meal first: pausing erases the feeder's own plan, and "
                             "only a plan kept here can be sent back")
        return meals

    async def set_paused(self, serial: str, paused: bool) -> dict[str, Any]:
        """Pause or resume a feeder's schedules: LocalPaw sends the feeder an empty plan, or the stored one again. The
        stored plan is never changed. Needs a stored plan (see `_stored_plan`); the change stands only if the feeder
        takes it. Returns the receipt."""
        self._stored_plan(serial)
        if self.plans.is_paused(serial) == paused:
            return {"state": "applied", "detail": f"the schedules were already {'paused' if paused else 'running'}",
                    "serial": serial}
        self.plans.set_paused(serial, paused)
        return await self._push_plan(serial, lambda: self.plans.set_paused(serial, not paused))

    async def set_skip(self, serial: str, skip: bool, index: int | None = None) -> dict[str, Any]:
        """Skip the next run of a meal (`index` in the stored order; the next meal due when None), or take every skip
        away. A skip is the end of that run's local day, as the vendor app sets it; the feeder drops it itself once
        it is past. Refused while the schedules are paused. Returns the receipt."""
        meals = self._stored_plan(serial)
        if self.plans.is_paused(serial):
            raise ValueError("the schedules are paused: resume them first")
        now = time.time()
        before = list(meals)
        if skip:
            if index is None:
                if any(m.skip_end_ms and m.skip_end_ms > now * 1000 for m in meals):
                    # "Skip next" while a run is already skipped must not skip the meal after it: a command sent twice
                    # (a retried switch, two automations) would otherwise lose two meals.
                    return {"state": "applied", "detail": "a run is already skipped", "serial": serial}
                nxt = plans.next_meal(meals, self.tz, now)
                if nxt is None:
                    raise ValueError("no meal is due to skip")
                index = meals.index(nxt[1])
            if not 0 <= index < len(meals) or not meals[index].enabled:
                raise ValueError("that meal is not in the plan, or is switched off")
            if meals[index].skip_end_ms and meals[index].skip_end_ms > now * 1000:
                return {"state": "applied", "detail": "that meal's next run is already skipped", "serial": serial}
            end = plans.skip_end_ms(meals[index], self.tz, now)
            if end is None:
                raise ValueError("that meal has no upcoming run")
            self.plans.set_skip(serial, index, end)
        else:
            active = [i for i, m in enumerate(meals) if m.skip_end_ms is not None and (index is None or i == index)]
            if not active:
                return {"state": "applied", "detail": "nothing was skipped", "serial": serial}
            for i in active:
                self.plans.set_skip(serial, i, None)

        def undo() -> None:
            for i, m in enumerate(before):
                if self.plans.get(serial)[i].skip_end_ms != m.skip_end_ms:  # type: ignore[index]
                    self.plans.set_skip(serial, i, m.skip_end_ms)
        return await self._push_plan(serial, undo)

    def plan(self, serial: str, now: float | None = None) -> dict[str, Any]:
        """A feeder's stored plan, its next meal in the local zone, and the fact that it is not on the device."""
        if not self.enabled:
            raise ValueError("Petlibro is not turned on (petlibro_enabled)")
        if not self.policy.is_enrolled(serial):
            raise ValueError("that device is not enrolled")
        meals = self.plans.get(serial)
        paused = self.plans.is_paused(serial)
        nxt = plans.next_meal(meals, self.tz, time.time() if now is None else now) if meals and not paused else None
        return {"serial": serial, "timezone": self.tz_label, "stored": meals is not None, "paused": paused,
                "meals": [m.as_dict() for m in meals or []], "on_device": self.plans.is_sent(serial),
                "next_meal_at": nxt[0] if nxt else None, "next_meal_portions": nxt[1].portions if nxt else None,
                "note": ("The feeder acknowledged this plan; it is what it runs." if self.plans.is_sent(serial) else
                         "Stored here: this plan has not been sent to the feeder (or it has not acknowledged it), "
                         "which runs the plan it already has until it is sent (POST /api/petlibro/plan/send).")}

    def set_plan(self, serial: str, raw: Any) -> dict[str, Any]:
        """Store a feeder's plan. Raises `ValueError` (a `PlanError` for a bad plan). Nothing is sent to the device:
        `send_plan` does that, on its own request."""
        if not self.enabled:
            raise ValueError("Petlibro is not turned on (petlibro_enabled)")
        if not self.policy.is_enrolled(serial):
            raise ValueError("that device is not enrolled")
        model = protocol.model_for_serial(serial) or ""
        family = families.family_of(model)
        if family is None or family.category != "feeder":
            raise plans.PlanError("only a feeder has a feeding plan")
        self.plans.set(serial, plans.parse_meals(model, raw))
        return self.plan(serial)
