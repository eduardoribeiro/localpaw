"""Route B (ADR-0015, LPW-145): LocalPaw's Home Assistant Bluetooth backend against a fake Home Assistant, and the
companion integration's pipe against a fake radio. No Home Assistant, adapter or proxy needed."""
from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path

import pytest
import pytest_asyncio
from aiohttp import web

from localpaw.devices.ble.gatt import LinkError
from localpaw.devices.ble.homeassistant import NOT_INSTALLED, HomeAssistantBackend, websocket_url



class FakeHA:
    """A Home Assistant WebSocket that knows the `localpaw_ble` commands."""

    def __init__(self, token: str = "tok", installed: bool = True, open_error: str = "") -> None:
        self.token, self.installed, self.open_error = token, installed, open_error
        self.writes: list[bytes] = []
        self.unsubscribed: list[int] = []
        self.opened: dict | None = None
        self.send_notify_early = False
        self.sockets: list[web.WebSocketResponse] = []

    async def handler(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.sockets.append(ws)
        await ws.send_json({"type": "auth_required"})
        auth = await ws.receive_json()
        if auth.get("access_token") != self.token:
            await ws.send_json({"type": "auth_invalid"})
            return ws
        await ws.send_json({"type": "auth_ok"})
        async for msg in ws:
            data = msg.json()
            mid, kind = data["id"], data["type"]
            if not self.installed and kind.startswith("localpaw_ble/"):
                await ws.send_json({"id": mid, "type": "result", "success": False,
                                    "error": {"code": "unknown_command", "message": "Unknown command."}})
            elif kind == "localpaw_ble/info":
                await ws.send_json({"id": mid, "type": "result", "success": True,
                                    "result": {"version": "0.1.0", "links": 0,
                                               "scanners": [{"source": "AA", "name": "Kiosk proxy"}]}})
            elif kind == "localpaw_ble/scan":
                await ws.send_json({"id": mid, "type": "result", "success": True, "result": {"devices": [
                    {"address": "aa:bb:cc:dd:ee:01", "name": "CTW3", "rssi": -61, "source": "AA"}]}})
            elif kind == "localpaw_ble/open":
                self.opened = data
                if self.open_error:
                    await ws.send_json({"id": mid, "type": "result", "success": False,
                                        "error": {"code": "unreachable", "message": self.open_error}})
                    continue
                await ws.send_json({"id": mid, "type": "result", "success": True, "result": None})
                await ws.send_json({"id": mid, "type": "event", "event": {"type": "connected", "source": "AA",
                                                                          "rssi": -61, "mtu": 247}})
                await ws.send_json({"id": mid, "type": "event", "event": {"type": "notify", "data": "fafcfd01"}})
                self.open_id = mid
            elif kind == "localpaw_ble/write":
                self.writes.append(bytes.fromhex(data["data"]))
                await ws.send_json({"id": mid, "type": "result", "success": True, "result": None})
                await ws.send_json({"id": data["link"], "type": "event",
                                    "event": {"type": "notify", "data": "0a0b"}})
            elif kind == "unsubscribe_events":
                self.unsubscribed.append(data["subscription"])
                await ws.send_json({"id": mid, "type": "result", "success": True, "result": None})
        return ws


@pytest_asyncio.fixture
async def ha():
    fake = FakeHA()
    app = web.Application()
    app.router.add_get("/api/websocket", fake.handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = runner.addresses[0][1]
    fake.url = f"http://127.0.0.1:{port}"
    yield fake
    await runner.cleanup()


async def test_connect_write_notify_and_close(ha):
    backend = HomeAssistantBackend(ha.url, "tok")
    got: list[bytes] = []
    link = await backend.connect("aa:bb:cc:dd:ee:01", 5)
    link.set_notify(got.append)
    assert ha.opened["address"] == "AA:BB:CC:DD:EE:01"
    assert ha.opened["notify"].startswith("0000aaa1") and ha.opened["write"].startswith("0000aaa2")
    await link.write(b"\x01\x02")
    await asyncio.sleep(0.05)
    # the status the accessory pushed with the connection comes first, then the reply to the write
    assert ha.writes == [b"\x01\x02"] and got == [bytes.fromhex("fafcfd01"), bytes.fromhex("0a0b")]
    await link.close()
    await link.close()  # twice is fine
    assert ha.unsubscribed == [ha.open_id]
    with pytest.raises(LinkError):
        await link.write(b"x")
    await backend.close()


async def test_a_notification_sent_with_the_connection_is_not_lost(ha):
    backend = HomeAssistantBackend(ha.url, "tok")
    link = await backend.connect("aa:bb:cc:dd:ee:01", 5)
    got: list[bytes] = []
    await asyncio.sleep(0.05)
    link.set_notify(got.append)  # set after connect returned: what arrived meanwhile is delivered, in order
    assert got == [bytes.fromhex("fafcfd01")]
    await link.close()
    await backend.close()


async def test_status_and_scan(ha):
    backend = HomeAssistantBackend(ha.url, "tok")
    status = await backend.status()
    assert status["connected"] and status["name"] == "Kiosk proxy" and status["integration"] == "0.1.0"
    adverts = await backend.scan()
    assert adverts[0].address == "AA:BB:CC:DD:EE:01" and adverts[0].rssi == -61 and adverts[0].via == "Home Assistant"
    await backend.close()


async def test_missing_integration_says_how_to_install_it(ha):
    ha.installed = False
    backend = HomeAssistantBackend(ha.url, "tok")
    status = await backend.status()
    assert not status["connected"] and status["error"] == NOT_INSTALLED
    with pytest.raises(LinkError, match="HACS"):
        await backend.connect("aa:bb:cc:dd:ee:01", 2)
    await backend.close()


async def test_a_refused_connection_carries_homeassistants_reason(ha):
    ha.open_error = "Home Assistant's Bluetooth does not hear AA:BB"
    backend = HomeAssistantBackend(ha.url, "tok")
    with pytest.raises(LinkError, match="does not hear"):
        await backend.connect("aa:bb:cc:dd:ee:01", 2)
    await backend.close()


async def test_a_wrong_token_is_a_sentence_not_a_traceback(ha):
    backend = HomeAssistantBackend(ha.url, "wrong")
    status = await backend.status()
    assert not status["connected"] and "refused the access token" in status["error"]
    assert "wrong" not in status["error"]
    await backend.close()


async def test_no_credentials_and_unreachable_home_assistant(monkeypatch):
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    status = await HomeAssistantBackend("http://127.0.0.1:9", "").status()
    assert not status["connected"] and "no way to sign in" in status["error"]
    status = await HomeAssistantBackend("http://127.0.0.1:9", "tok").status()
    assert not status["connected"] and "cannot reach Home Assistant" in status["error"]


async def test_losing_home_assistant_marks_the_link_dropped(ha):
    backend = HomeAssistantBackend(ha.url, "tok")
    link = await backend.connect("aa:bb:cc:dd:ee:01", 5)
    await ha.sockets[0].close()
    await asyncio.wait_for(link.dropped.wait(), 2)
    with pytest.raises(LinkError):
        await link.write(b"x")
    await backend.close()


def test_websocket_url_forms(monkeypatch):
    assert websocket_url("http://ha.local:8123") == "ws://ha.local:8123/api/websocket"
    assert websocket_url("https://ha.example/") == "wss://ha.example/api/websocket"
    assert websocket_url("ha.local:8123") == "ws://ha.local:8123/api/websocket"
    assert websocket_url("ws://supervisor/core/websocket") == "ws://supervisor/core/websocket"
    monkeypatch.setenv("SUPERVISOR_TOKEN", "sup")
    backend = HomeAssistantBackend("", "")
    assert backend._url == "ws://supervisor/core/websocket" and backend._token == "sup"


# ---- the integration's pipe, against a fake radio ------------------------------------------------------------
def _pipe():
    path = Path(__file__).resolve().parents[2] / "custom_components" / "localpaw_ble" / "pipe.py"
    spec = importlib.util.spec_from_file_location("localpaw_ble_pipe", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["localpaw_ble_pipe"] = module
    spec.loader.exec_module(module)
    return module


class FakeClient:
    mtu_size = 247

    def __init__(self, fail_first_notify: bool = False) -> None:
        self.fail_first_notify = fail_first_notify
        self.cleared = 0
        self.written: list[bytes] = []
        self.disconnected = False
        self.cb = None

    async def start_notify(self, uuid, cb):
        if self.fail_first_notify and not self.cleared:
            raise RuntimeError("characteristic not found")
        self.cb = cb

    async def clear_cache(self):
        self.cleared += 1

    async def write_gatt_char(self, uuid, data, response=False):
        self.written.append(bytes(data))

    async def disconnect(self):
        self.disconnected = True


class FakeRadio:
    def __init__(self, client, appears_after: int = 0) -> None:
        self.client, self.looks = client, 0
        self.appears_after = appears_after
        self.on_disconnect = None

    def device(self, address):
        self.looks += 1
        return object() if self.looks > self.appears_after else None

    def describe(self, device):
        return {"source": "AA", "rssi": -60}

    async def connect(self, device, name, on_disconnect):
        self.on_disconnect = on_disconnect
        return self.client


async def test_pipe_opens_writes_and_reports_a_drop(monkeypatch):
    pipe = _pipe()
    monkeypatch.setattr(pipe, "NOTIFY_SETTLE_SECONDS", 0)
    events: list[dict] = []
    client = FakeClient()
    radio = FakeRadio(client)
    link, info = await pipe.open_link(radio, "AA:BB", "n", "w", 5, events.append)
    assert info == {"source": "AA", "rssi": -60, "mtu": 247}
    client.cb(None, bytearray(b"\x01\x02"))
    assert events == [{"type": "notify", "data": "0102"}]
    await link.write(b"\x09")
    assert client.written == [b"\x09"]
    radio.on_disconnect()
    assert events[-1] == {"type": "closed", "reason": "the accessory disconnected"}
    with pytest.raises(pipe.PipeError):
        await link.write(b"x")


async def test_pipe_waits_for_an_advertisement_then_gives_a_reason(monkeypatch):
    pipe = _pipe()
    monkeypatch.setattr(pipe, "NOTIFY_SETTLE_SECONDS", 0)
    monkeypatch.setattr(pipe, "ADVERT_POLL_SECONDS", 0.01)
    link, _ = await pipe.open_link(FakeRadio(FakeClient(), appears_after=3), "AA", "n", "w", 5, lambda e: None)
    assert link is not None
    with pytest.raises(pipe.PipeError, match="does not hear"):
        await pipe.open_link(FakeRadio(FakeClient(), appears_after=10**9), "AA", "n", "w", 0.05, lambda e: None)


async def test_pipe_refreshes_the_gatt_cache_once_when_the_characteristic_is_missing(monkeypatch):
    pipe = _pipe()
    monkeypatch.setattr(pipe, "NOTIFY_SETTLE_SECONDS", 0)
    client = FakeClient(fail_first_notify=True)
    await pipe.open_link(FakeRadio(client), "AA", "n", "w", 5, lambda e: None)
    assert client.cleared == 1


async def test_pipe_hangs_up_when_it_cannot_listen(monkeypatch):
    pipe = _pipe()
    client = FakeClient(fail_first_notify=True)
    client.clear_cache = None  # an old client with no way to refresh: the failure surfaces, the link is released
    with pytest.raises(pipe.PipeError, match="could not listen"):
        await pipe.open_link(FakeRadio(client), "AA", "n", "w", 5, lambda e: None)
    assert client.disconnected


async def test_a_502_from_the_supervisor_says_home_assistant_is_not_ready():
    async def not_ready(request):
        return web.Response(status=502)

    app = web.Application()
    app.router.add_get("/api/websocket", not_ready)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    try:
        backend = HomeAssistantBackend(f"http://127.0.0.1:{runner.addresses[0][1]}", "tok")
        status = await backend.status()
        assert not status["connected"]
        assert "not ready" in status["error"] and "502" in status["error"] and "Invalid response" not in status["error"]
        await backend.close()
    finally:
        await runner.cleanup()
