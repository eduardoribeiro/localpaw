"""The dedicated Petlibro broker: a second embedded amqtt instance, never the PetKit one (ADR-0013).

Separate listener, separate authentication, separate topic namespace, so a Petlibro client cannot reach a
PetKit topic and a mistake here cannot weaken PetKit's check. Plain TCP: the devices speak plain MQTT.
"""
from __future__ import annotations

import logging

from amqtt.broker import Broker, BrokerConfig
from amqtt.contexts import Action, ListenerConfig
from amqtt.plugins.base import BaseAuthPlugin, BaseTopicPlugin

from localpaw.manufacturers.petlibro.policy import Policy

log = logging.getLogger(__name__)

PLUGIN_PATH = "localpaw.manufacturers.petlibro.broker.PetlibroPlugin"


class PetlibroPlugin(BaseAuthPlugin, BaseTopicPlugin):
    """amqtt's hooks, answering from a `Policy` injected after start (amqtt builds plugins itself)."""

    def __init__(self, context) -> None:
        super().__init__(context)
        self._policy: Policy | None = None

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
            break
    else:
        await broker.shutdown()
        raise RuntimeError("the Petlibro authentication plugin did not load; refusing to run open")
    log.info("Petlibro broker listening on %s:%s", bind, port)
    return broker
