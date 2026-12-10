"""Adding, reading, writing and switching a direct accessory through the panel API."""
import pytest
from aiohttp.test_utils import TestClient, TestServer

from localpaw.devices.ble import BLERegistry
from localpaw.devices.ble.direct import DirectBLE, guess_ble_type
from localpaw.devices.ble.esphome import Advert
from localpaw.devices.registry import DeviceRegistry
from localpaw.http.handlers.ble_device import handle_ble_device  # noqa: F401  (the list the parent fetches)
from localpaw.web.hub import EventHub
from localpaw.web.panel import create_panel_app
from tests.test_ble_direct import MAC, FakeBackend, ctw3
import tests.test_ble_direct as td

RIGHT = td.RIGHT
SECRET = "aabbccddeeff"


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr("localpaw.devices.ble.direct.CTW3_LISTEN_SECONDS", 0.05)
    monkeypatch.setattr("localpaw.devices.ble.direct.STEP_DELAY", 0)
    monkeypatch.setattr("localpaw.devices.ble.direct.INFO_TIMEOUT", 0.02)


async def make(enabled=True, accepts=None):
    reg, ble = DeviceRegistry(), BLERegistry()
    reg.get_or_create(petkit_id=3, device_type="d4", serial_number="X")
    backend = FakeBackend(ctw3(accepts or {RIGHT})) if enabled else None
    if backend:
        async def scan(seconds=8.0):
            return [Advert(MAC, "Petkit_CTW3_100", -60, 1), Advert("11:22:33:44:55:66", "Phone", -40, 1),
                    Advert("AA:BB:CC:00:00:01", "Petkit_W5N", -70, 0)]
        backend.scan = scan
    direct = DirectBLE(backend, ble)
    app = create_panel_app(reg, ble, EventHub(), {"api_url": "http://x/6/", "mqtt_tls": True,
                           "mqtt_tls_port": 443, "capture": False, "capture_dir": "/nope"},
                           None, direct_ble=direct)
    c = TestClient(TestServer(app))
    await c.start_server()
    return c, reg, ble, direct


async def add(c, **over):
    body = {"ble_type": "ctw3", "mac": MAC, "secret": SECRET, "transport": "direct", **over}
    return await c.post("/api/ble", json=body)


async def test_a_direct_accessory_needs_a_configured_proxy():
    c, *_ = await make(enabled=False)
    try:
        r = await add(c)
        assert r.status == 409 and "ble_proxy_host" in (await r.json())["error"]
    finally:
        await c.close()


async def test_a_direct_accessory_needs_no_parent_and_is_listed_as_direct():
    c, _, ble, direct = await make()
    try:
        r = await add(c)
        assert r.status == 200
        acc = (await r.json())["accessories"][0]
        assert acc["transport"] == "direct" and acc["link_with"] == 0 and acc["parent_online"] is True
        assert acc["direct"]["enabled"] is True and acc["secret_set"] is True and "secret" not in acc
    finally:
        await c.close()


async def test_a_relayed_accessory_still_needs_its_device_and_a_k3_cannot_be_direct():
    c, *_ = await make()
    try:
        r = await add(c, transport="relay")
        assert r.status == 400 and "link_with" in (await r.json())["error"]
        k3 = await add(c, ble_type="k3", mac="AA:BB:CC:DD:EE:02")
        assert k3.status == 409 and "K3" in (await k3.json())["error"]
        assert (await add(c, transport="teleport")).status == 400
    finally:
        await c.close()


async def test_the_first_reading_is_taken_in_the_background_and_reaches_the_accessory():
    import asyncio
    c, _, ble, direct = await make()
    try:
        await add(c)
        for _ in range(50):
            await asyncio.sleep(0.02)
            if ble.get_by_mac(MAC).state:
                break
        assert ble.get_by_mac(MAC).state, "the add took a first reading by itself"
    finally:
        await c.close()


async def test_the_read_button_reads_directly_and_reports_why_when_it_cannot():
    c, _, ble, direct = await make(accepts={b"\x09" * 8})
    try:
        await add(c)
        dev = ble.get_by_mac(MAC)
        r = await c.post(f"/api/ble/{dev.petkit_id}/poll")
        body = await r.json()
        assert r.status == 502 and "rejected the pairing secret" in body["error"]
        assert body["direct"]["failures"] >= 1 and body["direct"]["last_ok"] is False
    finally:
        await c.close()


async def test_a_panel_write_goes_through_the_proxy_and_not_a_parent():
    c, _, ble, direct = await make()
    try:
        await add(c)
        dev = ble.get_by_mac(MAC)
        assert (await c.post(f"/api/ble/{dev.petkit_id}/poll")).status == 200   # a reading first: a write restates a block
        r = await c.post(f"/api/ble/{dev.petkit_id}/command", json={"entity": "ctw3_mode", "value": "smart"})
        body = await r.json()
        assert r.status == 200 and body["delivered"] == "ble-direct" and body["cmd"] == 220
        sent = [w[3] for link in direct._backend.links for w in link.written]
        assert 220 in sent
    finally:
        await c.close()


async def test_a_write_before_any_reading_is_refused_for_the_same_reason_as_a_relayed_one():
    c, _, ble, _ = await make()
    try:
        import asyncio
        await add(c)
        dev = ble.get_by_mac(MAC)
        for _ in range(100):  # let the add's own first reading land, then forget it
            await asyncio.sleep(0.02)
            if dev.state:
                break
        await asyncio.sleep(0.1)
        dev.state.clear()
        # a settings-block write restates the whole block, so it needs a reading first (a mode write does not)
        r = await c.post(f"/api/ble/{dev.petkit_id}/command", json={"entity": "ctw3_light", "value": "ON"})
        assert r.status == 400 and "no full status" in (await r.json())["error"]
    finally:
        await c.close()


async def test_scan_lists_petkit_accessories_with_the_model_guessed_from_the_name():
    c, _, ble, _ = await make()
    try:
        got = (await (await c.get("/api/ble/proxy/scan?seconds=3")).json())["devices"]
        assert [(d["ble_type"], d["mac"]) for d in got] == [("ctw3", MAC), ("w5", "AA:BB:CC:00:00:01")]
        await add(c)
        again = (await (await c.get("/api/ble/proxy/scan?seconds=3")).json())["devices"]
        assert again[0]["known_id"] is not None and again[1]["known_id"] is None
        everything = (await (await c.get("/api/ble/proxy/scan?all=1")).json())["devices"]
        assert len(everything) == 3
    finally:
        await c.close()


async def test_status_and_probe():
    c, *_ = await make()
    try:
        assert (await (await c.get("/api/ble/proxy")).json())["connected"] is True
        ok = await (await c.post("/api/ble/proxy/probe", json={"ble_type": "ctw3", "mac": MAC, "secret": SECRET})).json()
        assert ok["ok"] is True and ok["reading"]
        bad = await (await c.post("/api/ble/proxy/probe", json={"ble_type": "ctw3", "mac": MAC, "secret": "00"})).json()
        assert bad["ok"] is False
        assert (await c.post("/api/ble/proxy/probe", json={"ble_type": "toaster", "mac": MAC})).status == 400
    finally:
        await c.close()
    off, *_ = await make(enabled=False)
    try:
        assert (await (await off.get("/api/ble/proxy")).json())["configured"] is False
        assert (await off.get("/api/ble/proxy/scan")).status == 409
    finally:
        await off.close()


async def test_switching_transport_both_ways_and_the_parents_list_follows():
    c, reg, ble, _ = await make()
    try:
        await c.post("/api/ble", json={"ble_type": "ctw3", "mac": MAC, "secret": SECRET, "link_with": 3})
        dev = ble.get_by_mac(MAC)
        assert [d.petkit_id for d in ble.relay_for_parent(3)] == [dev.petkit_id]
        r = await c.post(f"/api/ble/{dev.petkit_id}/transport", json={"transport": "direct"})
        assert r.status == 200 and ble.relay_for_parent(3) == [] and dev.link_with == 3
        back = await c.post(f"/api/ble/{dev.petkit_id}/transport", json={"transport": "relay"})
        assert back.status == 200 and [d.petkit_id for d in ble.relay_for_parent(3)] == [dev.petkit_id]
        assert (await c.post(f"/api/ble/{dev.petkit_id}/transport", json={"transport": "x"})).status == 400
    finally:
        await c.close()


def test_the_model_is_guessed_from_what_the_accessory_advertises():
    assert guess_ble_type("Petkit_CTW3_100") == "ctw3" and guess_ble_type("Petkit_W5N") == "w5"
    assert guess_ble_type("Petkit_W4XUVC") == "w4" and guess_ble_type("Petkit_CTW2") == "ctw2"
    assert guess_ble_type("Pixel 8") is None and guess_ble_type("") is None


async def test_a_successful_read_now_says_it_went_through_the_proxy_and_carries_the_link_state():
    c, _, ble, _ = await make()
    try:
        await add(c)
        dev = ble.get_by_mac(MAC)
        body = await (await c.post(f"/api/ble/{dev.petkit_id}/poll")).json()
        assert body["via"] == "bluetooth proxy" and body["direct"]["last_success_at"]
    finally:
        await c.close()


async def test_the_card_stays_online_while_a_parent_relays_it_though_the_proxy_keeps_failing():
    import time
    c, _, ble, _ = await make(accepts={b"\x09" * 8})
    try:
        await add(c)
        dev = ble.get_by_mac(MAC)
        await c.post(f"/api/ble/{dev.petkit_id}/poll")           # the proxy attempt fails
        card = next(a for a in (await (await c.get("/api/ble")).json())["accessories"])
        assert card["parent_online"] is False
        dev.last_seen = time.time() - 30                            # then a relayed reading arrives
        card = next(a for a in (await (await c.get("/api/ble")).json())["accessories"])
        assert card["parent_online"] is True and card["direct"]["heard_via_parent"] is True
    finally:
        await c.close()
