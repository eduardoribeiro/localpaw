"""The panel is its own aiohttp application, apart from the device API (LPW-243).

A collaborator set only on the device-facing app is invisible to the panel's handlers, so the Notifications and
Bluetooth settings screens answered "not available" in the running add-on while their own tests, which build a bare
application with the key already set, passed. These tests build the REAL panel and go through its routes.
"""
from pathlib import Path

import pytest
from aiohttp.test_utils import TestClient, TestServer

from localpaw.devices.ble import BLERegistry
from localpaw.devices.registry import DeviceRegistry
from localpaw.notifications.engine import Notifier
from localpaw.web.hub import EventHub
from localpaw.web.panel import create_panel_app


def _panel(tmp_path, **extra):
    cfg = {"api_url": "http://x/6/", "data_dir": str(tmp_path)}
    return create_panel_app(DeviceRegistry(), BLERegistry(),
                            EventHub(), cfg, None, **extra)


@pytest.mark.asyncio
async def test_the_real_panel_serves_the_notification_settings(tmp_path):
    app = _panel(tmp_path, notifier=Notifier(str(tmp_path / "notifications.json")))
    async with TestClient(TestServer(app)) as client:
        r = await client.get("/api/notifications")
        assert r.status == 200 and "channels" in await r.json()


@pytest.mark.asyncio
async def test_without_a_notifier_the_panel_says_so(tmp_path):
    async with TestClient(TestServer(_panel(tmp_path))) as client:
        assert (await client.get("/api/notifications")).status == 409


def test_the_running_add_on_hands_the_panel_what_those_screens_need():
    """`main/lifecycle.py` builds the panel; it must pass the notifier and the Bluetooth settings through."""
    source = (Path(__file__).resolve().parent.parent / "localpaw" / "main" / "lifecycle.py").read_text()
    call = source[source.index("create_panel_app("):]
    call = call[:call.index("auth=")]
    assert "notifier=services.notifier" in call and "ble_settings=" in call


@pytest.mark.asyncio
async def test_the_real_panel_serves_the_notify_service_list_route(tmp_path):
    """LPW-245: outside the add-on there is no Supervisor, so the answer is a null list, not an error."""
    async with TestClient(TestServer(_panel(tmp_path))) as client:
        r = await client.get("/api/notifications/services")
        assert r.status == 200 and await r.json() == {"services": None}
