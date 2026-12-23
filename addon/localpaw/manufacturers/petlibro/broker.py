"""The dedicated Petlibro broker: a second embedded amqtt instance, never the PetKit one (ADR-0013).

Separate listener, separate authentication, separate topic namespace, so a Petlibro client cannot reach a
PetKit topic and a mistake here cannot weaken PetKit's check. Plain TCP: the devices speak plain MQTT.
"""
from __future__ import annotations

import logging

from amqtt.broker import Broker, BrokerConfig
from amqtt.contexts import Action, ListenerConfig
from amqtt.plugins.base import BaseAuthPlugin, BaseTopicPlugin

from localpaw.manufacturers.petlibro import protocol
from localpaw.manufacturers.petlibro.policy import Policy

log = logging.getLogger(__name__)

PLUGIN_PATH = "localpaw.manufacturers.petlibro.broker.PetlibroPlugin"


class PetlibroPlugin(BaseAuthPlugin, BaseTopicPlugin):
    """amqtt's hooks, answering from a `Policy` injected after start (amqtt builds plugins itself)."""

    def __init__(self, context) -> None:
        super().__init__(context)
        self._policy: Policy | None = None
        self._broker: Broker | None = None

    def set_broker(self, broker: Broker) -> None:
        """The broker this plugin runs in, to subscribe a device on its behalf (amqtt's context hides it)."""
        self._broker = broker

    async def on_broker_client_connected(self, client_id: str, client_session=None) -> None:
        """Subscribe a Petlibro device to its own command topics, whether or not it does so itself.

        The Dockstream 2 Cordless connects with a persistent session (clean session off), the way it does to
        Mosquitto, which keeps its subscriptions across a reconnect. amqtt does not carry them over a takeover,
        so a device that reconnects and does not subscribe again would receive nothing: its commands would be
        published and never arrive (found on the first hardware test of the pump and light). QoS 0, the same
        as everything we publish to these devices. Subscribing twice to one filter delivers once.
        """
        if self._broker is None or client_session is None or self._policy is None:
            return
        models = protocol.models_for_serial(client_id or "")
        if not models or self._policy.is_internal(client_id):
            return
        # Every model code the serial may speak under: which one a unit uses is only known once it publishes, and a
        # filter nobody publishes to costs nothing (a `WF01` has been seen as both PLWF106 and PLWF105).
        for model in models:
            topic_filter = f"dl/{model}/{client_id}/device/+/{protocol.SUB}"
            try:
                code = await self._broker.add_subscription((topic_filter, 0), client_session)
            except Exception:  # noqa: BLE001 - a device that cannot be subscribed is bad, a broker that fails is worse
                log.exception("Could not subscribe %s to its command topics", client_id)
                return
            if code == 0x80:
                log.warning("Petlibro broker refused the command subscription for %s", client_id)
                return
        log.info("Petlibro broker: %s is subscribed to its command topics", client_id)

    def set_policy(self, policy: Policy) -> None:
        self._policy = policy

    async def authenticate(self, *, session) -> bool:
        if self._policy is None:
            return False  # no policy, no devices: fail closed
        if not self._policy.is_internal(session.client_id or ""):
            # The first proof the redirect works: a device that reached this port, whatever happens next.
            log.info("Petlibro broker: a connection from %s as %r", getattr(session, "remote_address", None), session.client_id)
        ok, reason = self._policy.authenticate(session.client_id or "", session.username, session.password)
        if not ok:
            log.warning("Petlibro broker refused %r: %s", session.client_id, reason)
        return ok

    async def topic_filtering(self, *, session=None, topic=None, action=None) -> bool:
        if self._policy is None or session is None:
            return False
        return self._policy.topic_allowed(session.client_id or "", topic or "", str(Action(action).value))


async def start_broker(port: int, policy: Policy, bind: str = "0.0.0.0") -> Broker:
    """Start the Petlibro broker on `port` (0 picks a free one, for tests) and give its plugin the policy."""
    config = BrokerConfig(
        listeners={"default": ListenerConfig(type="tcp", bind=f"{bind}:{port}", max_connections=50)},
        timeout_disconnect_delay=2,
        plugins={PLUGIN_PATH: {}},
    )
    broker = Broker(config)
    await broker.start()
    for wrapper in broker.plugins_manager._plugins:
        obj = getattr(wrapper, "plugin_object", wrapper)
        if isinstance(obj, PetlibroPlugin):
            obj.set_policy(policy)
            obj.set_broker(broker)
            break
    else:
        await broker.shutdown()
        raise RuntimeError("the Petlibro authentication plugin did not load; refusing to run open")
    log.info("Petlibro broker listening on %s:%s", bind, port)
    return broker
