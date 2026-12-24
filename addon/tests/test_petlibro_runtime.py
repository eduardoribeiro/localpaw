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
    low = petlibro_cards.card(dev(readings={"low_water": True, "water_grams": 700}))
    assert low["status"]["text"] == "Needs attention"
    full = petlibro_cards.card(dev(readings={"low_water": False, "water_grams": 2748}))
    assert full["alerts"] == [] and full["status"]["text"] == "Online"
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
    assert d["online"] and {k: v for k, v in d["readings"].items() if k in ("water_grams", "pump_on")} == {
        "water_grams": 1750.0, "pump_on": True}
    assert d["readings"]["filter_life_days"] == 30 and "filter_days" not in d["readings"], "no date, no days"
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


# ---- review follow-ups: zone sources, port clashes, a disabled install, dependencies ------------------------

def test_the_zone_order_is_option_then_home_assistant_then_tz_then_utc(monkeypatch):
    import localpaw.manufacturers.petlibro.runtime as mod
    monkeypatch.setenv("TZ", "Europe/Lisbon")
    monkeypatch.setattr(mod, "supervisor_timezone", lambda: "America/Denver")
    assert "America/Denver" in resolve_timezone("")[1] and "Home Assistant" in resolve_timezone("")[1]
    assert "Asia/Tokyo" in resolve_timezone("Asia/Tokyo")[1], "an explicit option wins over Home Assistant"
    monkeypatch.setattr(mod, "supervisor_timezone", lambda: "")
    assert "Europe/Lisbon" in resolve_timezone("")[1]
    monkeypatch.setattr(mod, "supervisor_timezone", lambda: "Nowhere/Land")
    assert "Europe/Lisbon" in resolve_timezone("")[1], "a zone the process cannot load falls through"


def test_the_supervisor_zone_is_read_from_its_info_and_a_failure_is_empty(monkeypatch):
    import io
    import localpaw.manufacturers.petlibro.runtime as mod
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    assert mod.supervisor_timezone() == ""
    monkeypatch.setenv("SUPERVISOR_TOKEN", "t")
    seen = {}

    def fake(req, timeout):
        seen["url"], seen["auth"] = req.full_url, req.get_header("Authorization")
        return io.BytesIO(json.dumps({"data": {"timezone": "Europe/Lisbon"}}).encode())
    monkeypatch.setattr(mod.urllib.request, "urlopen", fake)
    assert mod.supervisor_timezone() == "Europe/Lisbon"
    assert seen == {"url": "http://supervisor/info", "auth": "Bearer t"}
    monkeypatch.setattr(mod.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(OSError("down")))
    assert mod.supervisor_timezone() == ""


def test_a_disabled_install_does_not_ask_the_supervisor(monkeypatch):
    import localpaw.manufacturers.petlibro.runtime as mod
    monkeypatch.setattr(mod, "supervisor_timezone", lambda: (_ for _ in ()).throw(AssertionError("asked")))
    PetlibroRuntime("/nonexistent-dir-for-test", 18830, False, "")


async def test_a_port_another_part_of_localpaw_uses_is_refused_and_nothing_binds(tmp_path):
    rt = PetlibroRuntime(str(tmp_path), 1883, True, "UTC",
                         reserved_ports={1883: "the PetKit MQTT listener", 443: "the PetKit MQTT TLS listener"})
    await rt.run()
    assert "PetKit MQTT listener" in rt.view()["error"] and not rt.view()["listening"]
    bad = PetlibroRuntime(str(tmp_path), 70000, True, "UTC")
    await bad.run()
    assert "not a valid port" in bad.view()["error"]


def test_a_disabled_install_lists_no_devices_even_if_some_were_enrolled_before(tmp_path):
    rt = runtime(tmp_path)
    rt.enrol(SERIAL, 30)
    rt.policy.authenticate(SERIAL, "u", "p")
    off = PetlibroRuntime(str(tmp_path), 0, False, "UTC")
    assert off.view()["devices"] == [] and off.view()["enabled"] is False


def test_the_time_zone_database_is_a_declared_dependency_so_alpine_can_resolve_a_zone():
    import pathlib
    from zoneinfo import ZoneInfo
    root = pathlib.Path(__file__).resolve().parent.parent
    assert "tzdata" in (root / "requirements.txt").read_text()
    assert "tzdata" in (root / "pyproject.toml").read_text()
    assert ZoneInfo("Europe/Lisbon") is not None


def test_the_petlibro_port_is_mapped_in_the_addon_and_clashes_with_no_other_declared_port():
    import pathlib
    import re
    text = (pathlib.Path(__file__).resolve().parent.parent / "config.yaml").read_text()
    block = text.split("\nports:\n", 1)[1].split("\nports_description:", 1)[0]
    ports = dict(re.findall(r"^  (\d+)/tcp: (\S+)", block, re.M))
    assert "18830" in ports and ports["18830"] == "null", "declared, unpublished until the owner maps it"
    assert len(ports) == len(set(ports)), "no container port is declared twice"
    assert re.search(r"^  petlibro_port: 18830$", text, re.M)


async def test_an_update_from_a_device_reaches_home_assistant_and_a_reconnect_replays_it(tmp_path):
    from localpaw.manufacturers.petlibro import ha as plha
    from localpaw.manufacturers.petlibro.service import DeviceState

    sent = []

    class Pub:
        connected = True

        async def publish_raw(self, topic, payload, *, retain=True):
            sent.append(topic)
            return True

    rt = runtime(tmp_path)
    hooks = []
    pub = Pub()
    pub.add_replay_hook = hooks.append
    pub.add_command_route = lambda *a: None
    rt.attach_ha(plha.PetlibroHA(pub), pub)
    rt.policy.open_enrolment(SERIAL, 30)
    rt.policy._devices[SERIAL] = {"username": "u", "password": "p"}
    st = DeviceState(SERIAL, "PLWF106", online=True, last_seen=time.time(), readings={"water_grams": 5})
    rt.service.devices[SERIAL] = st
    await rt._updated(st)
    assert any(t.endswith("/config") for t in sent) and any(t.endswith("/state") for t in sent)
    sent.clear()
    await hooks[0]()
    assert any(t.endswith("/config") for t in sent), "a reconnect announces everything again"


async def test_the_home_assistant_publisher_runs_every_replay_hook_and_survives_a_failing_one():
    from localpaw.ha.publisher import HAPublisher
    pub = HAPublisher(_EmptyRegistry(), {})
    ran = []

    async def bad():
        raise RuntimeError("boom")

    async def good():
        ran.append(1)
    pub.add_replay_hook(bad)
    pub.add_replay_hook(good)
    await pub._publish_all_discovery()
    assert ran == [1]


class _EmptyRegistry:
    def all(self):
        return []


async def test_a_command_from_a_home_assistant_topic_reaches_the_service_and_other_topics_do_not(tmp_path):
    from localpaw.manufacturers.petlibro import ha as plha

    class Pub:
        connected = True

        def __init__(self):
            self.routes = []

        async def publish_raw(self, *a, **k):
            return True

        def add_replay_hook(self, hook):
            pass

        def add_command_route(self, prefix, subscription, handler):
            self.routes.append((prefix, subscription, handler))

    pub = Pub()
    rt = runtime(tmp_path)
    rt.attach_ha(plha.PetlibroHA(pub), pub)
    (prefix, subscription, handler), = pub.routes
    assert prefix == "localpaw/petlibro/" and subscription == "localpaw/petlibro/+/cmd/+"
    seen = []

    async def fake(serial, control, on):
        seen.append((serial, control, on))
        return {"state": "sent", "detail": ""}
    rt.command = fake
    await handler(f"localpaw/petlibro/{SERIAL}/cmd/pump", b"OFF")
    assert seen == [(SERIAL, "pump", False)]


async def test_the_command_api_returns_a_receipt_and_rejects_nonsense(tmp_path):
    c, _ = await client(tmp_path)
    r = await c.post("/api/petlibro/command", json={"serial": SERIAL, "control": "valve", "on": True})
    assert r.status == 400
    r = await c.post("/api/petlibro/command", json={"serial": SERIAL, "control": "pump", "on": "yes"})
    assert r.status == 400
    r = await c.post("/api/petlibro/command", json={"serial": SERIAL, "control": "pump", "on": True})
    assert r.status == 400, "not enrolled"
    r = await c.post("/api/petlibro/command", json={"serial": SERIAL, "control": "flow_mode"})
    assert r.status == 400, "a flow control needs a value"
    r = await c.post("/api/petlibro/command", json={"serial": SERIAL, "control": "flow_mode", "value": "continuous"})
    assert r.status == 400, "well formed, but not enrolled"
    off, _ = await client(tmp_path, enabled=False)
    assert (await off.post("/api/petlibro/command", json={"serial": SERIAL, "control": "pump", "on": True})).status == 409


async def test_the_publisher_takes_petlibro_command_topics_out_of_the_petkit_stream():
    from localpaw.ha.publisher import HAPublisher

    class Msg:
        def __init__(self, topic, payload=b""):
            self.topic, self.payload = topic, payload

    async def stream():
        for m in (Msg("localpaw/petlibro/X/cmd/pump", b"ON"), Msg("localpaw/12/cmd/feed", b"1"),
                  Msg("localpaw/petlibro/Y/cmd/light", b"OFF")):
            yield m
    pub = HAPublisher(_EmptyRegistry(), {})
    got = []

    async def handler(topic, payload):
        got.append((topic, payload))
    pub.add_command_route("localpaw/petlibro/", "localpaw/petlibro/+/cmd/+", handler)
    passed = [str(m.topic) async for m in pub._routed(stream())]
    assert passed == ["localpaw/12/cmd/feed"], "PetKit's router never sees a Petlibro topic"
    assert got == [("localpaw/petlibro/X/cmd/pump", b"ON"), ("localpaw/petlibro/Y/cmd/light", b"OFF")]

    async def broken(topic, payload):
        raise RuntimeError("bad")
    pub2 = HAPublisher(_EmptyRegistry(), {})
    pub2.add_command_route("localpaw/petlibro/", "x", broken)
    assert [m async for m in pub2._routed(stream())][0].topic == "localpaw/12/cmd/feed", "a bad command is dropped"


async def test_a_command_for_an_enrolled_but_silent_device_is_a_rejected_receipt_with_a_reason(tmp_path):
    """The panel reads one shape: 200 with a receipt, and the reason when nothing was sent."""
    from localpaw.manufacturers.petkit.delivery import COMMAND_LOG
    c, rt = await client(tmp_path)
    rt.service.command_log = COMMAND_LOG  # what main/wiring.py does
    rt.policy._devices[SERIAL] = {"username": "u", "password": "p"}
    r = await c.post("/api/petlibro/command", json={"serial": SERIAL, "control": "light", "on": False})
    body = await r.json()
    assert r.status == 200 and body["state"] == "rejected" and body["request_id"]
    assert "not a connected Petlibro device" in body["detail"]
    again = await c.get(f"/api/commands/{body['request_id']}")
    assert again.status == 200 and (await again.json())["state"] == "rejected"


# ---- LPW-104: the feeding plan API (stored and shown, never sent) -------------------------------------------

FEEDER_SERIAL = "AF06ABC1234BD0001"
from localpaw.manufacturers.petlibro import plans as plans_module  # noqa: E402


async def test_a_feeding_plan_is_stored_shown_with_its_next_meal_and_is_not_on_the_device(tmp_path):
    c, rt = await client(tmp_path)
    rt.policy._devices[FEEDER_SERIAL] = {"username": "u", "password": "p"}
    r = await c.get(f"/api/petlibro/plan?serial={FEEDER_SERIAL}")
    got = await r.json()
    assert r.status == 200 and got["stored"] is False and got["meals"] == [] and got["on_device"] is False
    plan = {"serial": FEEDER_SERIAL, "meals": [{"at": "08:00", "days": [0, 1, 2, 3, 4, 5, 6], "portions": 2}]}
    r = await c.put("/api/petlibro/plan", json=plan)
    got = await r.json()
    assert r.status == 200 and got["stored"] is True and got["on_device"] is False
    assert got["meals"][0]["portions"] == 2 and isinstance(got["next_meal_at"], float) and got["next_meal_portions"] == 2
    assert "not been sent" in got["note"]
    # it appears as the device's next meal, and survives a restart of the runtime
    dev = next(d for d in rt.devices() if d["serial"] == FEEDER_SERIAL)
    assert dev["readings"]["next_meal_at"] == got["next_meal_at"]
    again = runtime(tmp_path)
    again.policy._devices[FEEDER_SERIAL] = {"username": "u", "password": "p"}
    assert again.plan(FEEDER_SERIAL)["meals"][0]["at"] == "08:00"


async def test_a_bad_plan_a_fountain_and_an_unknown_device_are_refused_and_nothing_is_stored(tmp_path):
    c, rt = await client(tmp_path)
    rt.policy._devices[FEEDER_SERIAL] = {"username": "u", "password": "p"}
    rt.policy._devices[SERIAL] = {"username": "u", "password": "p"}
    for body, why in (({"serial": FEEDER_SERIAL, "meals": [{"at": "8am", "portions": 1}]}, "bad time"),
                      ({"serial": FEEDER_SERIAL, "meals": [{"at": "08:00", "portions": 99}]}, "too many portions"),
                      ({"serial": FEEDER_SERIAL}, "no meals"),
                      ({"serial": SERIAL, "meals": []}, "a fountain has no plan"),
                      ({"serial": "AF06NOTENROLLED0", "meals": []}, "not enrolled")):
        r = await c.put("/api/petlibro/plan", json=body)
        assert r.status == 400, why
    assert rt.plans.get(FEEDER_SERIAL) is None and rt.plans.get(SERIAL) is None
    with pytest.raises(plans_module.PlanError, match="only a feeder"):
        rt.set_plan(SERIAL, [])
    off, _ = await client(tmp_path, enabled=False)
    assert (await off.put("/api/petlibro/plan", json={"serial": FEEDER_SERIAL, "meals": []})).status == 409
    assert (await off.get(f"/api/petlibro/plan?serial={FEEDER_SERIAL}")).status == 409


async def test_forgetting_a_device_forgets_its_plan(tmp_path):
    _, rt = await client(tmp_path)
    rt.policy._devices[FEEDER_SERIAL] = {"username": "u", "password": "p"}
    rt.set_plan(FEEDER_SERIAL, [{"at": "08:00", "portions": 1}])
    assert rt.plans.get(FEEDER_SERIAL) is not None
    rt.forget(FEEDER_SERIAL)
    assert rt.plans.get(FEEDER_SERIAL) is None


async def test_feed_now_through_the_api_needs_an_enrolled_online_feeder_and_a_whole_number_in_range(tmp_path):
    c, rt = await client(tmp_path)
    ask = {"serial": FEEDER_SERIAL, "control": "feed_now", "value": 2}
    assert (await c.post("/api/petlibro/command", json=ask)).status == 400, "not enrolled"
    assert (await c.post("/api/petlibro/command", json={"serial": FEEDER_SERIAL, "control": "feed_now"})).status == 400
    rt.policy._devices[FEEDER_SERIAL] = {"username": "u", "password": "p"}
    body = await (await c.post("/api/petlibro/command", json=ask)).json()
    assert body["state"] == "rejected" and "not a connected Petlibro device" in body["detail"], "nothing is queued"
    cards = await (await c.get("/api/petlibro")).json()
    assert cards.get("enabled") is True


def test_a_feeder_card_carries_the_feed_limit_of_its_model_and_a_fountain_has_none():
    from localpaw.manufacturers.petlibro import cards
    base = {"serial": "x", "online": True, "last_seen": 1, "readings": {}, "enrolled": True}
    assert cards.card({**base, "serial": "AF06ABC1234BD0001", "model": "PLAF301"})["petlibro"]["feed_limit"] == 12
    for serial, model in (("AF03ABC1234BD0001", "PLAF203"), ("AF04ABC1234BD0001", "PLAF108")):
        assert cards.card({**base, "serial": serial, "model": model})["petlibro"]["feed_limit"] == 5
    assert cards.card({**base, "serial": "AF01ABC1234BD0001", "model": "PLAF103"})["petlibro"]["feed_limit"] == 12
    assert cards.card({**base, "serial": "AF05ABC1234BD0001", "model": "PLAF109"})["petlibro"]["feed_limit"] == 0
    assert cards.card({**base, "serial": SERIAL, "model": "PLWF116"})["petlibro"]["feed_limit"] == 0


async def test_forgetting_through_the_api_clears_the_devices_entities_from_home_assistant(tmp_path):
    from localpaw.manufacturers.petlibro.ha import PetlibroHA

    class Pub:
        connected = True

        def __init__(self):
            self.sent = []

        async def publish_raw(self, topic, payload, *, retain=True):
            self.sent.append((topic, payload))
            return True
    c, rt = await client(tmp_path)
    try:
        pub = Pub()
        rt.ha = PetlibroHA(pub)
        rt.policy.open_enrolment(SERIAL)
        rt.policy.authenticate(SERIAL, "u", "p")
        assert (await c.post("/api/petlibro/forget", json={"serial": SERIAL})).status == 200
        assert pub.sent and all(p == "" and SERIAL in t for t, p in pub.sent)
        pub.sent.clear()
        assert (await c.post("/api/petlibro/forget", json={"serial": SERIAL})).status == 404
        assert pub.sent == [], "a device that was never there clears nothing"
    finally:
        await c.close()


# ---- LPW-110: the plan the feeder holds is known only after it acknowledged one ---------------------------------

async def test_the_plan_counts_as_held_only_after_an_acknowledgement_and_an_edit_unsets_it(tmp_path):
    rt = runtime(tmp_path)
    rt.policy._devices[FEEDER_SERIAL] = {"username": "u", "password": "p"}
    meals = [{"at": "12:00", "days": [0, 1, 2, 3, 4, 5, 6], "portions": 1}]
    rt.set_plan(FEEDER_SERIAL, meals)
    noon = 1_800_000_000 - (1_800_000_000 % 86400) + 43200
    assert rt._planned_feeds(FEEDER_SERIAL, noon - 60, noon + 60) is None, "stored but never acknowledged: unknown"
    items = rt._plan_wire(FEEDER_SERIAL)
    assert [i["executionTime"] for i in items] == ["12:00"] and items[0]["planId"] == plans_module.PLAN_ID_BASE
    rt.service.on_plan_acked(FEEDER_SERIAL)  # the feeder's code 0
    got = rt._planned_feeds(FEEDER_SERIAL, noon - 60, noon + 60)
    assert [(round(t), pid) for t, pid in got] == [(noon, plans_module.PLAN_ID_BASE)]
    assert rt.plan(FEEDER_SERIAL)["on_device"] is True
    again = runtime(tmp_path)  # the acknowledgement survives a restart
    again.policy._devices[FEEDER_SERIAL] = {"username": "u", "password": "p"}
    assert again.plan(FEEDER_SERIAL)["on_device"] is True
    rt.set_plan(FEEDER_SERIAL, [dict(meals[0], portions=2)])
    assert rt._planned_feeds(FEEDER_SERIAL, noon - 60, noon + 60) is None, "an edit is not on the feeder yet"
    assert rt.plan(FEEDER_SERIAL)["on_device"] is False


async def test_sending_a_plan_needs_a_stored_plan_and_a_connected_feeder(tmp_path):
    c, rt = await client(tmp_path)
    rt.policy._devices[FEEDER_SERIAL] = {"username": "u", "password": "p"}
    r = await c.post("/api/petlibro/plan/send", json={"serial": FEEDER_SERIAL})
    assert r.status == 400 and "no plan" in (await r.json())["error"]
    rt.set_plan(FEEDER_SERIAL, [{"at": "12:00", "days": [0, 1, 2, 3, 4, 5, 6], "portions": 1}])
    r = await c.post("/api/petlibro/plan/send", json={"serial": FEEDER_SERIAL})
    got = await r.json()
    assert r.status == 200 and got["state"] == "rejected", "the feeder has not connected"
    assert rt.plan(FEEDER_SERIAL)["on_device"] is False
