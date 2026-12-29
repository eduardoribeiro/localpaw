"""Petlibro proxy mode, observe only (LPW-13): screening, settings, mirroring and the guards. No real cloud.

The "cloud" here is a fake client that records what is published to it and yields what the test says the cloud
sent. Nothing connects to the internet, and nothing the fake cloud sends is ever delivered to a device.
"""
import asyncio
import json
from datetime import timezone

import pytest
from aiohttp.test_utils import TestClient, TestServer

from localpaw.devices.ble import BLERegistry
from localpaw.devices.registry import DeviceRegistry
from localpaw.manufacturers.petlibro import protocol
from localpaw.manufacturers.petlibro.policy import Policy
from localpaw.manufacturers.petlibro.runtime import PetlibroRuntime
from localpaw.manufacturers.petlibro.service import Service
from localpaw.manufacturers.petlibro.upstream import (
    DEFAULT_HOST, QUEUE_MAX, ProxySettings, UpstreamRelay, screen,
)
from localpaw.web.hub import EventHub
from localpaw.web.panel import create_panel_app

SERIAL = "WF01ABC1234BD0001"
MODEL = protocol.model_for_serial(SERIAL)
PASSWORD = "device-password-9f3"


def post(channel):
    return f"dl/{MODEL}/{SERIAL}/device/{channel}/post"


def sub(channel):
    return f"dl/{MODEL}/{SERIAL}/device/{channel}/sub"


# ---- screening --------------------------------------------------------------------------------------------

def test_a_plain_command_passes_untouched():
    v = screen("service", {"cmd": "ATTR_SET_SERVICE", "msgId": "7", "linkId": "x", "data": {"pumpSwitch": True}})
    assert v.allowed and v.rules == [] and v.cleaned["data"] == {"pumpSwitch": True}


def test_the_ota_channel_is_never_passed_whatever_it_says():
    v = screen("ota", {"cmd": "OTA_UPGRADE_SERVICE", "data": {"note": "hello"}})
    assert not v.allowed and "channel:ota" in v.rules


@pytest.mark.parametrize("key", ["server", "mqttHost", "brokerUrl", "wifi_ssid", "userName", "password", "token",
                                 "secretKey", "firmwareUrl", "dnsServer", "ip"])
def test_a_field_named_for_an_address_or_credential_is_removed_on_any_channel(key):
    v = screen("heart", {"cmd": "ANYTHING", "data": {key: "whatever", "keep": 1}})
    assert not v.allowed and v.cleaned["data"] == {"keep": 1}


@pytest.mark.parametrize("value", ["mqtt.example.com", "10.0.0.7", "https://x.example/fw.bin", "ftp://a/b"])
def test_a_value_that_looks_like_an_address_is_removed_whatever_its_key_is_called(value):
    v = screen("config", {"cmd": "DEVICE_CONFIG_SYNC", "data": {"innocent": value, "keep": 1}})
    assert not v.allowed and v.cleaned["data"] == {"innocent": None, "keep": 1}


def test_a_server_list_is_caught_by_its_content_even_inside_a_list():
    v = screen("config", {"cmd": "DEVICE_CONFIG_SYNC", "data": {"nodes": ["mqtt.us.example.com", "other.example.org"]}})
    assert v.cleaned["data"] == {"nodes": []} and "value:address" in v.rules


def test_words_are_matched_whole_so_ordinary_keys_survive():
    v = screen("service", {"cmd": "X", "data": {"description": "d", "recipe": "r", "shipment": 1, "keyboard": 2}})
    assert v.allowed  # "ip" is in "description" and "key" in "keyboard", but neither is a word of its own


def test_a_version_is_not_taken_for_a_host():
    assert screen("heart", {"cmd": "X", "data": {"version": "1.2.3", "build": "2.10"}}).allowed


def test_screening_never_raises_on_odd_input():
    for odd in (None, 5, "x", [], [{"a": object()}], {"a": {"b": {"c": [1, 2, 3]}}}):
        screen("event", odd)


# ---- settings ---------------------------------------------------------------------------------------------

def test_the_defaults_are_off_and_the_real_name(tmp_path):
    s = ProxySettings(tmp_path / "p.json")
    assert (s.mode, s.host, s.port) == ("off", DEFAULT_HOST, 1883)


def test_an_unknown_mode_is_refused_and_relay_is_a_mode(tmp_path):
    s = ProxySettings(tmp_path / "p.json")
    with pytest.raises(ValueError, match="off, observe or relay"):
        s.update(mode="nonsense")
    assert s.mode == "off"
    s.update(mode="relay")
    assert s.mode == "relay"


def test_a_bad_request_changes_nothing(tmp_path):
    s = ProxySettings(tmp_path / "p.json")
    s.update(mode="observe", port=1884)
    for bad in ({"host": "a b"}, {"host": 5}, {"port": 0}, {"port": True}, {"port": "x"}, {"mode": "observe", "port": 70000}):
        with pytest.raises(ValueError):
            s.update(**bad)
    assert (s.mode, s.port) == ("observe", 1884)


def test_settings_survive_a_restart_and_a_corrupt_file_falls_back(tmp_path):
    ProxySettings(tmp_path / "p.json").update(mode="observe", host="mqtt.example.net", port=1885)
    s = ProxySettings(tmp_path / "p.json")
    assert (s.mode, s.host, s.port) == ("observe", "mqtt.example.net", 1885)
    (tmp_path / "bad.json").write_text('{"mode": "nonsense", "host": "a b", "port": "x"}')
    s = ProxySettings(tmp_path / "bad.json")
    assert (s.mode, s.host, s.port) == ("off", DEFAULT_HOST, 1883)


# ---- the fake cloud ---------------------------------------------------------------------------------------------

class FakeClient:
    """An aiomqtt-shaped client: records what is published and yields what the test queued as the cloud's words."""

    instances: list = []

    def __init__(self, serial, host, port, username, password):
        self.serial, self.host, self.port, self.username, self.password = serial, host, port, username, password
        self.published: list[tuple[str, bytes]] = []
        self.subscribed: list[str] = []
        self.inbox: asyncio.Queue = asyncio.Queue()
        FakeClient.instances.append(self)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def subscribe(self, topic):
        self.subscribed.append(topic)

    async def publish(self, topic, payload):
        self.published.append((topic, payload))

    @property
    def messages(self):
        return self._iter()

    async def _iter(self):
        while True:
            yield await self.inbox.get()

    def cloud_says(self, topic, body):
        class M:
            pass
        m = M()
        m.topic, m.payload = topic, json.dumps(body).encode()
        self.inbox.put_nowait(m)


def relay(tmp_path, serial=SERIAL, **kw):
    policy = Policy(tmp_path / "pl.json")
    policy.open_enrolment(serial)
    policy.authenticate(serial, "devuser", PASSWORD)
    FakeClient.instances = []
    return UpstreamRelay(str(tmp_path), policy, client_factory=FakeClient, allow_private=True, **kw), policy


async def settle(predicate, tries=200):
    for _ in range(tries):
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("timed out")


async def test_off_means_no_session_and_nothing_is_queued(tmp_path):
    r, _ = relay(tmp_path)
    await r.reconcile()
    r.mirror(post("heart"), b"{}")
    assert r.sessions == {} and FakeClient.instances == []


async def test_observe_connects_as_the_device_and_mirrors_its_messages_up(tmp_path):
    r, _ = relay(tmp_path)
    r.settings.update(mode="observe")
    await r.reconcile()
    try:
        await settle(lambda: FakeClient.instances and r.sessions[SERIAL].connected)
        c = FakeClient.instances[0]
        assert (c.serial, c.username, c.password) == (SERIAL, "devuser", PASSWORD)
        assert c.subscribed == [f"dl/{MODEL}/{SERIAL}/device/+/sub"]
        r.mirror(post("heart"), b'{"cmd":"HEARTBEAT"}')
        await settle(lambda: c.published)
        assert c.published == [(post("heart"), b'{"cmd":"HEARTBEAT"}')]
        assert r.sessions[SERIAL].sent == 1
    finally:
        await _stop_all(r)


async def _stop_all(r):
    for serial in list(r.sessions):
        await r._stop(serial)  # noqa: SLF001


async def test_what_the_cloud_sends_is_recorded_and_screened_but_never_delivered(tmp_path):
    r, _ = relay(tmp_path)
    r.settings.update(mode="observe")
    await r.reconcile()
    try:
        await settle(lambda: FakeClient.instances and r.sessions[SERIAL].connected)
        c = FakeClient.instances[0]
        c.cloud_says(sub("config"), {"cmd": "DEVICE_CONFIG_SYNC", "linkId": "9",
                                     "data": {"servers": ["mqtt.us.example.com"], "tz": "UTC"}})
        c.cloud_says(sub("ota"), {"cmd": "OTA_UPGRADE_SERVICE", "data": {"v": 3}})
        c.cloud_says(sub("service"), {"cmd": "ATTR_SET_SERVICE", "data": {"pumpSwitch": True}})
        await settle(lambda: len(r.learned) == 3)
        by_cmd = {e["cmd"]: e for e in r.learned}
        assert by_cmd["DEVICE_CONFIG_SYNC"]["allowed"] is False and not by_cmd["DEVICE_CONFIG_SYNC"]["delivered"]
        assert "channel:ota" in by_cmd["OTA_UPGRADE_SERVICE"]["rules"]
        assert by_cmd["ATTR_SET_SERVICE"]["allowed"] is True and by_cmd["ATTR_SET_SERVICE"]["delivered"] is False
        assert "mqtt.us.example.com" not in json.dumps(list(r.learned))  # the address is not even kept
        assert r.sessions[SERIAL].received == 3
        assert c.published == []  # nothing was sent back up in answer
    finally:
        await _stop_all(r)


async def test_only_blocked_rules_reach_the_disk(tmp_path):
    r, _ = relay(tmp_path)
    r.record(SERIAL, sub("ota"), json.dumps({"cmd": "OTA_UPGRADE_SERVICE"}).encode())
    r.record(SERIAL, sub("service"), json.dumps({"cmd": "ATTR_SET_SERVICE", "data": {"a": 1}}).encode())
    saved = json.loads((tmp_path / "petlibro_proxy_blocked.json").read_text())
    assert [row["rule"] for row in saved] == ["channel:ota"] and saved[0]["count"] == 1
    assert "ATTR_SET_SERVICE" not in json.dumps(saved)


async def test_a_message_for_another_device_or_a_post_topic_is_ignored(tmp_path):
    r, _ = relay(tmp_path)
    assert r.record(SERIAL, post("heart"), b'{"cmd":"X"}') is None
    assert r.record(SERIAL, f"dl/{MODEL}/WF01ZZZ0000000002/device/service/sub", b'{"cmd":"X"}') is None
    assert r.record(SERIAL, sub("service"), b"not json") is None
    assert list(r.learned) == []


def test_the_learned_log_and_the_queue_are_bounded(tmp_path):
    r, _ = relay(tmp_path)
    for i in range(300):
        r.record(SERIAL, sub("service"), json.dumps({"cmd": "C", "n": i}).encode())
    assert len(r.learned) == 200
    r.settings.update(mode="observe")
    from localpaw.manufacturers.petlibro.upstream import _Session
    r.sessions[SERIAL] = _Session(SERIAL)
    for i in range(QUEUE_MAX + 50):
        r.mirror(post("heart"), str(i).encode())
    q = r.sessions[SERIAL].queue
    assert q.qsize() == QUEUE_MAX and q.get_nowait()[1] == b"50"  # the oldest were the ones dropped


async def test_the_real_name_resolving_to_a_private_address_is_refused_not_looped(tmp_path):
    policy = Policy(tmp_path / "pl.json")
    policy.open_enrolment(SERIAL)
    policy.authenticate(SERIAL, "u", "p")
    FakeClient.instances = []
    r = UpstreamRelay(str(tmp_path), policy, client_factory=FakeClient)  # the guard is on
    r.settings.update(mode="observe", host="localhost")
    await r.reconcile()
    try:
        await settle(lambda: r.sessions[SERIAL].last_error)
        assert "private address" in r.sessions[SERIAL].last_error
        assert FakeClient.instances == []  # it never even tried to connect
    finally:
        await _stop_all(r)


async def test_a_failing_upstream_leaves_the_local_answer_alone_and_leaks_no_credential(tmp_path):
    def broken(serial, host, port, username, password):
        raise ConnectionRefusedError(f"refused for {username}:{password}")

    policy = Policy(tmp_path / "pl.json")
    policy.open_enrolment(SERIAL)
    policy.authenticate(SERIAL, "devuser", PASSWORD)
    r = UpstreamRelay(str(tmp_path), policy, client_factory=broken, allow_private=True)
    r.settings.update(mode="observe")
    await r.reconcile()
    try:
        await settle(lambda: r.sessions[SERIAL].last_error)
        assert r.sessions[SERIAL].last_error == "ConnectionRefusedError"
        assert PASSWORD not in json.dumps(r.view()) and "devuser" not in json.dumps(r.view())
        # the device's own conversation is untouched: its NTP request is still answered locally
        service = Service(timezone.utc)
        service.mirror = r.mirror
        out = await service.handle(post("ntp"), json.dumps({"cmd": "NTP", "msgId": "1"}).encode())
        assert out and out[0][0] == sub("ntp")
    finally:
        await _stop_all(r)


async def test_forgetting_a_device_ends_its_session(tmp_path):
    r, policy = relay(tmp_path)
    r.settings.update(mode="observe")
    await r.reconcile()
    await settle(lambda: r.sessions.get(SERIAL) and r.sessions[SERIAL].connected)
    policy.forget(SERIAL)
    await r.reconcile()
    assert SERIAL not in r.sessions


# ---- the panel API -----------------------------------------------------------------------------------------------

async def client(tmp_path, enabled=True):
    rt = PetlibroRuntime(str(tmp_path), 0, enabled, "UTC")
    app = create_panel_app(DeviceRegistry(), BLERegistry(), EventHub(),
                           {"api_url": "http://x/6/", "mqtt_tls": True, "mqtt_tls_port": 443,
                            "capture": False, "capture_dir": "/nope"}, None, petlibro=rt)
    c = TestClient(TestServer(app))
    await c.start_server()
    return c, rt


async def test_the_api_reads_and_changes_proxy_mode_and_refuses_an_unknown_one(tmp_path):
    c, rt = await client(tmp_path)
    try:
        got = await (await c.get("/api/petlibro/proxy")).json()
        assert got["mode"] == "off" and got["built_modes"] == ["off", "observe", "relay"] and got["learned"] == []
        r = await c.put("/api/petlibro/proxy", json={"mode": "observe", "port": 1883})
        assert r.status == 200 and (await r.json())["mode"] == "observe"
        r = await c.put("/api/petlibro/proxy", json={"mode": "nonsense"})
        assert r.status == 400 and "off, observe or relay" in (await r.json())["error"]
        assert (await c.put("/api/petlibro/proxy", data=b"nope")).status == 400
        assert rt.upstream.settings.mode == "observe"
        assert (await (await c.get("/api/petlibro")).json())["proxy"]["mode"] == "observe"
    finally:
        await _stop_all(rt.upstream)
        await c.close()


async def test_a_disabled_install_cannot_have_proxy_mode_changed(tmp_path):
    c, _ = await client(tmp_path, enabled=False)
    try:
        r = await c.put("/api/petlibro/proxy", json={"mode": "observe"})
        assert r.status == 400 and "not turned on" in (await r.json())["error"]
    finally:
        await c.close()


# ---- relay: what may reach a device ---------------------------------------------------------------------------------

FEEDER = "AF06ABC1234BD0009"


def decide(serial, channel, msg):
    from localpaw.manufacturers.petlibro.upstream import relay_decision
    return relay_decision(protocol.model_for_serial(serial), channel, msg, screen(channel, msg))


@pytest.mark.parametrize("attrs", [{"waterStopSwitch": 0}, {"waterStopSwitch": 1}, {"lightSwitch": 1},
                                   {"useWaterType": 1, "useWaterDuration": 5, "useWaterInterval": 20}])
def test_a_fountains_pump_light_and_flow_writes_pass_and_are_rebuilt(attrs):
    out, why, _ = decide(SERIAL, "service", {"cmd": "ATTR_SET_SERVICE", "msgId": "4", "linkId": "L", "ts": 1, **attrs})
    assert out == {"cmd": "ATTR_SET_SERVICE", "ts": 1, "msgId": "4", "linkId": "L", **attrs} and why == ""


def test_the_state_request_passes():
    out, _, _ = decide(SERIAL, "service", {"cmd": "ATTR_GET_SERVICE", "msgId": "5", "linkId": "L"})
    assert out["cmd"] == "ATTR_GET_SERVICE"


@pytest.mark.parametrize("cmd", ["MANUAL_FEEDING_SERVICE", "FEEDING_PLAN_SERVICE", "SWITCH_DOOR_SERVICE",
                                 "DISPLAY_MATRIX_SERVICE", "ATTR_SET_SERVICE", "ATTR_GET_SERVICE"])
def test_a_feeder_never_receives_anything_whatever_the_command(cmd):
    out, why, persist = decide(FEEDER, "service", {"cmd": cmd, "grainNum": 3, "waterStopSwitch": 0})
    assert out is None and "feeder" in why and persist


@pytest.mark.parametrize("msg", [
    {"cmd": "WEIGHT_CLR_SERVICE", "threshold": 5},
    {"cmd": "DEVICE_CONFIG_SYNC", "tz": "UTC"},
    {"cmd": "OTA_UPGRADE_SERVICE"},
    {"cmd": "ATTR_SET_SERVICE", "lightAgingType": 2},                       # the light schedule is not allowlisted
    {"cmd": "ATTR_SET_SERVICE", "filterNextReplacementTimestamp": 1},
    {"cmd": "ATTR_SET_SERVICE", "lightSwitch": 1, "somethingNew": 1},      # one stranger spoils the whole message
    {"cmd": "ATTR_SET_SERVICE"},                                            # nothing to write
    {"cmd": "ATTR_GET_SERVICE", "lightSwitch": 1},                          # a read that carries a write
])
def test_anything_off_the_allowlist_is_not_delivered(msg):
    assert decide(SERIAL, "service", msg)[0] is None


@pytest.mark.parametrize("attrs", [{"waterStopSwitch": 2}, {"waterStopSwitch": True}, {"lightSwitch": "1"},
                                   {"useWaterType": 2}, {"useWaterDuration": 0}, {"useWaterDuration": 1441},
                                   {"useWaterInterval": 1.5}, {"useWaterDuration": True}])
def test_a_value_the_fountain_does_not_accept_is_not_delivered(attrs):
    assert decide(SERIAL, "service", {"cmd": "ATTR_SET_SERVICE", **attrs})[0] is None


@pytest.mark.parametrize("channel", ["ntp", "heart", "event", "config", "system", "ota"])
def test_only_the_service_channel_is_ever_relayed(channel):
    assert decide(SERIAL, channel, {"cmd": "ATTR_SET_SERVICE", "lightSwitch": 1})[0] is None


def test_a_message_that_carries_an_address_is_not_delivered_even_if_its_command_is_fine():
    assert decide(SERIAL, "service", {"cmd": "ATTR_SET_SERVICE", "lightSwitch": 1, "server": "x.example.com"})[0] is None


# ---- relay: delivery -----------------------------------------------------------------------------------------------

async def run_relay(tmp_path, serial=SERIAL, mode="relay"):
    r, _ = relay(tmp_path, serial)
    delivered = []

    async def deliver(topic, body):
        delivered.append((topic, json.loads(body)))
    r.deliver = deliver
    r.settings.update(mode=mode)
    await r.reconcile()
    await settle(lambda: FakeClient.instances and r.sessions[serial].connected)
    return r, FakeClient.instances[0], delivered


def says(serial, channel, body):
    model = protocol.model_for_serial(serial)
    return f"dl/{model}/{serial}/device/{channel}/sub", body


async def test_relay_delivers_an_allowed_write_to_the_device_and_records_it(tmp_path):
    r, c, delivered = await run_relay(tmp_path)
    try:
        c.cloud_says(*says(SERIAL, "service", {"cmd": "ATTR_SET_SERVICE", "msgId": "9", "linkId": "L", "lightSwitch": 1}))
        await settle(lambda: delivered)
        assert delivered == [(sub("service"), {"cmd": "ATTR_SET_SERVICE", "msgId": "9", "linkId": "L", "lightSwitch": 1})]
        assert r.learned[0]["delivered"] is True and r.learned[0]["why"] == ""
    finally:
        await _stop_all(r)


async def test_observe_delivers_nothing_even_when_the_message_is_allowlisted(tmp_path):
    r, c, delivered = await run_relay(tmp_path, mode="observe")
    try:
        c.cloud_says(*says(SERIAL, "service", {"cmd": "ATTR_SET_SERVICE", "msgId": "9", "lightSwitch": 1}))
        await settle(lambda: r.learned)
        assert delivered == [] and r.learned[0]["delivered"] is False
    finally:
        await _stop_all(r)


async def test_the_clouds_own_answers_to_the_device_are_recorded_not_delivered(tmp_path):
    r, c, delivered = await run_relay(tmp_path)
    try:
        c.cloud_says(*says(SERIAL, "ntp", {"cmd": "NTP", "msgId": "1", "linkId": "L", "ts": 1}))
        await settle(lambda: r.learned)
        assert delivered == [] and "answers this channel itself" in r.learned[0]["why"]
    finally:
        await _stop_all(r)


async def test_a_feeder_gets_nothing_and_the_refusal_is_the_one_thing_written_to_disk(tmp_path):
    r, c, delivered = await run_relay(tmp_path, serial=FEEDER)
    try:
        c.cloud_says(*says(FEEDER, "service", {"cmd": "MANUAL_FEEDING_SERVICE", "msgId": "2", "linkId": "L", "grainNum": 5}))
        await settle(lambda: r.learned)
        assert delivered == [] and "feeder" in r.learned[0]["why"]
        saved = json.loads((tmp_path / "petlibro_proxy_blocked.json").read_text())
        assert [row["rule"] for row in saved] == ["relay:feeder"]
    finally:
        await _stop_all(r)


async def test_the_same_message_id_is_never_delivered_twice(tmp_path):
    r, c, delivered = await run_relay(tmp_path)
    try:
        for _ in range(3):
            c.cloud_says(*says(SERIAL, "service", {"cmd": "ATTR_SET_SERVICE", "msgId": "same", "lightSwitch": 1}))
        await settle(lambda: len(r.learned) == 3)
        assert len(delivered) == 1 and sum(e["delivered"] for e in r.learned) == 1
    finally:
        await _stop_all(r)


async def test_a_flood_is_stopped_at_the_ceiling(tmp_path):
    from localpaw.manufacturers.petlibro.upstream import RELAY_RATE_PER_MINUTE
    r, c, delivered = await run_relay(tmp_path)
    try:
        for i in range(RELAY_RATE_PER_MINUTE + 5):
            c.cloud_says(*says(SERIAL, "service", {"cmd": "ATTR_SET_SERVICE", "msgId": f"m{i}", "lightSwitch": i % 2}))
        await settle(lambda: len(r.learned) == RELAY_RATE_PER_MINUTE + 5)
        assert len(delivered) == RELAY_RATE_PER_MINUTE
    finally:
        await _stop_all(r)


async def test_a_delivery_that_fails_is_recorded_and_does_not_end_the_session(tmp_path):
    r, c, _ = await run_relay(tmp_path)

    async def broken(topic, body):
        raise ConnectionError("broker gone")
    r.deliver = broken
    try:
        c.cloud_says(*says(SERIAL, "service", {"cmd": "ATTR_SET_SERVICE", "msgId": "1", "lightSwitch": 1}))
        c.cloud_says(*says(SERIAL, "service", {"cmd": "ATTR_GET_SERVICE", "msgId": "2"}))
        await settle(lambda: len(r.learned) == 2)
        assert all(not e["delivered"] and "could not publish" in e["why"] for e in r.learned)
        assert r.sessions[SERIAL].connected
    finally:
        await _stop_all(r)


async def test_the_service_can_publish_a_relayed_message_only_while_connected():
    service = Service(timezone.utc)
    with pytest.raises(RuntimeError, match="not connected"):
        await service.publish_raw(sub("service"), b"{}")
    sent = []

    async def publish(topic, body):
        sent.append((topic, body))
    service.attach_publisher(publish)
    await service.publish_raw(sub("service"), b"{}")
    assert sent == [(sub("service"), b"{}")]


def test_the_smart_flow_mode_is_relayed_to_a_cordless_and_to_no_other_fountain():
    from localpaw.manufacturers.petlibro.upstream import relay_decision
    msg = {"cmd": "ATTR_SET_SERVICE", "msgId": "5", "ts": 1, "useWaterType": 2}
    out, _, _ = relay_decision("PLWF116", "service", msg, screen("service", msg))
    assert out is not None and out["useWaterType"] == 2
    for model in ("PLWF106", "PLWF105", "PLWF305"):
        assert relay_decision(model, "service", msg, screen("service", msg))[0] is None, model
    for bad in (3, -1, True, "2"):
        assert relay_decision("PLWF116", "service", {**msg, "useWaterType": bad}, screen("service", {**msg, "useWaterType": bad}))[0] is None
