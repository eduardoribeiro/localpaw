"""LPW-232: the add-on options the panel may set (log level, offline timeout): applied live, saved, reset."""

from __future__ import annotations

import json
from pathlib import Path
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
    cfg = {
        "api_url": "http://x/",
        "capture_dir": "/nope",
        "settings_path": str(tmp_path / "overrides.json"),
        "option_values": options or {"log_level": "INFO", "offline_timeout": 180},
    }
    return create_panel_app(
        DeviceRegistry(), BLERegistry(), EventHub(), cfg, None, live_config=live
    ), live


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
        assert json.loads((tmp_path / "overrides.json").read_text()) == {
            "log_level": "debug",
            "offline_timeout": 600,
        }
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
        for bad in (
            {"log_level": "LOUD"},
            {"offline_timeout": 10},
            {"offline_timeout": 99999},
            {"offline_timeout": "soon"},
            {"proxy_mode": True, "offline_timeout": 5},
        ):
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
    (tmp_path / "settings_overrides.json").write_text(
        json.dumps({"log_level": "debug", "offline_timeout": 600})
    )
    c = Config(data_dir=str(tmp_path), log_level="WARNING", offline_timeout=240)
    c.apply_panel_overrides()
    assert (c.log_level, c.offline_timeout) == ("DEBUG", 600)
    assert c.option_values["log_level"] == "WARNING" and c.option_values["offline_timeout"] == 240
    assert c.to_app_config()["option_values"]["offline_timeout"] == 240

    (tmp_path / "settings_overrides.json").write_text(
        json.dumps({"log_level": "LOUD", "offline_timeout": 5})
    )
    c = Config(data_dir=str(tmp_path), log_level="WARNING", offline_timeout=240)
    c.apply_panel_overrides()
    assert (c.log_level, c.offline_timeout) == ("WARNING", 240)


def test_the_watchdog_reads_the_timeout_the_panel_last_set():
    assert _live_offline_timeout({}, 180) == 180
    assert _live_offline_timeout({"offline_timeout": 600}, 180) == 600
    assert _live_offline_timeout({"offline_timeout": "x"}, 180) == 180


# --- stage 2: the signature switch and the two addresses ------------------------------------------------------


class _Bridge:
    def __init__(self):
        self.api_url = "http://old/6/"

    def set_api_url(self, url):
        self.api_url = url


class _Petlibro:
    audio_base = "http://old"


class _Broker:
    def __init__(self):
        from localpaw.mqtt.auth import AliyunAuthPlugin

        self.plugin = AliyunAuthPlugin.__new__(AliyunAuthPlugin)
        self.plugin._strict = False
        self.plugins_manager = type("M", (), {"_plugins": [self.plugin]})()


def _app2(tmp_path, options=None):
    app, live = _app(tmp_path, options=options)
    app["bridge"], app["petlibro"], app["mqtt_broker"] = _Bridge(), _Petlibro(), _Broker()
    return app, live


async def test_changing_the_api_address_reaches_what_read_it_at_startup(tmp_path):
    app, live = _app2(tmp_path, options={"api_url": "http://192.168.0.5/6/"})
    c = await _client(app)
    try:
        r = await (await _post(c, {"api_url": "  http://192.168.0.20:8080/6/ "})).json()
        assert live["api_url"] == "http://192.168.0.20:8080/6/"
        assert app["bridge"].api_url == "http://192.168.0.20:8080/6/"
        assert app["petlibro"].audio_base == "http://192.168.0.20:8080"
        assert r["general"]["api_url"] == {
            "value": "http://192.168.0.20:8080/6/",
            "option": "http://192.168.0.5/6/",
            "saved": True,
        }
        await _post(c, {"reset": ["api_url"]})
        assert (
            live["api_url"] == "http://192.168.0.5/6/"
            and app["petlibro"].audio_base == "http://192.168.0.5"
        )
    finally:
        await c.close()


async def test_an_address_a_device_could_not_use_is_refused_with_the_reason(tmp_path):
    app, live = _app2(tmp_path)
    c = await _client(app)
    try:
        for bad, word in (
            ("192.168.0.20", "http://"),
            ("http://localhost/6/", "itself"),
            ("http://127.0.0.1/6/", "itself"),
            ("ftp://h/", "http://"),
            ("http://h:99999/6/", "port"),
            ("", "empty"),
        ):
            r = await _post(c, {"api_url": bad})
            assert r.status == 400, bad
            assert word in (await r.json())["error"], bad
        r = await _post(c, {"bucket_endpoint": "https://192.168.0.20:9000/media"})
        assert r.status == 400 and "no path" in (await r.json())["error"]
        assert (await _post(c, {"bucket_endpoint": "https://192.168.0.20:9000"})).status == 200
        assert live.get("api_url") is None
    finally:
        await c.close()


async def test_the_signature_switch_applies_to_the_running_broker(tmp_path):
    app, live = _app2(tmp_path)
    c = await _client(app)
    try:
        await _post(c, {"mqtt_strict_auth": True})
        assert app["mqtt_broker"].plugin._strict is True and live["mqtt_strict_auth"] is True
        await _post(c, {"reset": ["mqtt_strict_auth"]})
        assert app["mqtt_broker"].plugin._strict is False
    finally:
        await c.close()


def test_a_bad_saved_address_is_ignored_when_read_back(tmp_path):
    (tmp_path / "settings_overrides.json").write_text(
        json.dumps({"api_url": "localhost", "bucket_endpoint": "x", "mqtt_strict_auth": "maybe"})
    )
    c = Config(
        data_dir=str(tmp_path),
        api_url="http://192.168.0.5/6/",
        bucket_endpoint="https://192.168.0.5:9000",
    )
    c.apply_panel_overrides()
    assert (c.api_url, c.bucket_endpoint, c.mqtt_strict_auth) == (
        "http://192.168.0.5/6/",
        "https://192.168.0.5:9000",
        False,
    )


def test_the_starting_values_include_what_the_command_line_set_after_the_first_read(tmp_path):
    c = Config(data_dir=str(tmp_path))
    c.apply_panel_overrides()
    c.api_url = "http://192.168.0.5/6/"  # --api-url, applied after from_file
    c.apply_panel_overrides()
    assert c.option_values["api_url"] == "http://192.168.0.5/6/"
    c.resolve_bucket_endpoint()
    assert c.option_values["bucket_endpoint"] == "https://192.168.0.5:9000"


def test_a_value_that_came_from_the_panel_is_not_taken_for_the_add_on_s_own(tmp_path):
    (tmp_path / "settings_overrides.json").write_text(
        json.dumps({"api_url": "http://192.168.0.99/6/"})
    )
    c = Config(data_dir=str(tmp_path), api_url="http://192.168.0.5/6/")
    c.apply_panel_overrides()
    c.apply_panel_overrides()  # a second read must not record the override as the option
    assert c.api_url == "http://192.168.0.99/6/"
    assert c.option_values["api_url"] == "http://192.168.0.5/6/"


async def test_reset_is_refused_when_there_is_no_add_on_address_to_go_back_to(tmp_path):
    app, live = _app2(tmp_path, options={"api_url": "", "bucket_endpoint": ""})
    c = await _client(app)
    try:
        await _post(c, {"api_url": "http://192.168.0.20/6/"})
        r = await _post(c, {"reset": ["api_url"]})
        assert r.status == 400 and "no add-on value" in (await r.json())["error"]
        assert live["api_url"] == "http://192.168.0.20/6/"
    finally:
        await c.close()


def test_the_panel_is_given_the_add_on_s_starting_values_for_reset():
    """`create_panel_app` gets its own config dict (not `to_app_config`), so it has to carry them as well."""
    src = (
        Path(__file__).resolve().parent.parent / "localpaw" / "main" / "lifecycle.py"
    ).read_text()
    assert '"option_values": dict(config.option_values)' in src
