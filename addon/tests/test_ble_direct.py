"""The manager for direct accessories, against a fake backend (no radio, no proxy)."""
import asyncio
import base64

import pytest

from localpaw.devices.ble import BLERegistry
import time

from localpaw.devices.ble.direct import (
    BACKOFF_CAP_SECONDS,
    HEARD_RECENTLY_SECONDS,
    HINT_AFTER_FAILURES,
    DirectBLE,
)
from localpaw.devices.ble.proxies import ProxiesFailed
from localpaw.devices.ble.framing import raw_ble_frame
from localpaw.devices.ble.gatt import CMD_TIME_SYNC, CMD_VERIFY, LinkError
from tests.test_ble_gatt import FakeLink

CTW3_PUSH = base64.b64decode("AQEBAgAAAAAAAADd22EBAAC7gAAUERB8ZAAKCfoIAwMAGQ4QAAIAAAAA")
MAC = "A4:C1:38:E6:2B:9E"


@pytest.fixture(autouse=True)
def quick_listen(monkeypatch):
    # a CTW3 is listened to for 1.5 s after connecting; the fakes answer at once
    monkeypatch.setattr("localpaw.devices.ble.direct.CTW3_LISTEN_SECONDS", 0.05)
    monkeypatch.setattr("localpaw.devices.ble.direct.STEP_DELAY", 0)
    monkeypatch.setattr("localpaw.devices.ble.direct.INFO_TIMEOUT", 0.02)


def frame(cmd, data=b"", seq=0):
    return raw_ble_frame(cmd, seq, data, 2)


def ctw3(accepts, push=True):
    """An accessory that accepts the secrets in `accepts`, answers 210 and pushes a status (230)."""
    def respond(w):
        cmd, seq, payload = w[3], w[5], w[8:-1]
        if cmd == CMD_VERIFY:
            return [frame(86, b"\x01" if payload in accepts else b"\x00", seq=seq)]
        if cmd == CMD_TIME_SYNC:
            return [frame(84, b"\x01", seq=seq)]
        if cmd == 210:
            return [frame(210, b"\x00" * 4, seq=seq)] + ([frame(230, CTW3_PUSH)] if push else [])
        if cmd == 220:
            return [frame(220, b"\x01", seq=seq)]
        return []
    return respond


class FakeBackend:
    name = "fake"

    def __init__(self, responder, fail=None):
        self.responder, self.fail = responder, fail
        self.connects, self.links, self.active, self.max_active = 0, [], 0, 0

    async def connect(self, mac, timeout=20.0):
        if self.fail:
            raise LinkError(self.fail)
        self.connects += 1
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        link = FakeLink(self.responder)
        close = link.close

        async def closing():
            self.active -= 1
            await close()
        link.close = closing
        self.links.append(link)
        await asyncio.sleep(0)
        return link

    async def scan(self, seconds=8.0):
        return []

    async def status(self):
        return {"configured": True, "connected": True, "name": "fake"}

    async def close(self):
        pass


def setup(responder, secret="aabbccddeeff", **kw):
    ble = BLERegistry()
    dev = ble.register(ble_type="ctw3", petkit_id=900001, mac=MAC, secret=secret, link_with=3,
                       transport="direct")
    updates = []

    async def on_update(d):
        updates.append(d.petkit_id)
    backend = FakeBackend(responder, **kw)
    return DirectBLE(backend, ble, on_update), backend, dev, updates


RIGHT = bytes.fromhex("aabbccddeeff0000")
LEFT = bytes.fromhex("0000aabbccddeeff")


async def test_a_reading_decodes_into_the_accessory_and_publishes():
    direct, backend, dev, updates = setup(ctw3({RIGHT}))
    assert await direct.read(dev) is True
    assert dev.state and dev.last_seen > 0 and updates == [900001]
    assert direct.last[900001]["ok"] is True
    assert backend.links[0].closed, "the link is always hung up"


async def test_the_other_padding_is_tried_on_a_fresh_connection_and_remembered():
    direct, backend, dev, _ = setup(ctw3({LEFT}))
    assert await direct.read(dev) is True
    assert backend.connects == 2, "right-padded was rejected, left-padded accepted on a new link"
    assert await direct.read(dev) is True
    assert backend.connects == 3, "the accepted form goes first next time"


async def test_a_secret_nobody_accepts_is_reported_and_changes_nothing():
    direct, backend, dev, updates = setup(ctw3({b"\x09" * 8}))
    assert await direct.read(dev) is False
    assert "rejected the pairing secret" in direct.last[900001]["error"]
    assert not dev.state and not updates
    assert all(l.closed for l in backend.links)


async def test_a_secret_that_is_not_hex_is_refused_without_connecting():
    direct, backend, dev, _ = setup(ctw3({RIGHT}), secret="not-hex!")
    assert await direct.read(dev) is False and backend.connects == 0


async def test_an_unreachable_accessory_is_a_sentence_not_an_exception():
    direct, _, dev, _ = setup(ctw3({RIGHT}), fail="the proxy cannot hear A4:C1:38:E6:2B:9E")
    assert await direct.read(dev) is False
    assert "cannot hear" in direct.last[900001]["error"]
    assert await direct.write(dev, 220, b"\x01\x01\x01") is False


async def test_a_write_sends_the_frame_then_reads_the_state_back_in_the_same_link():
    direct, backend, dev, updates = setup(ctw3({RIGHT}))
    assert await direct.write(dev, 220, b"\x01\x01\x01") is True
    cmds = [w[3] for w in backend.links[0].written]
    assert cmds == [213, CMD_VERIFY, CMD_TIME_SYNC, 220, 210] and backend.connects == 1
    assert updates == [900001], "the confirmation read is what updates the state"


async def test_disabled_without_a_backend():
    ble = BLERegistry()
    dev = ble.register(ble_type="ctw3", petkit_id=900001, mac=MAC, transport="direct")
    direct = DirectBLE(None, ble)
    assert not direct.enabled and (await direct.status())["configured"] is False
    assert await direct.read(dev) is False
    assert await direct.poll_once() == 0


async def test_one_radio_operation_at_a_time():
    direct, backend, dev, _ = setup(ctw3({RIGHT}))
    await asyncio.gather(direct.read(dev), direct.read(dev), direct.read(dev))
    assert backend.connects == 3 and backend.max_active == 1


async def test_probe_connects_and_decodes_without_registering_anything():
    direct, backend, _, _ = setup(ctw3({RIGHT}))
    got = await direct.probe("ctw3", MAC, "aabbccddeeff")
    assert got["ok"] is True and got["reading"]
    bad = await DirectBLE(FakeBackend(ctw3({b"\x09" * 8})), None).probe("ctw3", MAC, "aabbccddeeff")
    assert bad["ok"] is False and "rejected" in bad["error"]
    silent = await DirectBLE(FakeBackend(ctw3({RIGHT}, push=False)), None).probe("ctw3", MAC, "aabbccddeeff")
    assert silent["ok"] is False and "nothing" in silent["error"]


async def test_polling_reads_only_direct_accessories_that_are_due_and_backs_off_on_failure():
    direct, backend, dev, _ = setup(ctw3({b"\x09" * 8}))
    relay = direct._registry.register(ble_type="ctw3", petkit_id=900002, mac="AA:BB:CC:DD:EE:01",
                                      link_with=3)
    assert relay.transport == "relay"
    assert await direct.poll_once() == 1, "the relayed accessory is not ours to poll"
    assert await direct.poll_once() == 0, "a failure waits before the next try"
    first = direct._next_try[900001]
    direct._next_try[900001] = 0
    await direct.poll_once()
    assert direct._next_try[900001] > first and direct._next_try[900001] - first < BACKOFF_CAP_SECONDS * 2


async def test_an_unexpected_error_in_one_accessory_is_recorded_and_does_not_escape(caplog):
    direct, backend, dev, _ = setup(ctw3({RIGHT}))

    async def explode(*a, **k):
        raise RuntimeError("library bug")
    backend.connect = explode
    assert await direct.read(dev) is False
    assert "unexpected error" in direct.last[dev.petkit_id]["error"]
    direct._next_try[dev.petkit_id] = 0
    assert await direct.poll_once() == 1, "the pass survives and counts the attempt"
    assert await direct.probe("ctw3", MAC, "aabbccddeeff") == {
        "ok": False, "error": "unexpected error: RuntimeError: library bug"}


async def test_the_link_view_says_when_it_last_worked_what_failed_and_when_it_tries_next():
    direct, backend, dev, _ = setup(ctw3({RIGHT}))
    assert await direct.read(dev) is True
    ok = direct.view(dev)
    assert ok["last_success_at"] and ok["failures"] == 0 and ok["summary"] == "" and ok["hint"] == ""
    assert ok["next_try_at"] > ok["last_success_at"], "an asked-for reading pushes the next poll out"

    async def refuse(*a, **k):
        raise ProxiesFailed([("192.168.0.182", "timed out"), ("192.168.0.46", "timed out")])
    backend.connect = refuse
    for _ in range(HINT_AFTER_FAILURES):
        assert await direct.read(dev) is False
    bad = direct.view(dev)
    assert bad["last_ok"] is False and bad["failures"] == HINT_AFTER_FAILURES
    assert bad["last_success_at"] == ok["last_success_at"], "a failure does not forget the last success"
    assert "192.168.0.182" in bad["summary"] and "timed out" not in bad["summary"]
    assert bad["proxies"] == [{"proxy": "192.168.0.182", "error": "timed out"},
                              {"proxy": "192.168.0.46", "error": "timed out"}]
    assert bad["hint"], "after a few failures in a row the panel suggests what to try"


async def test_one_failure_keeps_its_own_sentence_and_shows_no_hint_yet():
    direct, backend, dev, _ = setup(ctw3({b"\x09" * 8}))
    assert await direct.read(dev) is False
    view = direct.view(dev)
    assert "rejected" in view["summary"] and view["proxies"] == [] and view["hint"] == ""
    assert view["failures"] == 1


async def test_an_accessory_a_parent_still_relays_is_reachable_though_every_direct_try_fails():
    direct, backend, dev, _ = setup(ctw3({b"\x09" * 8}))
    assert await direct.read(dev) is False
    assert direct.reachable(dev) is False, "nothing has been heard from it"
    dev.last_seen = time.time() - 60          # a D4's relayed reading was merged a minute ago
    assert direct.reachable(dev) is True
    view = direct.view(dev)
    assert view["last_ok"] is False and view["heard_recently"] and view["heard_via_parent"]
    dev.last_seen = time.time() - HEARD_RECENTLY_SECONDS - 60
    assert direct.reachable(dev) is False and direct.view(dev)["heard_via_parent"] is False
    dev.last_seen = time.time() - 60
    off = DirectBLE(None, direct._registry)
    assert off.reachable(dev) is False, "with no proxy configured it is not reachable by this route"


async def test_our_own_successful_read_is_not_reported_as_heard_through_a_parent():
    direct, backend, dev, _ = setup(ctw3({RIGHT}))
    assert await direct.read(dev) is True
    view = direct.view(dev)
    assert view["heard_recently"] is True and view["heard_via_parent"] is False


# --- the registry ---------------------------------------------------------------------------------

def test_a_direct_accessory_is_left_out_of_its_parents_relay_list_but_stays_linked():
    ble = BLERegistry()
    ble.register(ble_type="ctw3", petkit_id=1, mac="AA:BB:CC:DD:EE:01", link_with=3)
    ble.register(ble_type="ctw3", petkit_id=2, mac="AA:BB:CC:DD:EE:02", link_with=3, transport="direct")
    assert [d.petkit_id for d in ble.relay_for_parent(3)] == [1]
    assert {d.petkit_id for d in ble.get_linked(3)} == {1, 2}


def test_transport_persists_and_switching_it_counts_as_a_list_change():
    ble = BLERegistry()
    dev = ble.register(ble_type="ctw3", petkit_id=1, mac="AA:BB:CC:DD:EE:01", link_with=3)
    assert dev.to_dict()["transport"] == "relay"
    ble._list_changed.clear()
    ble.register(petkit_id=1, transport="direct")
    assert ble.list_recently_changed(3, 60), "the parent must refetch so it stops scanning for it"
    again = type(dev).from_dict(dev.to_dict())
    assert again.transport == "direct"


def test_old_saved_accessories_without_a_transport_are_relayed():
    from localpaw.devices.ble.registry import BLEDevice
    assert BLEDevice.from_dict({"ble_type": "ctw3", "petkit_id": 1}).transport == "relay"


async def test_the_connection_and_secret_check_are_logged(caplog):
    import logging
    caplog.set_level(logging.INFO, logger="localpaw.devices.ble.direct")
    direct, _, dev, _ = setup(ctw3({RIGHT}))
    await direct.read(dev)
    text = caplog.text
    assert "rejected secret form 1 of 3" not in text and "accepted secret form 0 of 3" in text
    bad, _, bdev, _ = setup(ctw3({b"\x09" * 8}))
    await bad.probe("ctw3", MAC, "aabbccddeeff")
    assert "rejected secret form 0 of 3" in caplog.text and "device id (no answer)" in caplog.text and "Testing" in caplog.text and "failed" in caplog.text


async def test_a_factory_fresh_accessory_is_verified_with_the_zero_secret():
    seen = []

    def respond(w):
        cmd, seq, payload = w[3], w[5], w[8:-1]
        if cmd == 213:
            return [frame(213, bytes(8), seq=seq)]
        if cmd == CMD_VERIFY:
            seen.append(bytes(payload))
            return [frame(86, b"\x01" if payload == bytes(8) else b"\x00", seq=seq)]
        return ctw3({bytes(8)})(w)
    direct, _, dev, _ = setup(respond)
    assert await direct.read(dev) is True and seen == [bytes(8)]


async def test_the_next_proxy_gets_a_short_wait_when_the_first_cannot_connect():
    import localpaw.devices.ble.proxies as mod
    from tests.test_ble_proxies import Fake
    waits = []

    class Slow(Fake):
        async def connect(self, mac, timeout=20.0):
            waits.append(timeout)
            return await super().connect(mac, timeout)
    a, b = Slow("a", connect_error="no"), Slow("b")
    await mod.ProxySet([a, b]).connect(MAC)
    assert waits == [mod.FALLBACK_TIMEOUT, 20.0]
