"""Petlibro in the running application: the runtime, the panel API, the cards (synthetic, no device)."""
import json
import time
from datetime import timezone

import pytest
from aiohttp.test_utils import TestClient, TestServer

from localpaw.devices.ble import BLERegistry
from localpaw.devices.registry import DeviceRegistry
from localpaw.manufacturers.petlibro import cards as petlibro_cards
from localpaw.manufacturers.petlibro.runtime import ONLINE_SECONDS, PetlibroRuntime, resolve_timezone
from localpaw.web.hub import EventHub
from localpaw.web.panel import create_panel_app

SERIAL = "WF01ABC1234BD0001"


# ---- the zone -------------------------------------------------------------------------------------------

def test_the_zone_comes_from_the_option_then_tz_then_utc(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Lisbon")
    tz, label = resolve_timezone("America/Denver")
    assert "America/Denver" in label and "option" in label
    tz, label = resolve_timezone("")
    assert "Europe/Lisbon" in label and "TZ" in label
    monkeypatch.delenv("TZ")
    tz, label = resolve_timezone("")
    assert tz is timezone.utc and "UTC" in label


def test_an_unknown_zone_falls_through_to_the_next_source_and_never_raises(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Lisbon")
    assert "Europe/Lisbon" in resolve_timezone("Nowhere/Land")[1]
    monkeypatch.setenv("TZ", "also/nonsense")
    assert resolve_timezone("Nowhere/Land")[0] is timezone.utc


# ---- the runtime ----------------------------------------------------------------------------------------

def runtime(tmp_path, enabled=True):
    return PetlibroRuntime(str(tmp_path), 0, enabled, "UTC")


def test_a_disabled_runtime_says_so_and_refuses_to_enrol(tmp_path):
    rt = runtime(tmp_path, enabled=False)
    assert rt.view()["enabled"] is False
    with pytest.raises(ValueError, match="not turned on"):
        rt.enrol(SERIAL, 30)


def test_enrolled_devices_are_listed_before_they_have_ever_connected(tmp_path):
    rt = runtime(tmp_path)
    rt.enrol(SERIAL, 30)
    rt.policy.authenticate(SERIAL, "u", "p")
    [dev] = rt.devices()
    assert dev["serial"] == SERIAL and dev["enrolled"] and not dev["online"] and dev["last_seen"] is None
    assert dev["model"] == "PLWF106"


def test_online_means_heard_within_three_heartbeats(tmp_path):
    rt = runtime(tmp_path)
    rt.policy.open_enrolment(SERIAL)
    rt.policy.authenticate(SERIAL, "u", "p")
    from localpaw.manufacturers.petlibro.service import DeviceState
    rt.service.devices[SERIAL] = DeviceState(SERIAL, "PLWF106", online=True, last_seen=1000.0)
    assert rt.devices(now=1000 + ONLINE_SECONDS - 1)[0]["online"]
    assert not rt.devices(now=1000 + ONLINE_SECONDS + 1)[0]["online"]


def test_the_view_never_contains_a_credential(tmp_path):
    rt = runtime(tmp_path)
    rt.enrol(SERIAL, 30)
    rt.policy.authenticate(SERIAL, "secretuser", "secretpass")
    text = json.dumps(rt.view()) + json.dumps(petlibro_cards.card(rt.devices()[0]))
    assert "secretuser" not in text and "secretpass" not in text and rt.policy.internal_password not in text


def test_forgetting_removes_the_device_and_its_state(tmp_path):
    rt = runtime(tmp_path)
    rt.enrol(SERIAL, 30)
    rt.policy.authenticate(SERIAL, "u", "p")
    assert rt.forget(SERIAL) and rt.devices() == [] and not rt.forget(SERIAL)


# ---- the cards ------------------------------------------------------------------------------------------

def dev(**over):
    base = {"serial": SERIAL, "model": "PLWF106", "enrolled": True, "online": True, "last_seen": time.time(),
            "rssi": -50, "software": "0.0.34", "hardware": "1.0.0",
            "readings": {"water_grams": 1840.4, "pump_on": True, "light_on": False}}
    return {**base, **over}


def test_a_fountain_card_shows_water_and_the_pump_and_is_labelled_experimental():
    c = petlibro_cards.card(dev())
    assert c["kind"] == "petlibro" and c["type"] == "plwf106" and c["category"] == "fountain"
    assert c["name"] == "Dockstream 2 fountain" and c["status"] == {"level": "ok", "text": "Online"}
    assert [(f["name"], f["value"], f["unit"]) for f in c["facts"]] == [("Water", 1840, "g"), ("Pump", "on", "")]
    assert c["actions"] == [] and "experimental" in c["via"]


def test_low_water_needs_attention_and_a_silent_device_is_offline_or_waiting():
    assert petlibro_cards.card(dev(readings={"low_water": True}))["status"]["text"] == "Needs attention"
    assert petlibro_cards.card(dev(online=False))["status"]["text"] == "Offline"
    waiting = petlibro_cards.card(dev(online=False, last_seen=None, readings={}))
    assert waiting["status"]["text"] == "Waiting for it to connect" and waiting["facts"] == []


# ---- the panel API --------------------------------------------------------------------------------------

async def client(tmp_path, enabled=True, with_runtime=True):
    rt = runtime(tmp_path, enabled) if with_runtime else None
    app = create_panel_app(DeviceRegistry(), BLERegistry(), EventHub(),
                           {"api_url": "http://x/6/", "mqtt_tls": True, "mqtt_tls_port": 443,
                            "capture": False, "capture_dir": "/nope"}, None, petlibro=rt)
    c = TestClient(TestServer(app))
    await c.start_server()
    return c, rt


async def test_the_state_endpoint_answers_even_when_petlibro_is_not_built_in(tmp_path):
    c, _ = await client(tmp_path, with_runtime=False)
    try:
        got = await (await c.get("/api/petlibro")).json()
        assert got["enabled"] is False and got["devices"] == []
    finally:
        await c.close()


async def test_enrolment_through_the_api_opens_one_window_and_can_be_cancelled(tmp_path):
    c, rt = await client(tmp_path)
    try:
        r = await c.post("/api/petlibro/enrol", json={"serial": SERIAL, "seconds": 45})
        assert r.status == 200
        assert (await r.json())["enrolment"]["serial"] == SERIAL and rt.policy.enrolment()["open"]
        assert (await c.delete("/api/petlibro/enrol")).status == 200 and not rt.policy.enrolment()["open"]
    finally:
        await c.close()


async def test_enrolment_refuses_a_bad_serial_a_bad_body_and_a_disabled_install(tmp_path):
    c, rt = await client(tmp_path)
    try:
        assert (await c.post("/api/petlibro/enrol", json={"serial": "nonsense"})).status == 400
        assert (await c.post("/api/petlibro/enrol", json=[1])).status == 400
        rt.policy.open_enrolment(SERIAL)
        rt.policy.authenticate(SERIAL, "u", "p")
        r = await c.post("/api/petlibro/enrol", json={"serial": SERIAL})
        assert r.status == 400 and "already enrolled" in (await r.json())["error"]
    finally:
        await c.close()
    c, _ = await client(tmp_path / "off", enabled=False)
    try:
        r = await c.post("/api/petlibro/enrol", json={"serial": SERIAL})
        assert r.status == 409 and "petlibro_enabled" in (await r.json())["error"]
    finally:
        await c.close()


async def test_forget_removes_a_device_and_says_404_for_one_it_never_had(tmp_path):
    c, rt = await client(tmp_path)
    try:
        rt.policy.open_enrolment(SERIAL)
        rt.policy.authenticate(SERIAL, "u", "p")
        assert (await c.post("/api/petlibro/forget", json={"serial": SERIAL})).status == 200
        assert (await c.post("/api/petlibro/forget", json={"serial": SERIAL})).status == 404
        assert (await c.post("/api/petlibro/forget", data=b"nope")).status == 400
    finally:
        await c.close()


async def test_the_cards_endpoint_includes_petlibro_devices_only_when_enabled(tmp_path):
    c, rt = await client(tmp_path)
    try:
        rt.policy.open_enrolment(SERIAL)
        rt.policy.authenticate(SERIAL, "u", "p")
        cards = await (await c.get("/api/cards")).json()
        assert [x["kind"] for x in cards] == ["petlibro"] and cards[0]["id"] == SERIAL
    finally:
        await c.close()
    c, _ = await client(tmp_path / "off", enabled=False)
    try:
        assert await (await c.get("/api/cards")).json() == []
    finally:
        await c.close()


# ---- the whole runtime, started and stopped as the lifecycle does ---------------------------------------

def _free_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def test_the_runtime_serves_a_simulated_device_and_stops_cleanly(tmp_path):
    import asyncio
    aiomqtt = pytest.importorskip("aiomqtt")
    rt = PetlibroRuntime(str(tmp_path), _free_port(), True, "UTC")
    task = asyncio.create_task(rt.run())
    for _ in range(50):
        if rt.view()["listening"]:
            break
        await asyncio.sleep(0.05)
    assert rt.view()["listening"] and "UTC" in rt.view()["timezone"]
    rt.enrol(SERIAL, 30)
    async with aiomqtt.Client("127.0.0.1", rt.port, identifier=SERIAL, username="d", password="p") as dev:
        await dev.publish(f"dl/PLWF106/{SERIAL}/device/event/post",
                          json.dumps({"cmd": "ATTR_PUSH_EVENT", "currentWeight": 1750, "waterStopSwitch": 0}))
        for _ in range(60):
            if rt.devices() and rt.devices()[0]["readings"].get("water_grams") == 1750.0:
                break
            await asyncio.sleep(0.05)
    [d] = rt.devices()
    assert d["online"] and d["readings"] == {"water_grams": 1750.0, "pump_on": True}
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert not rt.view()["listening"]
    with pytest.raises(aiomqtt.MqttError):
        async with aiomqtt.Client("127.0.0.1", rt.port, identifier=SERIAL, username="d", password="p"):
            pass


async def test_a_busy_port_is_reported_and_does_not_take_the_application_down(tmp_path):
    import socket
    hog = socket.socket()
    hog.bind(("0.0.0.0", 0))
    hog.listen()
    try:
        rt = PetlibroRuntime(str(tmp_path), hog.getsockname()[1], True, "UTC")
        await rt.run()
        assert "could not listen" in rt.view()["error"] and not rt.view()["listening"]
    finally:
        hog.close()
