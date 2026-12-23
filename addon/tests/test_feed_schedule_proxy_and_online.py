"""LPW-197: three things found on a D4S running in proxy mode.

* the cloud answered `dev_feed_get` with an EMPTY schedule for a device it knows, and that
  answer replaced the one saved here, so no meal ever ran;
* the panel's badge never moved past "Saved, waiting for the device";
* a device whose first contact after a restart was a heartbeat stayed unavailable in HA.
"""
import time

from aiohttp import web

from localpaw.devices.defaults import schedule_targets
from localpaw.http.proxy import close_proxy_session
from tests.test_proxy_middleware import HDR, _cloud, _config, _device_app, _register

EMPTY_CLOUD = {"result": {"schedule": [], "nextTick": 86100, "latest": []}}
MEAL = {"re": "1,2,3,4,5,6,7", "it": [{"id": "n_32400", "t": 32400, "a1": 1, "a2": 1}]}


async def _run(saved, *, then=None):
    hits = []

    async def cloud(request):
        hits.append(request.path)
        return web.json_response(EMPTY_CLOUD)

    up, base = await _cloud(cloud)
    client, registry = await _device_app(_config(proxy_upstream=base))
    try:
        await _register(client)
        client.app["config"]["proxy_mode"] = True
        device = registry.all()[0]
        if saved:
            device.config["feed_schedule"] = {"v": 2, "schedule": [dict(MEAL)]}
        r = await client.post("/6/t5/dev_feed_get", headers=HDR)
        return (await r.json()), hits, device
    finally:
        await close_proxy_session(client.app)
        await client.close()
        await up.close()


async def test_a_schedule_saved_here_wins_over_the_clouds_empty_one():
    body, hits, _ = await _run(saved=True)
    assert [i["t"] for g in body["result"]["schedule"] for i in g["it"]] == [32400]
    assert hits == ["/6/t5/dev_feed_get"], "still observed"


async def test_without_a_saved_schedule_the_cloud_still_answers():
    body, _, _ = await _run(saved=False)
    assert body["result"]["schedule"] == []


async def test_serving_the_schedule_is_remembered_for_the_badge():
    _, _, device = await _run(saved=True)
    assert device.config["feed_served_at"] <= time.time()


def test_the_panel_gets_saved_and_served_times():
    from localpaw.devices.base import Device
    d = Device(device_type="d4s", petkit_id=3)
    d.config.update(feed_saved_at=100.0, feed_served_at=130.0)
    feed = next(t for t in schedule_targets(d) if t["target"] == "feed_schedule")
    assert (feed["saved_at"], feed["served_at"]) == (100.0, 130.0)


async def test_a_heartbeat_that_brings_a_device_back_tells_home_assistant():
    seen = []

    async def seen_cb(device):
        seen.append(device.petkit_id)

    client, registry = await _device_app(_config())
    try:
        await _register(client)
        client.app["on_device_seen"] = seen_cb
        device = registry.all()[0]
        device.online = False
        r = await client.post("/6/poll/t5/heartbeat", headers=HDR, data="")
        assert r.status == 200
        assert seen == [device.petkit_id]
        await client.post("/6/poll/t5/heartbeat", headers=HDR, data="")
        assert seen == [device.petkit_id], "only the edge fires it"
    finally:
        await client.close()
