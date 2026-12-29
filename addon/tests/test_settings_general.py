"""LPW-232: the add-on options the panel may set (log level, offline timeout): applied live, saved, reset."""

from __future__ import annotations

import json
import logging

from aiohttp.test_utils import TestClient, TestServer

from localpaw.config import Config
from localpaw.devices.ble import BLERegistry
from localpaw.devices.registry import DeviceRegistry
from localpaw.ha.publisher import HAPublisher  # noqa: F401  (the watchdog is tested through it below)
from localpaw.main.lifecycle import _live_offline_timeout
from localpaw.web.hub import EventHub
from localpaw.web.panel import create_panel_app


def _app(tmp_path, live=None, options=None):
    live = {"proxy_mode": False} if live is None else live
    cfg = {"api_url": "http://x/", "capture_dir": "/nope", "settings_path": str(tmp_path / "overrides.json"),
           "option_values": options or {"log_level": "INFO", "offline_timeout": 180}}
    return create_panel_app(DeviceRegistry(), BLERegistry(), EventHub(), cfg, None, live_config=live), live


async def _client(app):
    c = TestClient(TestServer(app))
    await c.start_server()
    return c


async def _post(c, body):
    return await c.post("/api/settings", data=json.dumps(body))


async def test_the_general_settings_apply_at_once_and_are_saved(tmp_path):
    app, live = _app(tmp_path)
    c = await _client(app)
    root = logging.getLogger()
    before = root.level
    try:
        r = await (await _post(c, {"log_level": "debug", "offline_timeout": 600})).json()
        assert r["ok"] and live["log_level"] == "debug" and live["offline_timeout"] == 600
        assert root.level == logging.DEBUG
        assert json.loads((tmp_path / "overrides.json").read_text()) == {"log_level": "debug", "offline_timeout": 600}
        g = r["general"]
        assert g["offline_timeout"] == {"value": 600, "option": 180, "saved": True}
        assert g["log_level"]["saved"] is True and g["log_level"]["option"] == "INFO"
    finally:
        root.setLevel(before)
        await c.close()


async def test_a_value_outside_what_the_add_on_allows_is_refused_and_nothing_changes(tmp_path):
    app, live = _app(tmp_path)
    c = await _client(app)
    try:
        for bad in ({"log_level": "LOUD"}, {"offline_timeout": 10}, {"offline_timeout": 99999},
                    {"offline_timeout": "soon"}, {"proxy_mode": True, "offline_timeout": 5}):
            r = await _post(c, bad)
            assert r.status == 400, bad
        assert live == {"proxy_mode": False}
        assert not (tmp_path / "overrides.json").exists()
    finally:
        await c.close()


async def test_reset_puts_an_option_back_to_what_the_add_on_says(tmp_path):
    app, live = _app(tmp_path, options={"log_level": "WARNING", "offline_timeout": 240})
    c = await _client(app)
    root = logging.getLogger()
    before = root.level
    try:
        await _post(c, {"log_level": "DEBUG", "offline_timeout": 900})
        r = await (await _post(c, {"reset": ["offline_timeout", "log_level", "capture"]})).json()
        assert live["offline_timeout"] == 240 and live["log_level"] == "WARNING"
        assert root.level == logging.WARNING
        assert json.loads((tmp_path / "overrides.json").read_text()) == {}
        assert r["general"]["offline_timeout"] == {"value": 240, "option": 240, "saved": False}
    finally:
        root.setLevel(before)
        await c.close()


async def test_get_reports_where_each_value_comes_from(tmp_path):
    app, _ = _app(tmp_path)
    c = await _client(app)
    try:
        g = (await (await c.get("/api/settings")).json())["general"]
        assert g["log_level"] == {"value": "INFO", "option": "INFO", "saved": False}
        assert g["offline_timeout"]["value"] == 180
    finally:
        await c.close()


def test_the_saved_values_survive_a_restart_and_a_hand_edited_bad_one_is_ignored(tmp_path):
    (tmp_path / "settings_overrides.json").write_text(json.dumps({"log_level": "debug", "offline_timeout": 600}))
    c = Config(data_dir=str(tmp_path), log_level="WARNING", offline_timeout=240)
    c.apply_panel_overrides()
    assert (c.log_level, c.offline_timeout) == ("DEBUG", 600)
    assert c.option_values["log_level"] == "WARNING" and c.option_values["offline_timeout"] == 240
    assert c.to_app_config()["option_values"]["offline_timeout"] == 240

    (tmp_path / "settings_overrides.json").write_text(json.dumps({"log_level": "LOUD", "offline_timeout": 5}))
    c = Config(data_dir=str(tmp_path), log_level="WARNING", offline_timeout=240)
    c.apply_panel_overrides()
    assert (c.log_level, c.offline_timeout) == ("WARNING", 240)


def test_the_watchdog_reads_the_timeout_the_panel_last_set():
    assert _live_offline_timeout({}, 180) == 180
    assert _live_offline_timeout({"offline_timeout": 600}, 180) == 600
    assert _live_offline_timeout({"offline_timeout": "x"}, 180) == 180
