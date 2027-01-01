"""HAPublisher — the add-on's one connection to Home Assistant's MQTT broker.

Everything Home Assistant ever sees about a PetKit device passes through here:
retained discovery configs, retained state and availability, momentary event
entities, per-pet virtual devices, and the reverse direction — HA's writes on
`localpaw/+/cmd/+`, routed back to the device.

Note the two distinct brokers this codebase talks to. The EMBEDDED broker
(`mqtt/broker.py`) is where the physical device connects with its Aliyun
credentials; the HA broker addressed here is usually Mosquitto in a separate
add-on. They are never the same connection, which is why a device command may
have to travel HA broker -> this class -> `mqtt/bridge.py` -> embedded broker.

The connection is treated as unreliable by design: `start()` reconnects
forever, and because a reconnect costs a full rediscovery of every entity of
every device, a single bad command must not be allowed to cause one (see
`ha/command_router.py`).
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import time
from collections.abc import Callable
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from localpaw.devices import defaults
from localpaw.devices.base import Device
from localpaw.devices.bowl_estimate import apply_bowl_estimate
from localpaw.devices.ble.relay_policy import write_blocked_reason
from localpaw.devices.liveness import device_is_stale
from localpaw.devices.registry import DeviceRegistry
from localpaw.ha.categories import (
    get_entities_for_device, get_retired_entities_for_device,
)
from localpaw.ha.command_router import CommandRouter
from localpaw.ha.entities.ble import get_ble_entities
from localpaw.ha.entities.pet import PET_SENSORS
from localpaw.ha.discovery import build_discovery_payload, discovery_topic
from localpaw.http.handlers.feed import feed_schedule_text
from localpaw.devices.state_parsers import apply_consumable_state
from localpaw.events.normalize import MQTT_ENVELOPE_KEYS
from localpaw.manufacturers.petkit.commands import LOCAL_DEFAULTS
from localpaw.utils.jsonio import read_bytes

if TYPE_CHECKING:
    from localpaw.devices.ble import BLEDevice, BLERegistry
    from localpaw.events.store import EventStore
    from localpaw.mqtt.bridge import MQTTBridge
    from localpaw.web.hub import EventHub

log = logging.getLogger(__name__)


class HAPublisher:
    """Publishes devices to Home Assistant over MQTT and applies HA's commands.

    One instance per process, owning one aiomqtt connection to the HA broker.
    Every `publish_*` method is a no-op while that connection is down — losing
    a state update is harmless (the next report re-publishes it, and everything
    that matters is published retained), whereas raising would propagate into
    HTTP handlers and the MQTT bridge that call these from their own paths.

    The other direction — what HA writes back — is `ha/command_router.py`,
    which this class owns, subscribes for and hands its messages to.
    """

    def __init__(self, registry: DeviceRegistry, config: dict[str, Any],
                 ble_registry: BLERegistry | None = None,
                 hub: EventHub | None = None) -> None:
        """Capture the HA broker settings; nothing connects until `start()`.

        Args:
            config: The add-on options dict. Read here: `ha_mqtt_host` (empty
                disables HA publishing entirely), `ha_mqtt_port`,
                `ha_mqtt_user`, `ha_mqtt_pass`, `ha_discovery_prefix` and
                `media_root`. Every key is optional and defaulted, so a bare
                `{}` yields a publisher that starts and immediately opts out.
            ble_registry: Omit when the install has no BLE accessories — the
                BLE `publish_*` methods then simply do nothing.
            hub: Web-panel event hub, notified when the watchdog takes a device
                offline. Optional so the publisher works headless.
        """
        self._registry = registry
        self._replay_hooks: list[Any] = []
        self._routes: list[tuple[str, str, Any]] = []
        self._ble_registry = ble_registry
        self._hub = hub
        #: The camera sidecar, assigned by `main.py` once both exist. Public and
        #: optional rather than a constructor argument, because the publisher is
        #: built before it and works fine headless — with no sidecar the Camera
        #: Stream URL sensor simply stays empty.
        self.go2rtc: Any | None = None
        self._host = config.get("ha_mqtt_host", "localhost")
        self._port = config.get("ha_mqtt_port", 1883)
        self._user = config.get("ha_mqtt_user", "")
        self._password = config.get("ha_mqtt_pass", "")
        self._prefix = config.get("ha_discovery_prefix", "homeassistant")
        self._media_root = config.get("media_root", "/media/petkit")
        self._client = None
        self._connected = False
        #: Set when the broker's address or login changed (the panel, LPW-232): `start` drops the current
        #: connection and opens a new one with the values above.
        self._reconnect = asyncio.Event()
        self._loop_running = False
        self._start_task: asyncio.Task | None = None
        self._commands = CommandRouter(self, registry, ble_registry)
        self._direct_ble: Any = None
        #: The control-availability word last published per accessory, so the
        #: watchdog republishes only on a change. Cleared nowhere on purpose:
        #: `publish_ble_discovery` forces a publish, and runs on every connect.
        self._ble_control_published: dict[int, str] = {}

    @property
    def connected(self) -> bool:
        """Whether entities are actually reaching Home Assistant right now.

        Public because the panel reports it, and it has to be THIS client that
        it reports: the DEVICE-facing bridge's client is up whenever the
        embedded broker is, so an indicator reading that one and labelled
        "Bridge -> HA" answers a different question and stays green with HA
        publishing switched off entirely.
        """
        return bool(self._client and self._connected)

    def reconfigure(self, host: str, port: int, user: str, password: str) -> None:
        """Point publishing at another broker, or with another login, without restarting LocalPaw.

        The connection loop (`start`) reads the values on every attempt, so this drops the current
        connection and lets the loop open the next one. When the loop is not running (publishing was
        never configured, so `start` returned), it is started here. Must be called from the event loop.
        """
        self._host, self._port, self._user, self._password = host, int(port), user, password
        if self._loop_running:
            self._reconnect.set()
        elif host:
            self._start_task = asyncio.get_running_loop().create_task(self.start())

    def settings(self) -> dict[str, Any]:
        """The broker address and login in use now (the password is never part of this)."""
        return {"host": self._host, "port": self._port, "user": self._user, "password_set": bool(self._password)}

    def set_command_sink(self, sink: MQTTBridge) -> None:
        """Wire the MQTT bridge so HA setting changes reach the device in real time."""
        self._commands.set_command_sink(sink)

    def set_direct_ble(self, direct: Any) -> None:
        """Wire the direct Bluetooth manager: accessories on that transport are written through it."""
        self._direct_ble = direct
        self._commands.set_direct_ble(direct)

    async def start(self) -> None:
        """Connect to the HA broker and serve commands, reconnecting forever.

        Returns (instead of looping) only when publishing is disabled outright:
        no `ha_mqtt_host` configured, or aiomqtt missing.
        """
        if not self._host:
            # WARNING, not INFO. Getting this far means HA publishing was wanted
            # — `--no-ha` never constructs a publisher at all — so an empty host
            # is a misconfiguration, and its symptom is the confusing one: the
            # device works, the panel works, and Home Assistant shows nothing.
            # It is the one thing an install with a non-Mosquitto broker has to
            # set, and at INFO it was lost in the startup noise.
            log.warning("No HA MQTT broker configured, so NOTHING will appear in Home "
                        "Assistant. Set the ha_mqtt_host option (plus ha_mqtt_user / "
                        "ha_mqtt_pass if your broker needs them). The Mosquitto add-on "
                        "is detected automatically; any other broker has to be named.")
            return
        try:
            import aiomqtt  # noqa: PLC0415 - optional dependency, probed at use
        except ImportError:
            log.warning("aiomqtt not installed - HA MQTT publishing disabled")
            return

        fails = 0
        self._loop_running = True
        while True:
            self._reconnect.clear()
            try:
                async with aiomqtt.Client(
                    hostname=self._host,
                    port=self._port,
                    username=self._user or None,
                    password=self._password or None,
                    identifier="localpaw",
                ) as client:
                    self._client = client
                    self._connected = True
                    fails = 0
                    log.info("Connected to HA MQTT broker at %s:%d", self._host, self._port)

                    await self._publish_all_discovery()

                    await client.subscribe("localpaw/+/cmd/+")
                    for _, subscription, _ in self._routes:
                        await client.subscribe(subscription)
                    log.info("Subscribed to localpaw/+/cmd/+")

                    # aiomqtt signals a lost connection by raising MqttError out
                    # of the message iterator — that one must reach the handler
                    # below, unlike a per-command failure.
                    consume = asyncio.ensure_future(self._commands.consume_commands(
                        self._routed(client.messages), (aiomqtt.MqttError,)))
                    changed = asyncio.ensure_future(self._reconnect.wait())
                    try:
                        await asyncio.wait({consume, changed}, return_when=asyncio.FIRST_COMPLETED)
                    finally:
                        for task in (consume, changed):
                            if not task.done():
                                task.cancel()
                        await asyncio.gather(consume, changed, return_exceptions=True)
                    if consume.done() and not consume.cancelled():
                        consume.result()  # a lost connection raises here, into the handler below
                    else:
                        self._connected = False
                        log.info("HA MQTT settings changed; reconnecting to %s:%d", self._host, self._port)

            except Exception as e:
                self._connected = False
                fails += 1
                delay = min(60, 5 * fails)
                # Log the first couple failures, then only occasionally — no spam.
                if fails <= 2 or fails % 6 == 0:
                    log.warning("HA MQTT (%s:%d) not reachable (%s); retrying every %ds. "
                                "Check the ha_mqtt_host/user/pass options.",
                                self._host, self._port, e, delay)
                # A change from the panel does not have to wait out the delay.
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(self._reconnect.wait(), delay)

    async def _publish_all_discovery(self) -> None:
        """Re-announce every known device and BLE accessory after a connect.

        HA discards its MQTT entity registry when the broker link drops, so a
        reconnect has to replay all of it — this is why one malformed command
        must never be allowed to force a reconnect.
        """
        for device in self._registry.all():
            await self.publish_discovery(device)
            # The broker may have restarted with us.  Replay a durable
            # telemetry checkpoint, but only when one exists: a legacy device
            # with no report yet must not replace a broker's useful retained
            # state with an empty document.
            if device.state:
                await self.publish_state(device)
            await self.publish_availability(device)
        if self._ble_registry:
            for ble_dev in self._ble_registry.all():
                await self.publish_ble_discovery(ble_dev)
                await self.publish_ble_state(ble_dev)
        for hook in self._replay_hooks:
            try:
                await hook()
            except Exception as exc:  # noqa: BLE001 - one manufacturer's entities must not break the others'
                log.warning("A replay hook failed: %s", exc)

    async def availability_watchdog(self, timeout: int | Callable[[], int],
                                    interval: float | None = None) -> None:
        """Periodically flip stale devices to offline in HA. Runs forever.

        Without this, `device.online` is only ever set True (on contact) and a
        disconnected device would show as available forever with stale sensors.

        Args:
            timeout: Seconds without contact after which a device is stale, or a
                callable returning it, read every round so the panel can change it live.
            interval: Poll period; defaults to half the timeout, clamped to
                15-30s so a long offline_timeout doesn't make the watchdog
                itself the source of the reporting lag.
        """
        fixed_interval = interval
        while True:
            seconds = timeout() if callable(timeout) else timeout
            interval = fixed_interval if fixed_interval is not None else max(15.0, min(30.0, seconds / 2))
            await asyncio.sleep(interval)
            # A change made while we slept counts at once.
            timeout_now = timeout() if callable(timeout) else timeout
            now = time.time()
            for device in self._registry.all():
                if device.online and device_is_stale(device, now, timeout_now):
                    device.online = False
                    device.mqtt_connected = False
                    log.info("Device %d (%s) marked offline (no contact for >%ds)",
                             device.petkit_id, device.device_type, timeout_now)
                    await self.publish_availability(device)
                    if self._hub:
                        self._hub.publish("connect", device.petkit_id,
                                          f"offline (no contact for >{timeout_now}s)")
            # A parent's MQTT session comes and goes in three places (broker
            # connect and disconnect, the heartbeat's iotStatus, the loop
            # above); following it from here keeps all three out of HA's
            # business, at the cost of up to one interval's lag.
            if self._ble_registry:
                for ble_dev in self._ble_registry.all():
                    await self.publish_ble_control_availability(ble_dev)

    async def cancel_pending_writes(self) -> None:
        """Cancel accessory writes still in flight (`CommandRouter`); shutdown only."""
        await self._commands.cancel_ble_writes()

    async def publish_discovery(self, device: Device) -> None:
        """Announce every entity of `device` and rebuild its command index."""
        if not self._client or not self._connected:
            return

        entities = get_entities_for_device(device)
        state_topic = f"localpaw/{device.petkit_id}/state"
        device_name = f"PetKit {device.device_type.upper()} {device.serial_number}"

        # Rebuild the command-routing index for this device.
        self._commands.set_entities(device.petkit_id, entities)

        for entity in entities:
            topic = discovery_topic(entity, device.petkit_id, self._prefix)
            payload = build_discovery_payload(
                entity=entity,
                device_id=device.petkit_id,
                device_type=device.device_type,
                device_name=device_name,
                serial_number=device.serial_number,
                state_topic=state_topic,
            )
            await self._emit(topic, json.dumps(payload), retain=True)

        # A control this model no longer publishes (unsafe, see
        # `CategorySpec.model_retired`): an empty retained config removes it
        # from HA instead of leaving a pressable orphan.
        for entity in get_retired_entities_for_device(device):
            await self._emit(discovery_topic(entity, device.petkit_id, self._prefix),
                             "", retain=True)

        log.info("Published %d discovery configs for %s (id=%d)", len(entities), device.device_type, device.petkit_id)

    async def unpublish_discovery(self, device: Device) -> None:
        """Remove every HA entity of `device` by publishing empty payloads."""
        if not self._client or not self._connected:
            return

        entities = get_entities_for_device(device)
        self._commands.clear_entities(device.petkit_id)

        for entity in entities:
            topic = discovery_topic(entity, device.petkit_id, self._prefix)
            await self._emit(topic, "", retain=True)

        for suffix in ("state", "availability"):
            await self._emit(f"localpaw/{device.petkit_id}/{suffix}", "", retain=True)

        log.info("Unpublished %d discovery configs for %s (id=%d)",
                 len(entities), device.device_type, device.petkit_id)

    async def _routed(self, messages: Any):
        """The message stream the PetKit router sees: other manufacturers' command topics are taken out first."""
        async for message in messages:
            topic = str(message.topic)
            for prefix, _, handler in self._routes:
                if topic.startswith(prefix):
                    if getattr(message, "retain", False):
                        # A retained command would be obeyed again at every reconnect, and one of them may move a
                        # motor. Home Assistant does not retain commands; whatever left this one there is not it.
                        log.warning("Ignored a retained command on %s", topic)
                        break
                    try:
                        await handler(topic, bytes(message.payload or b""))
                    except asyncio.CancelledError:
                        raise
                    except Exception:  # noqa: BLE001 - one bad command must not force a reconnect
                        log.exception("A routed command on %s failed", topic)
                    break
            else:
                yield message

    async def publish_raw(self, topic: str, payload: Any, *, retain: bool = True) -> bool:
        """Publish one message for another manufacturer's entities. Never raises; says whether it went out."""
        return await self._emit(topic, payload, retain=retain)

    def add_command_route(self, prefix: str, subscription: str, handler: Any) -> None:
        """Hand every command message whose topic starts with `prefix` to `handler(topic, payload)` instead of the
        PetKit router, and subscribe to `subscription` for them. Another manufacturer's controls live here."""
        self._routes.append((prefix, subscription, handler))

    def add_replay_hook(self, hook: Any) -> None:
        """Call `hook()` (a coroutine function) after every (re)connect, once discovery is replayed, so other
        manufacturers' entities are announced again when Home Assistant drops its registry."""
        self._replay_hooks.append(hook)

    async def _emit(self, topic: str, payload: Any, *, retain: bool = True) -> bool:
        """Publish one message, never raising. Returns whether it went out.

        Every `publish_*` guards with `if not self._client or not self._connected`
        and then awaited the publish directly, which is a check-then-act: the
        broker can drop between the two. `_connected` is only cleared after
        aiomqtt raises out of the message iterator and `start()`'s `async with`
        unwinds, so there is a real window where the client looks live and the
        publish raises `MqttError`. Restart the Mosquitto add-on and a
        `dev_event_report` arriving in that window reached `publish_state` and
        turned into an HTTP 500 at the DEVICE, which then retried forever —
        exactly what this class's docstring promises cannot happen.

        A failure also drops `_connected` here, so the rest of a fan-out (a
        discovery pass is one publish per entity) stops immediately instead of
        raising once per entity; `start()`'s retry loop owns reconnection.
        """
        client = self._client
        if not client or not self._connected:
            return False
        try:
            await client.publish(topic, payload, retain=retain)
            return True
        except Exception as e:
            self._connected = False
            log.warning("HA MQTT publish to %s failed (%s); pausing until reconnect", topic, e)
            return False

    async def publish_state(self, device: Device) -> None:
        """Publish the device's full state document (retained, one topic)."""
        if not self._client or not self._connected:
            return

        state_topic = f"localpaw/{device.petkit_id}/state"
        state_data = self._build_state(device)
        await self._emit(state_topic, json.dumps(state_data), retain=True)

    async def publish_availability(self, device: Device) -> None:
        """Publish `online`/`offline` for every entity of the device."""
        if not self._client or not self._connected:
            return

        topic = f"localpaw/{device.petkit_id}/availability"
        payload = "online" if device.online else "offline"
        await self._emit(topic, payload, retain=True)

    async def publish_event(self, device: Device, entity_suffix: str, event_type: str,
                            attrs: dict | None = None) -> None:
        """Fire an HA `event` entity (momentary, so explicitly NOT retained).

        A retained event would re-fire on every HA restart, which for a toilet
        visit or an error would look like the thing just happened again.

        HA's event platform reads the payload as a JSON object: `event_type`
        is validated against the discovery config's `event_types`, and every
        OTHER key becomes an attribute of the fired event, visible in the
        logbook and stored by the recorder. So `attrs` should be the event's
        decoded `content` (weight, error text, ...), never the raw MQTT
        `params`: those carry the transport envelope, including `XDevice`, the
        signed request credential. The envelope is stripped here as well —
        same rule as merging `params` into `device.state`, enforced at the one
        place the payload is built.
        """
        if not self._client or not self._connected:
            return
        topic = f"localpaw/{device.petkit_id}/event/{entity_suffix}"
        doc = {k: v for k, v in (attrs or {}).items()
               if k not in MQTT_ENVELOPE_KEYS}
        # Written last: a device-supplied content key named `event_type` must
        # not override the type HA validates.
        doc["event_type"] = event_type
        await self._emit(topic, json.dumps(doc), retain=False)

    async def publish_media_ready(self, device: Device, media: dict | None) -> None:
        """Push a freshly-processed file (media/pipeline.py) to HA: the raw
        JPEG bytes for a snapshot (`image` entity, self-contained — no
        reachable-URL scheme needed), and/or the media path (relative to the
        HA media root) for a clip (`sensor` state).

        Args:
            media: An EventStore media row, or None. Anything that isn't a
                `ready` row with a `media_path` is ignored, so callers can pass
                a pipeline result straight through without pre-checking it.
        """
        if not self._client or not self._connected or not media:
            return
        if media.get("status") != "ready" or not media.get("media_path"):
            return

        path = media["media_path"]
        category = media.get("category")

        # Categories are media *roles* (see events/ingest.py). Snapshot roles
        # are the still images: the per-event poster and the waste gallery.
        if category in ("eventImage", "wasteCheck"):
            # Snapshots run to a few MB and arrive in bursts (the waste gallery
            # is ~5 photos per cleaning), so the read goes off the event loop.
            try:
                data = await asyncio.to_thread(read_bytes, path)
            except OSError as e:
                log.warning("Could not read media file for HA snapshot push (%s): %s", path, e)
            else:
                topic = f"localpaw/{device.petkit_id}/last_snapshot"
                await self._emit(topic, data, retain=True)

        # ...and the clip roles are the playable videos. `cloudDouble` is
        # excluded on purpose: it's a low-res duplicate of fullVideo, so it
        # would keep overwriting Last Clip with the worse copy.
        if category in ("fullVideo", "dynamicVideo", "highLight"):
            device.state["lastClipPath"] = self._relative_media_path(path)
            await self.publish_state(device)

    # --- per-pet virtual devices -------------------------------------------

    def _pet_identifiers(self, pet_id: int) -> list[str]:
        """HA device identity for a pet — a namespace of its own.

        Pet ids and device ids are independent counters, so `petkit_1` could
        mean either; the `petkit_pet_` prefix keeps them from colliding.
        """
        return [f"petkit_pet_{pet_id}"]

    async def publish_pet_discovery(self, pet: dict) -> None:
        """Announce a pet as its own virtual HA device (see ai/pets.py)."""
        if not self._client or not self._connected:
            return
        identifiers = self._pet_identifiers(pet["id"])
        state_topic = f"localpaw/pet/{pet['id']}/state"
        avail_topic = f"localpaw/pet/{pet['id']}/availability"

        for entity in PET_SENSORS:
            topic = discovery_topic(entity, pet["id"], self._prefix, identifiers=identifiers)
            payload = build_discovery_payload(
                entity=entity, device_id=pet["id"], device_type="pet",
                device_name=pet["name"], serial_number=f"pet-{pet['id']}",
                state_topic=state_topic, identifiers=identifiers,
                availability_topic=avail_topic,
            )
            await self._emit(topic, json.dumps(payload), retain=True)

        await self._emit(avail_topic, "online", retain=True)
        log.info("Published %d discovery configs for pet %r (id=%d)",
                 len(PET_SENSORS), pet["name"], pet["id"])

    async def publish_pet_state(self, pet: dict, store: EventStore) -> None:
        """Publish a pet's visit statistics, derived from the event store.

        Unlike a device, a pet has no state of its own — every value here is
        recomputed from recorded events, so this has to be called whenever a
        pet-attributed event lands.
        """
        if not self._client or not self._connected:
            return
        stats = await store.pet_visit_stats(pet["id"])

        last_device_used = ""
        if stats.get("last_device_id") is not None:
            dev = self._registry.get(stats["last_device_id"])
            if dev:
                last_device_used = f"{dev.device_type.upper()} {dev.serial_number}".strip()

        last_visit_iso = None
        if stats.get("last_visit_ts"):
            last_visit_iso = datetime.fromtimestamp(stats["last_visit_ts"], tz=timezone.utc).isoformat()

        state = {
            "state": {
                "lastVisit": last_visit_iso,
                "visitsToday": stats.get("visits_today", 0),
                "lastVisitWeight": stats.get("last_visit_weight"),
                "lastVisitDuration": stats.get("last_visit_duration"),
                "lastDeviceUsed": last_device_used,
            }
        }
        topic = f"localpaw/pet/{pet['id']}/state"
        await self._emit(topic, json.dumps(state), retain=True)

    def _relative_media_path(self, path: str) -> str:
        """Path as HA's media browser addresses it: relative to the media root.

        Falls back to the absolute path when the two live on different drives
        (`relpath` raises ValueError on Windows in that case) — a wrong-looking
        sensor value beats an exception on the media pipeline's path.
        """
        try:
            return os.path.relpath(path, self._media_root)
        except ValueError:
            return path

    # --- BLE accessories (K3 Pura Air spray, W5 fountain) -----------------

    async def publish_ble_discovery(self, ble_dev: BLEDevice) -> None:
        """Announce a BLE accessory as its own HA device.

        A BLE accessory has no MQTT session of its own — its data is relayed by
        the WiFi device it is linked to — but it gets a separate HA device so
        its battery/consumables don't masquerade as the parent's.
        """
        if not self._client or not self._connected:
            return
        entities = get_ble_entities(ble_dev.ble_type)
        # Same routing table a real device gets. Without it every command
        # published to an accessory's topic was dropped as "unknown entity",
        # which is how the accessories stayed read-only long after they had
        # switches.
        self._commands.set_entities(ble_dev.petkit_id, entities)
        state_topic = f"localpaw/{ble_dev.petkit_id}/state"
        device_name = f"PetKit {ble_dev.ble_type.upper()} {ble_dev.serial_number}".strip()
        for entity in entities:
            topic = discovery_topic(entity, ble_dev.petkit_id, self._prefix)
            payload = build_discovery_payload(
                entity=entity,
                device_id=ble_dev.petkit_id,
                device_type=ble_dev.ble_type,
                device_name=device_name,
                serial_number=ble_dev.serial_number,
                state_topic=state_topic,
                control_availability_topic=self._ble_control_topic(ble_dev),
            )
            await self._emit(topic, json.dumps(payload), retain=True)
        if entities:
            await self._emit(f"localpaw/{ble_dev.petkit_id}/availability", "online", retain=True)
            await self.publish_ble_control_availability(ble_dev, force=True)
            log.info("Published %d discovery configs for BLE %s (id=%d)",
                     len(entities), ble_dev.ble_type, ble_dev.petkit_id)

    @staticmethod
    def _ble_control_topic(ble_dev: BLEDevice) -> str:
        return f"localpaw/{ble_dev.petkit_id}/control_availability"

    async def publish_ble_control_availability(self, ble_dev: BLEDevice, *,
                                               force: bool = False) -> None:
        """Grey an accessory's controls in HA while its parent cannot pass a write on.

        The sensors keep the accessory's own availability: an ESP32 parent on
        HTTP still relays readings (`devices/ble/relay_policy.py`). Only the
        settable entities subscribe to this topic as well, so a fountain behind
        a D4 shows its battery and filter and offers no switch that would snap
        back. The entity keys and unique ids are unchanged.
        """
        if not self._client or not self._connected:
            return
        if ble_dev.transport == "direct":
            # No parent to wait for: its controls are as available as the Bluetooth proxy is configured.
            direct = self._direct_ble
            word = "online" if direct is not None and direct.enabled else "offline"
        else:
            parent = self._registry.get(ble_dev.link_with) if ble_dev.link_with else None
            word = "offline" if write_blocked_reason(parent) else "online"
        if not force and self._ble_control_published.get(ble_dev.petkit_id) == word:
            return
        if await self._emit(self._ble_control_topic(ble_dev), word, retain=True):
            self._ble_control_published[ble_dev.petkit_id] = word

    async def publish_ble_state(self, ble_dev: BLEDevice) -> None:
        """Publish a BLE accessory's state document (retained)."""
        if not self._client or not self._connected:
            return
        topic = f"localpaw/{ble_dev.petkit_id}/state"
        await self._emit(topic, json.dumps(ble_dev.state or {}), retain=True)

    def _build_state(self, device: Device) -> dict[str, Any]:
        """Assemble the one state document every entity template reads.

        Returns:
            ``{"state": {...device telemetry...}, "settings": {...},
            "schedule": "<json string>", "feed_schedule": "<json string>",
            "capabilities": {name: bool}, "local": {...}}``. The two schedules
            are JSON *strings* on purpose: they back `text` entities, whose
            value is a string. The top-level keys are exactly the first segment
            of every EntityDef.value_path.

    `local` holds the controls that never leave this add-on -- today the
    per-hopper portion counts a dual-hopper feed reads
    (`ha/commands.py::LOCAL_VALUE_PREFIX`). It is published like anything else
    because an HA `number` has to read its own value back; what makes it
    different is only that nothing writes it to the device.

    A consumable countdown is recomputed HERE rather than only when a report
    arrives, for two reasons: it decrements with the calendar, so a device that
    goes quiet for three days would otherwise serve a three-day-stale number,
    and the N50's countdown has no device input at all -- it would read unknown
    until the next contact even though the date is sitting in config.
        """
        apply_consumable_state(device)
        apply_bowl_estimate(device)  # a time-based figure: recomputed at publish, like the countdowns
        state = device.state or {}
        # Derived here for the same reason the consumable countdown is: it
        # depends on things no state report carries — the device's IP, whether it
        # is actually serving a stream, and whether the sidecar is up — so
        # computing it only when a report arrives would leave it stale after any
        # of them changed.
        #
        # This is the RTSP URL and never the device's own FLV one. Home Assistant
        # opens whatever it is given with PyAV, and the FLV segfaults libav and
        # restarts the whole of HA (see `media/go2rtc.py`). Handing that address
        # to an HA entity would be handing over the crash.
        rtsp = self.go2rtc.stream_url_for(device) if self.go2rtc else ""
        if rtsp:
            state["streamUrl"] = rtsp
        else:
            state.pop("streamUrl", None)
        # Defaults MERGED UNDER what is stored, not substituted for it. A
        # settings write records only the field it changed, so substituting
        # made the first change to any setting the moment every OTHER
        # switch/number/select on that device went "unknown" — the stored dict
        # had exactly one key and the defaults were no longer consulted.
        settings = {**defaults.default_settings(device),
                    **(device.config.get("settings") or {})}
        # `schedule`/`feed_schedule` back the raw-JSON text entities.
        enabled = device.enabled_capabilities()
        return {
            "state": state,
            "settings": settings,
            "schedule": json.dumps(device.config.get("schedule", [])),
            "feed_schedule": feed_schedule_text(device.config.get("feed_schedule", {}),
                                                device.device_type),
            "capabilities": {ct: (ct in enabled) for ct in Device.CAPABILITY_TYPES},
            "local": {**LOCAL_DEFAULTS, **(device.config.get("local") or {})},
        }
