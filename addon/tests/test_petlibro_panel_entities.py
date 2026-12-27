"""The Petlibro drawer is built from the same entity table Home Assistant is announced from (LPW-210)."""
from aiohttp.test_utils import TestClient, TestServer

from localpaw.devices.ble import BLERegistry
from localpaw.devices.registry import DeviceRegistry
from localpaw.manufacturers.petlibro import cards, plans
from localpaw.manufacturers.petlibro import ha as plha
from localpaw.manufacturers.petlibro.runtime import PetlibroRuntime
from localpaw.web.hub import EventHub
from localpaw.web.panel import create_panel_app

RFID = "AF06ABC1234BD0001"
AIR = "AF04ABC1234BD0002"
FOUNTAIN = "WF16ABC1234BD0003"


def dev(serial, model, **readings):
    return {"serial": serial, "model": model, "online": True, "last_seen": 1.0, "readings": readings, "settings": {},
            "display_icons": ["mine"], "display_animations": []}


def keys(entities):
    return {e["key"]: e for e in entities}


def test_a_one_rfid_lists_what_home_assistant_would_announce_with_values():
    got = keys(plha.panel_entities(dev(RFID, "PLAF301", volume=40, battery_percent=90, sound_aging=2,
                                       sound_start="08:00", sound_end="20:00")))
    assert got["volume"]["component"] == "number" and got["volume"]["value"] == 40 and got["volume"]["writable"]
    assert (got["volume"]["min"], got["volume"]["max"]) == (0, 100)
    assert got["sound_mode"]["component"] == "select" and got["sound_mode"]["value"] == "Custom hours"
    assert got["battery_percent"]["writable"] is False and got["battery_percent"]["unit"] == "%"
    assert got["feed_now"]["component"] == "button" and got["feed_now"]["writable"]
    assert "mine" in got["display_icon"]["options"], "the owner's saved icons follow the built-in ones"
    assert got["feed_portions"]["max"] == plans.PORTION_LIMITS["PLAF301"], "the model's own range, as in Home Assistant"


def test_an_air_feeder_has_no_volume_and_a_device_with_no_report_lists_nothing_it_cannot_know():
    assert "volume" not in keys(plha.panel_entities(dev(AIR, "PLAF108", battery_percent=50)))
    empty = keys(plha.panel_entities(dev(RFID, "PLAF301")))
    assert "volume" not in empty and "battery_percent" not in empty


def test_the_card_carries_the_entities():
    card = cards.card(dev(FOUNTAIN, "PLWF116", pump_on=True, light_on=False))
    names = keys(card["petlibro"]["entities"])
    assert names["pump_on"]["component"] == "switch" and names["pump_on"]["value"] is True
    assert plha.control_for("pump_on") == "pump" and plha.control_for("battery_percent") == ""


def test_the_panels_values_parse_like_home_assistants():
    assert plha.parse_control("volume", "40") == 40 and plha.parse_control("volume", "loud") is None
    assert plha.parse_control("pump", "ON") is True and plha.parse_control("pump", "maybe") is None
    assert plha.parse_control("mark_cleaned", "PRESS") is True
    assert plha.parse_control("feed_now", "1") is None, "the actuator is not reachable as a setting"
    assert plha.parse_control("nonsense", "1") is None


async def test_the_entity_endpoint_changes_a_setting_and_refuses_what_is_not_one(tmp_path):
    rt = PetlibroRuntime(str(tmp_path), 0, True, "UTC")
    rt.policy._devices[FOUNTAIN] = {"username": "u", "password": "p"}
    calls = []

    async def command(serial, control, value):
        calls.append((control, value))
        return {"state": "sent", "detail": "", "control": control, "serial": serial}
    rt.command = command
    rt.devices = lambda: [dev(FOUNTAIN, "PLWF116", pump_on=True, filter_life_days=30)]
    app = create_panel_app(DeviceRegistry(), BLERegistry(), EventHub(),
                           {"api_url": "http://x/6/", "mqtt_tls": True, "mqtt_tls_port": 443,
                            "capture": False, "capture_dir": "/nope"}, None, petlibro=rt)
    c = TestClient(TestServer(app))
    await c.start_server()
    try:
        post = lambda body: c.post("/api/petlibro/entity", json=body)  # noqa: E731
        assert (await post({"serial": FOUNTAIN, "key": "pump_on", "value": False})).status == 200
        assert (await post({"serial": FOUNTAIN, "key": "mark_cleaned", "value": None})).status == 200
        assert (await post({"serial": FOUNTAIN, "key": "filter_life_days", "value": 45})).status == 200
        assert calls == [("pump", False), ("mark_cleaned", True), ("filter_life", 45)]
        for bad in ({"serial": FOUNTAIN, "key": "pump_on", "value": "ON"},      # a switch takes a boolean
                    {"serial": FOUNTAIN, "key": "filter_life_days", "value": "soon"},
                    {"serial": FOUNTAIN, "key": "battery_percent", "value": 1},  # a sensor is not writable
                    {"serial": FOUNTAIN, "key": "volume", "value": 10},          # not a fountain entity
                    {"serial": "AF06NOPE", "key": "pump_on", "value": True},     # not a device we know
                    {"serial": FOUNTAIN, "key": "pump_on"}):
            assert (await post(bad)).status == 400, bad
        assert len(calls) == 3, "nothing refused reaches the device"
    finally:
        await c.close()
