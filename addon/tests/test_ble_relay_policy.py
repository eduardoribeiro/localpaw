"""Who can pass a write on to a Bluetooth accessory, and what everyone says when nobody can.

A write is a `thing/service/ble` publish to the PARENT, so it lands only while the
parent holds an MQTT session. Stock ESP32 firmware (T4, D4, D4S, ...) never does:
such a parent relays the accessory's readings over HTTP on its own, and nothing
else. Before this, the panel refused such a write but the Home Assistant path
published it to a topic nobody held, waited ~32 s, and reported it delivered.
"""
import asyncio

from petkit_local.devices.ble import BLERegistry
from petkit_local.devices.ble.relay_policy import (
    RELAY_FULL, RELAY_NO_PARENT, RELAY_NOT_ON_MQTT, RELAY_READINGS_ONLY,
    relay_capability, write_blocked_reason,
)
from petkit_local.devices.registry import DeviceRegistry
from petkit_local.events import codes
from petkit_local.ha.discovery import build_discovery_payload
from petkit_local.ha.entities.ble import get_ble_entities
from petkit_local.ha.entities.sensors import FOUNTAIN_W7H_BINARY_SENSORS, FOUNTAIN_W7H_SENSORS
from petkit_local.ha.publisher import HAPublisher
from petkit_local.utils.const import (
    DEVICE_TYPES_ALL, DEVICE_TYPES_BLE_ONLY, DEVICE_TYPES_ESP32, DEVICE_TYPES_NEXT_GEN,
)
from tests._fakes import FakeMessage, FakeMqttClient
from tests.test_ble_accessories import _bridge_with, _write_bridge
from tests.test_panel import _mk_client, _paired_ctw3_app


def _parent(device_type, mqtt):
    reg = DeviceRegistry()
    dev = reg.get_or_create(petkit_id=10, device_type=device_type, serial_number="SN10")
    dev.mqtt_connected = mqtt
    return dev


# --- the rule ----------------------------------------------------------------

def test_the_esp32_set_is_the_plain_http_wifi_models_and_nothing_else():
    assert DEVICE_TYPES_ESP32 <= DEVICE_TYPES_ALL
    assert not DEVICE_TYPES_ESP32 & DEVICE_TYPES_NEXT_GEN
    # Computing the complement is how Bluetooth fountains once ended up in the
    # DNS-redirect instructions; the set is named so that cannot recur.
    assert not DEVICE_TYPES_ESP32 & DEVICE_TYPES_BLE_ONLY
    assert DEVICE_TYPES_ESP32 == DEVICE_TYPES_ALL - DEVICE_TYPES_NEXT_GEN - DEVICE_TYPES_BLE_ONLY


def test_an_esp32_parent_on_http_relays_readings_only():
    for codename in ("t4", "d4", "d4s"):
        parent = _parent(codename, mqtt=False)
        assert relay_capability(parent) == RELAY_READINGS_ONLY
        reason = write_blocked_reason(parent)
        assert "ESP32" in reason and "readings" in reason
        assert "Bluetooth proxy" in reason and "coming soon" in reason


def test_an_esp32_parent_that_did_reach_mqtt_is_a_full_relay():
    """Modified firmware can put one on a broker (localkit's route); the live
    session decides, not the model."""
    assert relay_capability(_parent("t4", mqtt=True)) == RELAY_FULL
    assert write_blocked_reason(_parent("t4", mqtt=True)) is None


def test_a_linux_parent_between_sessions_is_waiting_not_readings_only():
    parent = _parent("d4sh", mqtt=False)
    assert relay_capability(parent) == RELAY_NOT_ON_MQTT
    reason = write_blocked_reason(parent)
    assert "not on MQTT right now" in reason and "ESP32" not in reason
    assert relay_capability(_parent("t5", mqtt=True)) == RELAY_FULL


def test_no_parent_is_its_own_answer():
    assert relay_capability(None) == RELAY_NO_PARENT
    assert write_blocked_reason(None)


# --- the relay -----------------------------------------------------------------

async def test_a_write_through_an_http_esp32_parent_publishes_nothing():
    bridge, parent, dev, sent = _write_bridge("d4", mqtt=False)
    assert await asyncio.wait_for(
        bridge._ble_relay.publish_ble_command(parent, dev, 220, bytes([1, 1])), timeout=1) is False
    assert sent == []


async def test_a_reading_is_not_asked_of_an_http_parent():
    bridge, parent, dev, sent = _write_bridge("d4", mqtt=False)
    assert await bridge._ble_relay.request_ble_reading(parent, dev) is False
    assert sent == []


async def test_the_poll_loop_leaves_an_http_parent_alone(monkeypatch):
    """It relays its accessories on its own (event 53); `connect` would go nowhere."""
    bridge, reg, ble = _bridge_with("d4", mqtt=False)
    polled = []

    async def fake_poll(device):
        polled.append(device.petkit_id)

    monkeypatch.setattr(bridge._ble_relay, "_poll_ble_accessories", fake_poll)
    task = asyncio.create_task(bridge._ble_relay.poll_ble_loop(period=0.01))
    await asyncio.sleep(0.05)
    assert polled == []
    reg.get(10).mqtt_connected = True
    await asyncio.sleep(0.05)
    task.cancel()
    assert polled and set(polled) == {10}


# --- Home Assistant ------------------------------------------------------------

async def test_ha_refuses_a_write_to_an_accessory_behind_an_http_esp32_parent():
    from petkit_local.ha.command_router import CommandRouter

    reg = DeviceRegistry()
    reg.get_or_create(petkit_id=10, device_type="d4", serial_number="P")
    ble = BLERegistry()
    acc = ble.register(ble_type="ctw3", petkit_id=700, mac="AABBCCDDEEFF", link_with=10)
    acc.state = {"states": {"powerStatus": 1, "suspendStatus": 0, "mode": 1}}
    calls = []

    class Sink:
        async def publish_ble_command(self, *a):
            calls.append("write")
            return True

        async def request_ble_reading(self, *a):
            calls.append("read")

    router = CommandRouter(publisher=None, registry=reg, ble_registry=ble)
    router.set_command_sink(Sink())
    entities = get_ble_entities("ctw3")
    router.set_entities(700, entities)
    suffix = next(e.unique_id_suffix for e in entities if e.key == "ctw3_mode")
    await router.handle_command(FakeMessage(f"petkit-local/700/cmd/{suffix}", b"smart"))
    await router.wait_for_ble_writes()
    assert calls == []


def test_only_the_controls_carry_the_control_availability_topic():
    ctl = "petkit-local/700/control_availability"
    for e in get_ble_entities("ctw3"):
        p = build_discovery_payload(entity=e, device_id=700, device_type="ctw3",
                                    device_name="CTW3", serial_number="",
                                    state_topic="petkit-local/700/state",
                                    control_availability_topic=ctl)
        if e.is_settable:
            assert p["availability_mode"] == "all"
            assert [a["topic"] for a in p["availability"]] == [
                "petkit-local/700/availability", ctl]
        else:
            # Readings keep flowing through an HTTP parent, so a sensor must
            # stay available while the switches go grey.
            assert p["availability"]["topic"] == "petkit-local/700/availability"
            assert "availability_mode" not in p


async def test_the_controls_follow_the_parent_and_republish_only_on_a_change():
    reg = DeviceRegistry()
    parent = reg.get_or_create(petkit_id=10, device_type="d4", serial_number="P")
    ble = BLERegistry()
    acc = ble.register(ble_type="ctw3", petkit_id=700, mac="AABBCCDDEEFF", link_with=10)
    pub = HAPublisher(reg, {}, ble_registry=ble)
    pub._client = FakeMqttClient()
    pub._connected = True
    topic = "petkit-local/700/control_availability"

    def words():
        return [p for t, p, _ in pub._client.published if t == topic]

    await pub.publish_ble_discovery(acc)
    assert words() == ["offline"]
    await pub.publish_ble_control_availability(acc)
    assert words() == ["offline"]  # unchanged: not republished
    parent.mqtt_connected = True
    await pub.publish_ble_control_availability(acc)
    assert words() == ["offline", "online"]
    # Retained, so HA has it after its own restart.
    assert all(kw == {"retain": True} for t, _, kw in pub._client.published if t == topic)


# --- the panel -----------------------------------------------------------------

async def test_the_panel_says_an_esp32_parent_gives_readings_only():
    app, reg, ble = _paired_ctw3_app()
    parent = reg.get(10)
    parent.device_type = "d4"
    parent.mqtt_connected = False

    class _Bridge:
        _client = object()

        async def publish_ble_command(self, *a):
            raise AssertionError("must not be called")

        async def request_ble_reading(self, *a):
            raise AssertionError("must not be called")

    app["bridge"] = _Bridge()
    c = await _mk_client(app)
    try:
        r = await c.post("/api/ble/700/command", json={"entity": "ctw3_mode", "value": "smart"})
        assert r.status == 409
        err = (await r.json())["error"]
        assert "ESP32" in err and "coming soon" in err
        r = await c.post("/api/ble/700/poll")
        assert r.status == 409
        assert "on its own" in (await r.json())["error"]

        cards = await (await c.get("/api/cards")).json()
        card = next(x for x in cards if x["kind"] == "accessory")
        assert card["relay"] == RELAY_READINGS_ONLY
        assert card["actions"] == []  # its buttons are writes too
        assert "readings only" in card["via"]
        dev_card = next(x for x in cards if x["kind"] == "device")
        assert dev_card["ble_relay"] == RELAY_READINGS_ONLY
    finally:
        await c.close()


# --- W7H tank labels (upstream PR #60) ---------------------------------------

def test_w7h_tank_states_are_labelled_from_codes_and_unknowns_stay_raw():
    from jinja2 import Environment

    by_key = {e.key: e for e in FOUNTAIN_W7H_SENSORS}
    for key, field, table in (("clean_tank_state", "cwtState", codes.FOUNTAIN_W7H_CLEAN_TANK_STATES),
                              ("waste_tank_state", "wtState", codes.FOUNTAIN_W7H_WASTE_TANK_STATES)):
        e = by_key[key]
        assert dict(zip(e.option_values, e.options, strict=True)) == table
        assert not e.device_class  # "enum" would reject a code nobody has seen
        tpl = build_discovery_payload(entity=e, device_id=13, device_type="w7h", device_name="W7H",
                                      serial_number="", state_topic="s")["value_template"]
        render = Environment().from_string(tpl).render
        for value, label in table.items():
            assert render(value_json={"state": {field: value}}).strip() == label
        assert render(value_json={"state": {field: 7}}).strip() == "7"


def test_a_full_w7h_tray_is_not_a_problem():
    tray = next(e for e in FOUNTAIN_W7H_BINARY_SENSORS if e.key == "tray_full")
    assert tray.device_class != "problem"

