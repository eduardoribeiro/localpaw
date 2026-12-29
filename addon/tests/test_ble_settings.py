"""LPW-145: the Bluetooth settings an owner saves in the panel, applied live, with secrets never returned."""
from __future__ import annotations

import json
import stat

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from localpaw.config import Config
from localpaw.devices.ble.direct import DirectBLE
from localpaw.devices.ble.esphome import ESPHomeBackend
from localpaw.devices.ble.homeassistant import HomeAssistantBackend
from localpaw.devices.ble.settings import FILENAME, BleSettings
from localpaw.web.api.ble import api_ble_settings


def _config(tmp_path, **kw):
    c = Config()
    c.data_dir = str(tmp_path)
    for k, v in kw.items():
        setattr(c, k, v)
    return c


def test_add_on_options_are_the_starting_values(tmp_path):
    s = BleSettings(_config(tmp_path, ble_proxy_host="10.0.0.5", ble_proxy_key="k"))
    [backend] = s.backends()
    assert isinstance(backend, ESPHomeBackend) and backend.host == "10.0.0.5"
    assert BleSettings(_config(tmp_path)).backends() == []


def test_a_saved_value_wins_and_survives_a_restart(tmp_path):
    s = BleSettings(_config(tmp_path, ble_proxy_host="10.0.0.5"))
    s.update({"ble_homeassistant": True, "ble_proxy_host": ""})
    again = BleSettings(_config(tmp_path, ble_proxy_host="10.0.0.5"))
    [backend] = again.backends()
    assert isinstance(backend, HomeAssistantBackend)  # the proxy was cleared in the panel, so the option is overridden


def test_home_assistant_is_tried_before_the_proxies(tmp_path):
    s = BleSettings(_config(tmp_path, ble_proxy_host="10.0.0.5", ble_homeassistant=True))
    assert [type(b) for b in s.backends()] == [HomeAssistantBackend, ESPHomeBackend]


def test_secrets_are_stored_but_never_returned_and_the_file_is_private(tmp_path):
    s = BleSettings(_config(tmp_path))
    s.update({"ble_ha_token": "TOPSECRET", "ble_proxy_key": "KEYKEY", "ble_proxy_host": "10.0.0.5"})
    view = json.dumps(s.view())
    assert "TOPSECRET" not in view and "KEYKEY" not in view
    assert s.view()["ble_ha_token_set"] and s.view()["ble_proxy_key_set"]
    assert not stat.S_IMODE((tmp_path / FILENAME).stat().st_mode) & 0o077


def test_a_blank_secret_keeps_the_stored_one_and_clear_removes_it(tmp_path):
    s = BleSettings(_config(tmp_path))
    s.update({"ble_ha_token": "T"})
    s.update({"ble_ha_token": ""})
    assert s.get("ble_ha_token") == "T"
    s.update({"clear_ble_ha_token": True})
    assert s.get("ble_ha_token") == "" and not s.view()["ble_ha_token_set"]


@pytest.mark.parametrize("body, text", [({"ble_proxy_port": "x"}, "port"), ({"ble_proxy_port": 70000}, "port"),
                                        ({"ble_ha_url": "homeassistant.local"}, "http")])
def test_bad_values_are_refused_and_nothing_is_saved(tmp_path, body, text):
    s = BleSettings(_config(tmp_path))
    with pytest.raises(ValueError, match=text):
        s.update(body)
    assert not (tmp_path / FILENAME).exists()


def test_a_damaged_file_is_ignored(tmp_path):
    (tmp_path / FILENAME).write_text("{not json")
    assert BleSettings(_config(tmp_path, ble_proxy_host="h")).get("ble_proxy_host") == "h"


@pytest.mark.asyncio
async def test_the_api_applies_a_change_live_without_a_restart(tmp_path):
    settings = BleSettings(_config(tmp_path))
    direct = DirectBLE(None, None)
    app = web.Application()
    app["ble_settings"], app["direct_ble"] = settings, direct
    app.router.add_get("/api/ble/settings", api_ble_settings)
    app.router.add_put("/api/ble/settings", api_ble_settings)
    async with TestClient(TestServer(app)) as client:
        first = await (await client.get("/api/ble/settings")).json()
        assert first["status"]["configured"] is False and not direct.enabled
        r = await client.put("/api/ble/settings", json={"ble_homeassistant": True, "ble_ha_token": "T",
                                                        "ble_ha_url": "http://127.0.0.1:9"})
        data = await r.json()
        assert r.status == 200 and direct.enabled
        assert data["settings"]["ble_homeassistant"] is True and data["settings"]["ble_ha_token_set"] is True
        assert "T" not in json.dumps(data["settings"])
        assert data["status"]["configured"] is True and data["status"]["connected"] is False  # nothing listens there
        bad = await client.put("/api/ble/settings", json={"ble_proxy_port": 0})
        assert bad.status == 400 and "port" in (await bad.json())["error"]
        off = await (await client.put("/api/ble/settings", json={"ble_homeassistant": False})).json()
        assert not direct.enabled and off["status"]["configured"] is False
        await direct.close()
