"""The ESPHome Bluetooth proxy backend, against a fake `aioesphomeapi` client."""
import asyncio
from types import SimpleNamespace as NS

import pytest

from localpaw.devices.ble.esphome import (
    FEATURE_ACTIVE_CONNECTIONS, FEATURE_REMOTE_CACHING, ESPHomeBackend, explain, format_mac, parse_mac,
)
from localpaw.devices.ble.framing import raw_ble_frame
from localpaw.devices.ble.gatt import (
    CMD_TIME_SYNC, CMD_VERIFY, NOTIFY_UUID, SERVICE_UUID, WRITE_UUID, GattSession, LinkError,
)

MAC = "A4:C1:38:E6:2B:9E"
ADDR = int(MAC.replace(":", ""), 16)
WRITE_H, NOTIFY_H = 30, 28


def adv(address=ADDR, name=b"Petkit_CTW3_100", rssi=-61, address_type=1):
    return NS(address=address, name=name, rssi=rssi, address_type=address_type)


class FakeClient:
    """Just enough of `APIClient`: records calls, plays adverts, and runs an 'accessory'."""

    def __init__(self, flags=FEATURE_ACTIVE_CONNECTIONS | FEATURE_REMOTE_CACHING, adverts=(),
                 services=None, connect_error=None, mtu=247, secret=bytes(8)):
        self.flags, self.adverts, self.mtu, self.secret = flags, list(adverts), mtu, secret
        self.connect_error = connect_error
        self.api_version = (1, 10)
        self.calls, self.writes, self.notify_cb = [], [], None
        self.services = services if services is not None else NS(services=[NS(
            uuid=SERVICE_UUID, characteristics=[NS(uuid=NOTIFY_UUID, handle=NOTIFY_H),
                                                NS(uuid=WRITE_UUID, handle=WRITE_H)])])

    async def connect(self, on_stop=None, login=False, log_errors=True):
        self.calls.append(("connect", login))
        if self.connect_error:
            raise self.connect_error

    async def device_info(self):
        flags = self.flags
        return NS(name="ble-proxy-hall", bluetooth_proxy_feature_flags_compat=lambda v: flags)

    async def disconnect(self, force=False):
        self.calls.append(("disconnect",))

    def subscribe_bluetooth_le_advertisements(self, cb):
        for a in self.adverts:
            asyncio.get_running_loop().call_soon(cb, a)
        return lambda: self.calls.append(("unsub_adverts",))

    async def bluetooth_device_connect(self, address, on_state, timeout=30.0, disconnect_timeout=20.0,
                                       feature_flags=0, has_cache=False, address_type=None):
        if address_type is None:
            raise ValueError("address_type is required")
        self.calls.append(("device_connect", address, address_type, feature_flags))
        on_state(True, self.mtu, 0)
        return lambda: self.calls.append(("unsub_state",))

    async def bluetooth_gatt_get_services(self, address):
        return self.services

    async def bluetooth_gatt_start_notify(self, address, handle, cb):
        self.notify_cb = cb

        async def stop():
            self.calls.append(("stop_notify", handle))
        return stop, lambda: None

    async def bluetooth_gatt_write(self, address, handle, data, response):
        self.writes.append((handle, bytes(data), response))
        if handle != WRITE_H:
            return
        # reassemble nothing: a whole frame in one chunk is enough for the fake accessory
        cmd, seq, payload = data[3], data[5], bytes(data[8:-1])
        if cmd == CMD_VERIFY:
            reply = raw_ble_frame(86, seq, b"\x01" if payload == self.secret else b"\x00", 2)
        elif cmd == CMD_TIME_SYNC:
            reply = raw_ble_frame(84, seq, b"\x01", 2)
        elif cmd == 210:
            reply = raw_ble_frame(210, seq, b"\x01\x02", 2)
        else:
            return
        for i in range(0, len(reply), 20):  # arrive in default-MTU pieces
            self.notify_cb(NOTE_HANDLE, bytearray(reply[i:i + 20]))

    async def bluetooth_device_disconnect(self, address, timeout=20.0):
        self.calls.append(("device_disconnect", address))


NOTE_HANDLE = NOTIFY_H


def backend(client, listen=True):
    """`listen=True` unless a test is about the default: LocalPaw does not listen on a proxy by default."""
    return ESPHomeBackend("192.168.0.80", 6053, "key", client_factory=lambda: client, listen=listen)


# --- the proxy itself -----------------------------------------------------------------------------------

async def test_status_reports_a_reachable_active_proxy():
    c = FakeClient()
    got = await backend(c).status()
    assert got["connected"] and got["name"] == "ble-proxy-hall" and ("connect", True) in c.calls


async def test_a_passive_proxy_is_refused_with_the_fix():
    got = await backend(FakeClient(flags=FEATURE_REMOTE_CACHING)).status()
    assert not got["connected"] and "active: true" in got["error"]


async def test_an_old_esphome_is_refused_with_the_fix():
    got = await backend(FakeClient(flags=FEATURE_ACTIVE_CONNECTIONS)).status()
    assert not got["connected"] and "2022.12" in got["error"]


async def test_an_unreachable_proxy_is_a_sentence():
    got = await backend(FakeClient(connect_error=OSError("No route to host"))).status()
    assert not got["connected"] and "cannot reach the proxy" in got["error"]


def test_explain_names_the_setting_to_check():
    class InvalidEncryptionKeyAPIError(Exception): ...
    class InvalidAuthAPIError(Exception): ...
    assert "ble_proxy_key" in explain(InvalidEncryptionKeyAPIError("bad"))
    assert "ble_proxy_password" in explain(InvalidAuthAPIError("bad"))
    assert "did not answer" in explain(asyncio.TimeoutError())


def test_mac_forms_round_trip():
    assert format_mac(ADDR) == MAC and parse_mac(MAC) == ADDR and parse_mac(MAC.lower().replace(":", "-")) == ADDR


# --- hearing ------------------------------------------------------------------------------------------------

async def test_scan_lists_what_the_proxy_hears_strongest_first_once_per_address():
    c = FakeClient(adverts=[adv(rssi=-80), adv(address=1, name=b"Other", rssi=-40), adv(rssi=-61)])
    got = await backend(c).scan(0.05)
    assert [a.name for a in got] == ["Other", "Petkit_CTW3_100"] and got[1].rssi == -61
    assert ("unsub_adverts",) in c.calls


# --- connecting -----------------------------------------------------------------------------------------------

async def test_connect_learns_the_address_type_from_an_advert_and_passes_it():
    c = FakeClient(adverts=[adv(address_type=1)])
    link = await backend(c).connect(MAC)
    assert ("device_connect", ADDR, 1, FEATURE_ACTIVE_CONNECTIONS | FEATURE_REMOTE_CACHING) in c.calls
    await link.close()


async def test_connect_blind_tries_both_address_types_when_nothing_is_heard(monkeypatch):
    """Home Assistant may hold the proxy's advert listener: nothing heard, yet the accessory is there."""
    monkeypatch.setattr("localpaw.devices.ble.esphome.DISCOVERY_SECONDS", 0.05)
    c = FakeClient()
    real = c.bluetooth_device_connect

    async def only_random(address, on_state, **kw):
        if kw["address_type"] == 0:
            raise TimeoutError("no such device")
        return await real(address, on_state, **kw)
    c.bluetooth_device_connect = only_random
    link = await backend(c).connect(MAC)
    assert ("device_connect", ADDR, 1, FEATURE_ACTIVE_CONNECTIONS | FEATURE_REMOTE_CACHING) in c.calls
    await link.close()


async def test_connect_says_when_it_could_neither_hear_nor_reach_the_accessory(monkeypatch):
    monkeypatch.setattr("localpaw.devices.ble.esphome.DISCOVERY_SECONDS", 0.05)
    c = FakeClient()

    async def never(address, on_state, **kw):
        raise TimeoutError("no such device")
    c.bluetooth_device_connect = never
    with pytest.raises(LinkError, match="did not hear"):
        await backend(c).connect(MAC)


async def test_raw_advertisements_are_used_when_the_proxy_supports_them_and_the_name_is_read():
    name = b"Petkit_CTW3_100"
    data = bytes([2, 0x01, 0x06, len(name) + 1, 0x09]) + name
    c = FakeClient(flags=FEATURE_ACTIVE_CONNECTIONS | FEATURE_REMOTE_CACHING | (1 << 5))

    def raw(cb):
        asyncio.get_running_loop().call_soon(
            cb, NS(advertisements=[NS(address=ADDR, rssi=-55, address_type=1, data=data)]))
        return lambda: None
    c.subscribe_bluetooth_le_raw_advertisements = raw
    c.subscribe_bluetooth_le_advertisements = lambda cb: (_ for _ in ()).throw(AssertionError("legacy"))
    b = backend(c)
    await b._ensure()
    got = await b.scan(0.1)
    assert [(a.address, a.name, a.rssi) for a in got] == [(MAC, "Petkit_CTW3_100", -55)]


async def test_connect_fails_clearly_when_it_is_not_a_petkit_accessory(monkeypatch):
    with pytest.raises(LinkError, match="0xAAA0"):
        await backend(FakeClient(adverts=[adv()], services=NS(services=[]))).connect(MAC)


async def test_the_whole_handshake_and_a_reading_work_through_the_fake_proxy():
    c = FakeClient(adverts=[adv()], secret=bytes.fromhex("aabbccddeeff0000"))
    link = await backend(c).connect(MAC)
    s = GattSession(link)
    await s.verify(bytes.fromhex("aabbccddeeff0000"))
    await s.time_sync()
    reply = await s.request(210)
    assert reply.data == b"\x01\x02", "the frame came back in 20-byte pieces and was reassembled"
    await s.close()
    assert ("stop_notify", NOTIFY_H) in c.calls and ("device_disconnect", ADDR) in c.calls


async def test_writes_are_split_to_the_link_size():
    for mtu, expected in ((23, 20), (247, 244)):
        c = FakeClient(adverts=[adv()], mtu=mtu)
        link = await backend(c).connect(MAC)
        await link.write(b"x" * 600)
        sizes = [len(w[1]) for w in c.writes]
        assert max(sizes) == expected and sum(sizes) == 600
        assert all(w[0] == WRITE_H and w[2] is False for w in c.writes), "write without response"
        await link.close()


async def test_closing_twice_is_harmless():
    c = FakeClient(adverts=[adv()])
    link = await backend(c).connect(MAC)
    await link.close()
    await link.close()
    assert [x for x in c.calls if x[0] == "device_disconnect"] == [("device_disconnect", ADDR)]


async def test_a_dropped_link_refuses_writes():
    c = FakeClient(adverts=[adv()])
    link = await backend(c).connect(MAC)
    link.dropped.set()
    with pytest.raises(LinkError, match="down"):
        await link.write(b"x")


def test_the_feature_constants_match_the_installed_library():
    aioesphomeapi = pytest.importorskip("aioesphomeapi")
    assert int(aioesphomeapi.BluetoothProxyFeature.ACTIVE_CONNECTIONS) == FEATURE_ACTIVE_CONNECTIONS
    assert int(aioesphomeapi.BluetoothProxyFeature.REMOTE_CACHING) == FEATURE_REMOTE_CACHING


# --- slots are released, whatever happens ---------------------------------------------------------------

async def test_cancelling_mid_connect_asks_the_proxy_to_let_go(monkeypatch):
    c = FakeClient(adverts=[adv()])

    async def hang(*a, **k):
        await asyncio.sleep(60)
    c.bluetooth_device_connect = hang
    b = backend(c)
    task = asyncio.ensure_future(b.connect(MAC))
    await asyncio.sleep(0.2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert ("device_disconnect", ADDR) in c.calls


async def test_a_failed_setup_releases_the_connection():
    c = FakeClient(adverts=[adv()], services=NS(services=[]))
    with pytest.raises(LinkError):
        await backend(c).connect(MAC)
    assert ("device_disconnect", ADDR) in c.calls and ("unsub_state",) in c.calls


async def test_a_write_error_is_a_link_error_not_a_raw_exception():
    c = FakeClient(adverts=[adv()])
    link = await backend(c).connect(MAC)

    async def boom(*a, **k):
        raise RuntimeError("proxy said no")
    c.bluetooth_gatt_write = boom
    with pytest.raises(LinkError):
        await link.write(b"x")
    await link.close()


async def test_a_dropped_api_connection_is_reopened_next_time():
    clients = []

    def factory():
        c = FakeClient(adverts=[adv()])
        clients.append(c)
        return c
    b = ESPHomeBackend("h", 6053, "k", client_factory=factory)
    link = await b.connect(MAC)

    async def gone(*a, **k):
        raise ConnectionResetError("proxy rebooted")
    clients[0].bluetooth_gatt_write = gone
    with pytest.raises(LinkError):
        await link.write(b"x")
    await asyncio.sleep(0)
    await b.connect(MAC)
    assert len(clients) == 2


async def test_closing_a_dead_proxy_does_not_hang(monkeypatch):
    import localpaw.devices.ble.esphome as mod
    monkeypatch.setattr(mod, "RELEASE_TIMEOUT", 0.1)
    c = FakeClient(adverts=[adv()])
    link = await backend(c).connect(MAC)

    async def hang(*a, **k):
        await asyncio.sleep(60)
    c.bluetooth_device_disconnect = hang
    await asyncio.wait_for(link.close(), 2)


def test_the_option_text_says_a_proxy_home_assistant_uses_does_not_work():
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[1]
    for f in ("DOCS.md", "config.yaml", "translations/en.yaml"):
        text = (root / f).read_text()
        assert "answers" in text and "Home Assistant" in text, f


def test_the_connect_log_names_the_signal_strength_the_proxy_heard():
    import inspect
    from localpaw.devices.ble import esphome
    src = inspect.getsource(esphome.ESPHomeBackend.connect)
    assert "dBm" in src and "self._rssi" in src


# --- LPW-142: a proxy has one subscriber, so LocalPaw does not listen unless told the proxy is its own ---------

async def test_by_default_localpaw_never_subscribes_to_advertisements_so_it_cannot_take_the_proxy_from_ha():
    c = FakeClient(adverts=[adv(address_type=1)])
    b = backend(c, listen=False)
    assert b.listen is False
    with pytest.raises(LinkError, match="not listening"):
        await b.scan(0.05)
    assert not any(call[0] in ("adverts", "unsub_adverts") for call in c.calls), "no subscription was made"
    link = await b.connect(MAC)
    assert not any(call[0] in ("adverts", "unsub_adverts") for call in c.calls), "connecting subscribes to nothing"
    await link.close()


async def test_not_listening_the_connection_tries_both_address_types_and_the_failure_names_the_setting(monkeypatch):
    c = FakeClient()
    tried = []

    async def never(address, on_state, **kw):
        tried.append(kw["address_type"])
        raise TimeoutError("Timeout waiting for connect response")
    c.bluetooth_device_connect = never
    with pytest.raises(LinkError, match="ble_proxy_listen") as e:
        await backend(c, listen=False).connect(MAC)
    assert tried == [0, 1] and "Home Assistant" in str(e.value)


async def test_status_says_whether_localpaw_listens_on_the_proxy():
    assert (await backend(FakeClient(), listen=False).status())["listening"] is False
    assert (await backend(FakeClient(), listen=True).status())["listening"] is True
