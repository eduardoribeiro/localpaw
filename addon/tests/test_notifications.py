"""ADR-0019 slice 1: edge detection, throttling, rules, persistence and the webhook."""
from __future__ import annotations

import json

from aiohttp import web

from localpaw.manufacturers.petlibro import conditions as petlibro_conditions
from localpaw.notifications import Condition, Notifier, Severity
from localpaw.notifications.channels import Webhook, build, valid_url


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def cond(kind="low_food", active=True, device="SN1", **kw):
    return Condition("petlibro", device, "Feeder", kind, active, Severity.WARNING, f"Feeder: {kind}", "text")


def make(tmp_path, clock=None, **cfg):
    path = tmp_path / "notifications.json"
    if cfg:
        path.write_text(json.dumps(cfg))
    clock = clock or Clock()
    return Notifier(str(path), clock=clock, grace=0), clock, path


def test_says_it_once_on_the_edge(tmp_path):
    n, clock, _ = make(tmp_path)
    assert len(n.observe([cond()])) == 1
    clock.t += 60
    assert n.observe([cond()]) == []


def test_due_kinds_repeat_at_most_daily(tmp_path):
    n, clock, _ = make(tmp_path)
    assert len(n.observe([cond("filter_due")])) == 1
    clock.t += 23 * 3600
    assert n.observe([cond("filter_due")]) == []
    clock.t += 2 * 3600
    assert len(n.observe([cond("filter_due")])) == 1


def test_clear_is_silent_unless_asked_and_rearms(tmp_path):
    n, clock, _ = make(tmp_path)
    n.observe([cond()])
    assert n.observe([cond(active=False)]) == []
    assert len(n.observe([cond()])) == 1  # came back: said again


def test_clear_message_when_enabled(tmp_path):
    n, clock, _ = make(tmp_path, notify_cleared=True)
    n.observe([cond()])
    out = n.observe([cond(active=False)])
    assert len(out) == 1 and out[0]["active"] is False


def test_off_by_default_kinds_and_per_device_switches(tmp_path):
    n, _, _ = make(tmp_path)
    assert n.observe([cond("door_open")]) == []
    n, _, _ = make(tmp_path, enabled_kinds=["door_open"])
    assert len(n.observe([cond("door_open")])) == 1
    n, _, _ = make(tmp_path, disabled_kinds=["low_food"])
    assert n.observe([cond()]) == []
    n, _, _ = make(tmp_path, disabled_devices=["petlibro:SN1"])
    assert n.observe([cond()]) == []


def test_active_set_survives_a_restart(tmp_path):
    n, clock, path = make(tmp_path)
    n.observe([cond()])
    again = Notifier(str(path), clock=clock, grace=0)
    assert again.observe([cond()]) == []


def test_grace_ignores_offline_and_clears(tmp_path):
    path = tmp_path / "n.json"
    clock = Clock()
    n = Notifier(str(path), clock=clock, grace=120)
    assert n.observe([cond("offline")]) == []
    n.observe([cond()])
    n.observe([cond(active=False)])  # inside grace: not judged cleared
    assert n.observe([cond()]) == []
    clock.t += 200
    assert len(n.observe([cond("offline")])) == 1


def test_message_carries_no_secret_fields(tmp_path):
    n, _, _ = make(tmp_path)
    (msg,) = n.observe([cond()])
    assert set(msg) == {"title", "message", "severity", "kind", "active", "device", "time"}
    assert set(msg["device"]) == {"manufacturer", "id", "name"}


def test_corrupt_state_file_starts_empty(tmp_path):
    (tmp_path / "notifications.json").write_text("{not json")
    n = Notifier(str(tmp_path / "notifications.json"), grace=0)
    assert len(n.observe([cond()])) == 1


def test_valid_url_and_build():
    assert valid_url("https://example.org/hook")
    assert not valid_url("ftp://x/y") and not valid_url("javascript:1") and not valid_url(5)
    assert build({"type": "webhook", "url": "https://example.org/h"}) is not None
    assert build({"type": "webhook", "url": "nope"}) is None
    assert build({"type": "webhook", "url": "https://e.org", "enabled": False}) is None
    assert build("garbage") is None


async def _server(handler):
    app = web.Application()
    app.router.add_post("/hook", handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    return runner, f"http://127.0.0.1:{port}/hook"


async def test_webhook_posts_json_and_notifier_delivers(tmp_path):
    got = []

    async def handler(request):
        got.append(await request.json())
        return web.Response(text="ok")

    runner, url = await _server(handler)
    try:
        n, _, _ = make(tmp_path, channels=[{"type": "webhook", "name": "t", "url": url}])
        n.observe([cond()])
        await n.drain()
    finally:
        await runner.cleanup()
    assert len(got) == 1 and got[0]["kind"] == "low_food"


async def test_webhook_retries_then_gives_up():
    calls = []

    async def handler(request):
        calls.append(1)
        return web.Response(status=500)

    runner, url = await _server(handler)
    try:
        assert await Webhook("t", url, retry_delay=0).send({"x": 1}) is False
    finally:
        await runner.cleanup()
    assert len(calls) == 3


def test_petlibro_conditions():
    dev = {"serial": "PLAF301ABCD", "model": "PLAF301", "enrolled": True, "online": False, "last_seen": 5.0,
           "readings": {"low_food": True, "door_open": False, "bowl_due": False, "battery_percent": 80}}
    got = {c.kind: c for c in petlibro_conditions.conditions(dev)}
    assert got["low_food"].active and not got["door_open"].active and not got["bowl_due"].active
    assert got["offline"].active
    assert "battery_percent" not in got and "low_water" not in got  # absent or non-boolean: nothing said
    never = dict(dev, last_seen=None)
    assert "offline" not in {c.kind for c in petlibro_conditions.conditions(never)}
    assert petlibro_conditions.conditions(dict(dev, enrolled=False)) == []
