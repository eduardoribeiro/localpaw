"""LPW-235: ntfy and Home Assistant channels, the settings API and Send test (ADR-0019 slice 2)."""
from __future__ import annotations

import json

import pytest
import pytest_asyncio
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from localpaw.notifications import channels
from localpaw.notifications.engine import Notifier
from localpaw.web.api.notifications import api_notifications, api_notifications_test

MESSAGE = {"title": "Pond: Low water", "message": "Pond needs water.", "severity": "warning", "kind": "low_water",
           "active": True, "device": {"manufacturer": "petlibro", "id": "S1", "name": "Pond"}, "time": "t"}


@pytest_asyncio.fixture
async def sink():
    """A server that records every request, standing in for ntfy and for the Supervisor's Home Assistant proxy."""
    seen: list[dict] = []

    async def take(request: web.Request) -> web.Response:
        seen.append({"path": request.path, "auth": request.headers.get("Authorization", ""),
                     "body": await request.json()})
        return web.json_response({})

    app = web.Application()
    app.router.add_post("/{tail:.*}", take)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    base = f"http://127.0.0.1:{runner.addresses[0][1]}"
    yield base, seen
    await runner.cleanup()


@pytest.mark.asyncio
async def test_ntfy_publishes_json_to_the_server_root_with_priority_and_token(sink):
    base, seen = sink
    channel = channels.build({"type": "ntfy", "name": "n", "url": f"{base}/my-topic", "token": "tk_secret"})
    assert await channel.send(MESSAGE) is True
    [got] = seen
    assert got["path"] == "/" and got["auth"] == "Bearer tk_secret"
    assert got["body"]["topic"] == "my-topic" and got["body"]["priority"] == 4
    assert got["body"]["title"] == "Pond: Low water" and got["body"]["message"] == "Pond needs water."


@pytest.mark.asyncio
async def test_ntfy_without_a_token_sends_no_authorization_and_cleared_gets_a_check_tag(sink):
    base, seen = sink
    await channels.build({"type": "ntfy", "url": f"{base}/t"}).send({**MESSAGE, "active": False, "severity": "info"})
    assert seen[0]["auth"] == "" and seen[0]["body"]["tags"] == ["white_check_mark"] and seen[0]["body"]["priority"] == 3


@pytest.mark.asyncio
async def test_home_assistant_persistent_notification_is_keyed_so_it_updates_not_stacks(sink, monkeypatch):
    base, seen = sink
    monkeypatch.setattr(channels, "SUPERVISOR_API", base)
    monkeypatch.setenv("SUPERVISOR_TOKEN", "sup")
    channel = channels.build({"type": "homeassistant", "name": "ha"})
    assert await channel.send(MESSAGE) is True and await channel.send(MESSAGE) is True
    assert seen[0]["path"] == "/services/persistent_notification/create" and seen[0]["auth"] == "Bearer sup"
    assert seen[0]["body"]["notification_id"] == "localpaw_petlibro_s1_low_water" == seen[1]["body"]["notification_id"]


@pytest.mark.asyncio
async def test_home_assistant_notify_service_and_no_token_outside_the_add_on(sink, monkeypatch):
    base, seen = sink
    monkeypatch.setattr(channels, "SUPERVISOR_API", base)
    monkeypatch.setenv("SUPERVISOR_TOKEN", "sup")
    assert await channels.build({"type": "homeassistant", "service": "notify.mobile_app_phone"}).send(MESSAGE)
    assert seen[0]["path"] == "/services/notify/mobile_app_phone" and "notification_id" not in seen[0]["body"]
    monkeypatch.delenv("SUPERVISOR_TOKEN")
    assert await channels.build({"type": "homeassistant"}).send(MESSAGE) is False
    assert not channels.home_assistant_available() and len(seen) == 1


def test_a_service_name_is_validated_and_a_bad_channel_builds_nothing():
    assert channels.service_name("notify.mobile_app_phone") == "mobile_app_phone"
    assert channels.service_name("") == "" and channels.service_name("../x") is None
    assert channels.build({"type": "homeassistant", "service": "a b"}) is None
    assert channels.build({"type": "ntfy", "url": "ftp://x"}) is None and channels.build({"type": "sms"}) is None


def test_a_masked_address_hides_the_topic_and_the_path():
    assert channels.mask_url("https://ntfy.sh/secret-topic?auth=zzz") == "https://ntfy.sh/…"
    assert channels.mask_url("http://10.0.0.5:8080/hook/abc") == "http://10.0.0.5:8080/…"
    assert channels.mask_url("nope") == ""


def _notifier(tmp_path, monkeypatch, ha=True):
    if ha:
        monkeypatch.setenv("SUPERVISOR_TOKEN", "sup")
    else:
        monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    return Notifier(str(tmp_path / "notifications.json"))


def test_the_view_never_returns_an_address_or_a_token(tmp_path, monkeypatch):
    n = _notifier(tmp_path, monkeypatch)
    n.update({"channels": [{"type": "ntfy", "name": "phone", "url": "https://ntfy.sh/private-topic", "token": "tk_x"},
                           {"type": "webhook", "url": "https://hooks.example/abc/def"}]})
    text = json.dumps(n.view())
    assert "private-topic" not in text and "tk_x" not in text and "abc/def" not in text
    ntfy = n.view()["channels"][0]
    assert ntfy["url"] == "https://ntfy.sh/…" and ntfy["token_set"] is True and ntfy["id"]


def test_an_edit_without_the_address_or_token_keeps_the_stored_ones(tmp_path, monkeypatch):
    n = _notifier(tmp_path, monkeypatch)
    n.update({"channels": [{"type": "ntfy", "name": "a", "url": "https://ntfy.sh/t", "token": "tk"}]})
    cid = n.view()["channels"][0]["id"]
    n.update({"channels": [{"id": cid, "type": "ntfy", "name": "renamed"}]})
    entry = n.config["channels"][0]
    assert entry["name"] == "renamed" and entry["url"] == "https://ntfy.sh/t" and entry["token"] == "tk"
    n.update({"channels": [{"id": cid, "type": "ntfy", "clear_token": True}]})
    assert n.config["channels"][0]["token"] == ""


@pytest.mark.parametrize("body, text", [
    ({"channels": [{"type": "ntfy", "url": "ftp://x/t"}]}, "http"),
    ({"channels": [{"type": "sms"}]}, "type"),
    ({"channels": [{"type": "webhook"}]}, "http"),
    ({"channels": [{"type": "homeassistant", "service": "a b"}]}, "service"),
    ({"channels": "x"}, "list"),
    ({"enabled_kinds": "low_food"}, "list"),
    ({"notify_cleared": "yes"}, "true or false"),
])
def test_bad_settings_are_refused_not_coerced_and_nothing_is_saved(tmp_path, monkeypatch, body, text):
    n = _notifier(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match=text):
        n.update(body)
    assert not (tmp_path / "notifications.json").exists()


def test_the_home_assistant_channel_is_refused_outside_the_add_on(tmp_path, monkeypatch):
    n = _notifier(tmp_path, monkeypatch, ha=False)
    with pytest.raises(ValueError, match="add-on"):
        n.update({"channels": [{"type": "homeassistant"}]})
    assert n.view()["homeassistant_available"] is False


def test_rules_are_saved_and_the_active_set_survives_a_settings_write(tmp_path, monkeypatch):
    n = _notifier(tmp_path, monkeypatch)
    n._active["petlibro:S1:low_water"] = {"since": 1, "sent": 1, "seen": 1}
    n.update({"enabled_kinds": ["door_open"], "disabled_kinds": ["low_food"], "disabled_devices": ["petlibro:S9"],
              "notify_cleared": True})
    again = Notifier(str(tmp_path / "notifications.json"))
    assert again.config["enabled_kinds"] == ["door_open"] and again.config["notify_cleared"] is True
    assert "petlibro:S1:low_water" in again._active
    assert {"kind": "low_food", "default": True} in again.view()["kinds"]


@pytest.mark.asyncio
async def test_the_api_saves_tests_and_answers_a_bad_value_with_a_sentence(tmp_path, monkeypatch, sink):
    base, seen = sink
    n = _notifier(tmp_path, monkeypatch)
    app = web.Application()
    app["notifier"] = n
    app.router.add_get("/api/notifications", api_notifications)
    app.router.add_put("/api/notifications", api_notifications)
    app.router.add_post("/api/notifications/test", api_notifications_test)
    async with TestClient(TestServer(app)) as client:
        r = await client.put("/api/notifications", json={"channels": [{"type": "ntfy", "name": "p",
                                                                        "url": f"{base}/topic", "token": "tk"}]})
        data = await r.json()
        assert r.status == 200 and "tk" not in json.dumps(data)
        cid = data["channels"][0]["id"]
        t = await (await client.post("/api/notifications/test", json={"id": cid})).json()
        assert t == {"ok": True} and seen[0]["body"]["title"] == "LocalPaw test"
        assert (await client.post("/api/notifications/test", json={"id": "nope"})).status == 404
        bad = await client.put("/api/notifications", json={"channels": [{"type": "webhook", "url": "x"}]})
        assert bad.status == 400 and "http" in (await bad.json())["error"]


# --- the notify service picker (LPW-245) ---

HA_SERVICES = [
    {"domain": "light", "services": {"turn_on": {}}},
    {"domain": "notify", "services": {"mobile_app_phone": {}, "persistent_notification": {}, "send_message": {},
                                       "notify": {}, "Bad Name": {}, "alexa_media_kitchen": {}}},
]


def test_the_notify_targets_are_the_names_a_message_can_go_to():
    assert channels.notify_targets(HA_SERVICES) == ["alexa_media_kitchen", "mobile_app_phone", "notify"]


@pytest.mark.parametrize("junk", [None, {}, "x", [1, "a"], [{"domain": "notify"}], [{"domain": "notify", "services": []}]])
def test_a_reply_that_is_not_the_service_list_gives_nothing(junk):
    assert channels.notify_targets(junk) == []


@pytest.mark.asyncio
async def test_the_service_list_is_read_from_home_assistant_with_the_add_on_token(monkeypatch):
    seen = []

    async def answer(request: web.Request) -> web.Response:
        seen.append((request.path, request.headers.get("Authorization")))
        return web.json_response(HA_SERVICES)

    app = web.Application()
    app.router.add_get("/services", answer)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    try:
        monkeypatch.setattr(channels, "SUPERVISOR_API", f"http://127.0.0.1:{runner.addresses[0][1]}")
        monkeypatch.setenv("SUPERVISOR_TOKEN", "sup")
        assert await channels.list_notify_services() == ["alexa_media_kitchen", "mobile_app_phone", "notify"]
        assert seen == [("/services", "Bearer sup")]
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_outside_the_add_on_or_when_home_assistant_does_not_answer_there_is_no_list(monkeypatch):
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    assert await channels.list_notify_services() is None
    monkeypatch.setenv("SUPERVISOR_TOKEN", "sup")
    monkeypatch.setattr(channels, "SUPERVISOR_API", "http://127.0.0.1:9")      # nothing listens there
    assert await channels.list_notify_services() is None


@pytest.mark.asyncio
async def test_the_panel_route_answers_with_the_list_or_null(monkeypatch):
    from localpaw.web.api.notifications import api_notifications_services

    app = web.Application()
    app.router.add_get("/api/notifications/services", api_notifications_services)
    async with TestClient(TestServer(app)) as client:
        async def fake():
            return ["mobile_app_phone"]
        monkeypatch.setattr(channels, "list_notify_services", fake)
        assert await (await client.get("/api/notifications/services")).json() == {"services": ["mobile_app_phone"]}

        async def none():
            return None
        monkeypatch.setattr(channels, "list_notify_services", none)
        assert await (await client.get("/api/notifications/services")).json() == {"services": None}
