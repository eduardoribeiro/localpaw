"""LPW-232 stage 4: the device broker's TLS switch and port are saved by the panel and used at the next start."""

import json
import json as json_module

import pytest
import pytest_asyncio
from aiohttp.test_utils import TestClient, TestServer

from localpaw.config import Config
from localpaw.devices.ble import BLERegistry
from localpaw.devices.registry import DeviceRegistry
from localpaw.web.hub import EventHub
from localpaw.web.panel import create_panel_app


def _app(tmp_path):
    cfg = {
        "api_url": "http://x/",
        "capture_dir": "/nope",
        "settings_path": str(tmp_path / "overrides.json"),
        "mqtt_port": 1883,
        "mqtt_tls": False,
        "mqtt_tls_port": 443,
        "option_values": {"mqtt_tls": False, "mqtt_tls_port": 443},
    }
    return create_panel_app(
        DeviceRegistry(), BLERegistry(), EventHub(), cfg, None, live_config={"proxy_mode": False}
    )


class _Client:
    """A started test client that posts JSON the way the panel does."""

    def __init__(self, c):
        self.c = c

    async def get(self, path):
        return await self.c.get(path)

    async def post(self, path, json):
        return await self.c.post(path, data=json_module.dumps(json))


@pytest_asyncio.fixture
async def client(tmp_path):
    c = TestClient(TestServer(_app(tmp_path)))
    await c.start_server()
    yield _Client(c)
    await c.close()


async def test_the_view_shows_what_is_running_and_what_waits(client):
    r = await (await client.get("/api/settings")).json()
    tls = r["general"]["mqtt_tls"]
    assert tls["value"] is False and tls["running"] is False and tls["pending"] is False
    await client.post("/api/settings", json={"mqtt_tls": True, "mqtt_tls_port": 8443})
    g = (await (await client.get("/api/settings")).json())["general"]
    assert g["mqtt_tls"] == {
        "value": True,
        "option": False,
        "saved": True,
        "running": False,
        "pending": True,
    }
    assert (
        g["mqtt_tls_port"]["value"] == 8443
        and g["mqtt_tls_port"]["running"] == 443
        and g["mqtt_tls_port"]["pending"]
    )


@pytest.mark.parametrize("port", [0, 70000, "x"])
async def test_a_bad_port_is_refused(client, port):
    r = await client.post("/api/settings", json={"mqtt_tls_port": port})
    assert r.status == 400


async def test_the_plain_mqtt_port_is_refused(client):
    r = await client.post("/api/settings", json={"mqtt_tls_port": 1883})
    assert r.status == 400 and "plain MQTT port" in (await r.json())["error"]


async def test_reset_goes_back_to_the_option(client):
    await client.post("/api/settings", json={"mqtt_tls": True})
    r = await client.post("/api/settings", json={"reset": ["mqtt_tls"]})
    assert (await r.json())["general"]["mqtt_tls"]["saved"] is False


def test_saved_values_are_used_at_the_next_start(tmp_path):
    (tmp_path / "settings_overrides.json").write_text(
        json.dumps({"mqtt_tls": True, "mqtt_tls_port": 8443})
    )
    c = Config(data_dir=str(tmp_path))
    c.apply_panel_overrides()
    assert c.mqtt_tls is True and c.mqtt_tls_port == 8443
    assert c.option_values["mqtt_tls_port"] == 443


def test_a_bad_saved_port_is_ignored(tmp_path):
    (tmp_path / "settings_overrides.json").write_text(
        json.dumps({"mqtt_tls_port": 99999, "mqtt_tls": "maybe"})
    )
    c = Config(data_dir=str(tmp_path))
    c.apply_panel_overrides()
    assert c.mqtt_tls_port == 443 and c.mqtt_tls is False
