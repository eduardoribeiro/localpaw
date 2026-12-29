"""Several Bluetooth proxies behind one backend."""
import pytest

from localpaw.config import Config, _proxy_list
from localpaw.devices.ble.esphome import Advert
from localpaw.devices.ble.gatt import LinkError
from localpaw.devices.ble.proxies import ProxySet

MAC = "A4:C1:38:E6:2B:9E"


class Fake:
    def __init__(self, host, hears=(), connect_error=None, scan_error=None):
        self.host, self.hears, self.connect_error, self.scan_error = host, list(hears), connect_error, scan_error
        self.tried = 0
        self.closed = False

    async def status(self):
        return {"configured": True, "connected": True, "host": self.host, "name": self.host, "error": ""}

    async def scan(self, seconds=8.0):
        if self.scan_error:
            raise LinkError(self.scan_error)
        return [Advert(m, "Petkit_CTW3_1", rssi, 1) for m, rssi in self.hears]

    async def connect(self, mac, timeout=20.0):
        self.tried += 1
        if self.connect_error:
            raise LinkError(self.connect_error)
        return f"link-{self.host}"

    async def close(self):
        self.closed = True


async def test_scan_merges_proxies_keeps_the_strongest_and_names_it():
    a, b = Fake("a", [(MAC, -80)]), Fake("b", [(MAC, -50), ("11:22:33:44:55:66", -90)])
    got = await ProxySet([a, b]).scan()
    assert [(x.address, x.rssi, x.via) for x in got] == [(MAC, -50, "b"), ("11:22:33:44:55:66", -90, "b")]


async def test_connect_prefers_the_proxy_that_heard_it_best_after_a_scan():
    a, b = Fake("a", [(MAC, -80)]), Fake("b", [(MAC, -50)])
    ps = ProxySet([a, b])
    await ps.scan()
    assert await ps.connect(MAC) == "link-b" and a.tried == 0


async def test_connect_falls_back_when_the_first_proxy_is_full():
    a, b = Fake("a", connect_error="no free slots"), Fake("b")
    ps = ProxySet([a, b])
    assert await ps.connect(MAC) == "link-b"
    assert await ps.connect(MAC) == "link-b" and a.tried == 1, "the proxy that worked is remembered"


async def test_every_proxy_failing_names_each_reason():
    ps = ProxySet([Fake("a", connect_error="full"), Fake("b", connect_error="cannot hear it")])
    with pytest.raises(LinkError) as e:
        await ps.connect(MAC)
    assert "a: full" in str(e.value) and "b: cannot hear it" in str(e.value)
    assert e.value.failures == [("a", "full"), ("b", "cannot hear it")], "the panel lists them one by one"


async def test_a_single_proxy_keeps_its_plain_error():
    with pytest.raises(LinkError, match="^full$"):
        await ProxySet([Fake("a", connect_error="full")]).connect(MAC)


async def test_scan_survives_one_proxy_down_but_not_all():
    ok = Fake("ok", [(MAC, -60)])
    assert len(await ProxySet([Fake("x", scan_error="down"), ok]).scan()) == 1
    with pytest.raises(LinkError):
        await ProxySet([Fake("x", scan_error="down"), Fake("y", scan_error="down")]).scan()


async def test_status_is_connected_if_any_proxy_is_and_lists_each():
    class Down(Fake):
        async def status(self):
            return {"configured": True, "connected": False, "host": self.host, "error": "unreachable"}
    got = await ProxySet([Down("x"), Fake("y")]).status()
    assert got["connected"] and len(got["proxies"]) == 2
    none = await ProxySet([Down("x")]).status()
    assert not none["connected"] and none["error"] == "unreachable"


async def test_close_closes_all():
    a, b = Fake("a"), Fake("b")
    await ProxySet([a, b]).close()
    assert a.closed and b.closed


def test_the_extra_proxies_option_is_read_leniently():
    assert _proxy_list([{"host": " 10.0.0.2 ", "key": "k"}, {"port": 1}, "junk", {"host": "h", "port": "x"}]) == [
        {"host": "10.0.0.2", "port": 6053, "key": "k", "password": ""},
        {"host": "h", "port": 6053, "key": "", "password": ""}]
    assert _proxy_list(None) == [] and Config().ble_extra_proxies == []


async def test_a_scan_through_proxies_that_do_not_listen_is_refused_with_the_reason():
    quiet = Fake("a", scan_error="LocalPaw is not listening on this Bluetooth proxy, so it cannot scan")
    with pytest.raises(LinkError, match="not listening"):
        await ProxySet([quiet, Fake("b", scan_error="LocalPaw is not listening on this Bluetooth proxy")]).scan()


def test_every_proxy_built_from_the_settings_follows_the_listen_option():
    import inspect
    from localpaw.devices.ble import settings
    src = inspect.getsource(settings)
    assert 'listen = bool(self.get("ble_proxy_listen"))' in src
    assert src.count("listen=listen") == 2, "the primary proxy and the extra ones"
