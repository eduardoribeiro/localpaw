"""LPW-232: the Home Assistant broker address and login, set from the panel and applied by reconnecting."""

from __future__ import annotations

import asyncio
import json
import sys
import types

import pytest
from aiohttp.test_utils import TestClient, TestServer

from localpaw.config import Config
from localpaw.devices.ble import BLERegistry
from localpaw.devices.registry import DeviceRegistry
from localpaw.ha.publisher import HAPublisher
from localpaw.utils.ha_mqtt_settings import HaMqttSettings
from localpaw.web.hub import EventHub
from localpaw.web.panel import create_panel_app

OPTIONS = {
    "ha_mqtt_host": "core-mosquitto",
    "ha_mqtt_port": 1883,
    "ha_mqtt_user": "addon",
    "ha_mqtt_pass": "s3cret",
}


class _Pub:
    connected = True

    def __init__(self):
        self.calls = []

    def reconfigure(self, *args):
        self.calls.append(args)


def test_the_view_never_carries_the_password(tmp_path):
    s = HaMqttSettings(OPTIONS, tmp_path, _Pub())
    s.update({"host": "192.168.0.9", "password": "hunter2"})
    view = json.dumps(s.view())
    assert "hunter2" not in view and "s3cret" not in view
    assert s.view()["password_set"] is True and s.view()["host"] == "192.168.0.9"


def test_a_change_is_saved_validated_and_applied(tmp_path):
    pub = _Pub()
    s = HaMqttSettings(OPTIONS, tmp_path, pub)
    s.update({"host": "192.168.0.9", "port": "1884", "user": "me", "password": "pw"})
    assert pub.calls[-1] == ("192.168.0.9", 1884, "me", "pw")
    assert (
        json.loads((tmp_path / "ha_mqtt_settings.json").read_text())["ha_mqtt_host"]
        == "192.168.0.9"
    )
    # an empty password keeps the stored one; clear_password removes it
    s.update({"host": "192.168.0.10", "password": ""})
    assert pub.calls[-1][3] == "pw"
    s.update({"clear_password": True})
    assert pub.calls[-1][3] == "" and s.view()["password_set"] is False


@pytest.mark.parametrize(
    "body",
    [
        {"host": ""},
        {"host": "a b"},
        {"host": "http://broker"},
        {"host": "a/b"},
        {"port": 0},
        {"port": 70000},
        {"port": "x"},
    ],
)
def test_a_value_that_cannot_work_is_refused_and_nothing_changes(tmp_path, body):
    pub = _Pub()
    s = HaMqttSettings(OPTIONS, tmp_path, pub)
    with pytest.raises(ValueError):
        s.update(body)
    assert pub.calls == [] and not (tmp_path / "ha_mqtt_settings.json").exists()


def test_reset_goes_back_to_the_add_on_options(tmp_path):
    pub = _Pub()
    s = HaMqttSettings(OPTIONS, tmp_path, pub)
    s.update({"host": "192.168.0.9", "password": "pw"})
    s.reset()
    assert pub.calls[-1] == ("core-mosquitto", 1883, "addon", "s3cret")
    assert s.view()["saved"] == [] and not (tmp_path / "ha_mqtt_settings.json").exists()


def test_what_was_saved_wins_at_start_up_and_a_bad_saved_value_is_ignored(tmp_path):
    (tmp_path / "ha_mqtt_settings.json").write_text(
        json.dumps({"ha_mqtt_host": "192.168.0.9", "ha_mqtt_port": 99999})
    )
    c = Config(data_dir=str(tmp_path), ha_mqtt_host="core-mosquitto", ha_mqtt_pass="s3cret")
    c.apply_panel_overrides()
    c.apply_panel_overrides()  # a second read (standalone runs) must not take the saved host for the option
    assert (c.ha_mqtt_host, c.ha_mqtt_port, c.ha_mqtt_pass) == ("192.168.0.9", 1883, "s3cret")
    assert (
        c.ha_option_values["ha_mqtt_host"] == "core-mosquitto"
        and c.ha_option_values["ha_mqtt_pass"] == "s3cret"
    )
    assert "ha_option_values" not in json.loads(_saved(c, tmp_path))


def _saved(c, tmp_path):
    p = tmp_path / "config.json"
    c.save(p)
    return p.read_text()


def test_the_password_never_reaches_the_shared_device_facing_config(tmp_path):
    c = Config(data_dir=str(tmp_path), ha_mqtt_pass="s3cret")
    c.apply_panel_overrides()
    assert "s3cret" not in json.dumps(c.to_app_config())


async def _client(settings):
    app = create_panel_app(
        DeviceRegistry(), BLERegistry(), EventHub(), {"api_url": "http://x/"}, None
    )
    if settings is not None:
        app["ha_mqtt_settings"] = settings
    c = TestClient(TestServer(app))
    await c.start_server()
    return c


async def test_the_api_saves_resets_and_refuses(tmp_path):
    pub = _Pub()
    c = await _client(HaMqttSettings(OPTIONS, tmp_path, pub))
    try:
        got = (await (await c.get("/api/ha-mqtt")).json())["settings"]
        assert (
            got["host"] == "core-mosquitto"
            and got["password_set"] is True
            and "password" not in got
        )
        r = await c.put("/api/ha-mqtt", data=json.dumps({"host": "192.168.0.9", "password": "pw"}))
        assert (await r.json())["settings"]["saved"] == ["ha_mqtt_host", "ha_mqtt_pass"]
        bad = await c.put("/api/ha-mqtt", data=json.dumps({"host": "http://x"}))
        assert bad.status == 400 and "without http://" in (await bad.json())["error"]
        await c.put("/api/ha-mqtt", data=json.dumps({"reset": True}))
        assert pub.calls[-1][0] == "core-mosquitto"
    finally:
        await c.close()


async def test_the_api_says_so_when_publishing_is_off(tmp_path):
    c = await _client(None)
    try:
        assert (await c.get("/api/ha-mqtt")).status == 409
    finally:
        await c.close()


# --- the publisher really reconnects --------------------------------------------------------------------------


class _FakeAio(types.ModuleType):
    """A stand-in for aiomqtt: records every connection made, and never delivers a message."""

    class MqttError(Exception):
        pass

    def __init__(self):
        super().__init__("aiomqtt")
        self.connections = []
        outer = self

        class Client:
            def __init__(self, hostname, port, username=None, password=None, identifier=None):
                self.args = (hostname, port, username, password)
                self.messages = None
                outer.connections.append(self.args)

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def subscribe(self, *_):
                return None

        self.Client = Client


async def _until(predicate, seconds=2.0):
    for _ in range(int(seconds / 0.01)):
        if predicate():
            return True
        await asyncio.sleep(0.01)
    return False


async def test_a_change_makes_the_publisher_reconnect_with_the_new_settings(monkeypatch):
    fake = _FakeAio()
    monkeypatch.setitem(sys.modules, "aiomqtt", fake)
    pub = HAPublisher(DeviceRegistry(), {"ha_mqtt_host": "old-broker", "ha_mqtt_port": 1883})

    async def forever(*_a, **_k):
        await asyncio.sleep(3600)

    async def nothing():
        return None

    monkeypatch.setattr(pub._commands, "consume_commands", forever)
    monkeypatch.setattr(pub, "_publish_all_discovery", nothing)
    task = asyncio.ensure_future(pub.start())
    try:
        assert await _until(lambda: len(fake.connections) == 1)
        assert fake.connections[0][0] == "old-broker" and pub.connected
        pub.reconfigure("new-broker", 1884, "me", "pw")
        assert await _until(lambda: len(fake.connections) == 2)
        assert fake.connections[1] == ("new-broker", 1884, "me", "pw")
        assert pub.settings() == {
            "host": "new-broker",
            "port": 1884,
            "user": "me",
            "password_set": True,
        }
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_setting_a_broker_when_publishing_was_never_configured_starts_it(monkeypatch):
    fake = _FakeAio()
    monkeypatch.setitem(sys.modules, "aiomqtt", fake)
    pub = HAPublisher(DeviceRegistry(), {"ha_mqtt_host": ""})

    async def forever(*_a, **_k):
        await asyncio.sleep(3600)

    async def nothing():
        return None

    monkeypatch.setattr(pub._commands, "consume_commands", forever)
    monkeypatch.setattr(pub, "_publish_all_discovery", nothing)
    await pub.start()  # no host: returns at once, nothing connects
    assert fake.connections == []
    pub.reconfigure("192.168.0.9", 1883, "", "")
    try:
        assert await _until(lambda: len(fake.connections) == 1)
    finally:
        pub._start_task.cancel()
        await asyncio.gather(pub._start_task, return_exceptions=True)
