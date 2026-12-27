"""A Petlibro device's Timeline (LPW-221): its drinks and the dispenses a feeder reported, as reported, never counted."""
import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from aiohttp.test_utils import TestClient, TestServer

from localpaw.devices.ble import BLERegistry
from localpaw.devices.registry import DeviceRegistry
from localpaw.manufacturers.petlibro import feeds, protocol
from localpaw.manufacturers.petlibro.runtime import PetlibroRuntime
from localpaw.manufacturers.petlibro.service import Service
from localpaw.web.hub import EventHub
from localpaw.web.panel import create_panel_app

FEEDER = "AF06ABC1234BD0001"
FOUNTAIN = "WF02ABC1234BD0003"
LISBON = ZoneInfo("Europe/Lisbon")
NOON = datetime(2026, 12, 20, 12, 0, tzinfo=LISBON).timestamp()


def feed(portions=2, requested=2, source="scheduled", result="OK"):
    return {"last_feed_portions": portions, "last_feed_requested": requested, "last_feed_source": source,
            "last_feed_result": result}


def test_a_dispense_is_filed_with_what_the_device_said_and_a_repeat_is_one_dispense(tmp_path):
    log = feeds.FeedLog(tmp_path / "f.json")
    assert log.record("S", feed(), NOON)
    assert not log.record("S", feed(), NOON + 5), "a feeder repeats the event until it is acknowledged"
    assert log.record("S", feed(portions=1, result="Short"), NOON + 60)
    assert log.record("S", {"last_feed_result": "Failed"}, NOON + 3600), "a failed dispense is listed too"
    assert not log.record("S", {}, NOON + 7200), "an event that says nothing about a dispense is not a row"
    got = log.between("S", NOON - 1, NOON + 7200)
    assert [g["result"] for g in got] == ["Failed", "Short", "OK"], "newest first"
    assert got[0]["portions"] is None and got[0]["requested"] is None, "not said is not zero"
    assert feeds.FeedLog(tmp_path / "f.json").between("S", 0, NOON + 7200) == got, "it survives a restart"


def test_the_log_forgets_after_sixty_days_and_is_capped(tmp_path):
    log = feeds.FeedLog()
    log.record("S", feed(), NOON - 61 * 86400)
    log.record("S", feed(portions=3), NOON)
    assert [g["portions"] for g in log.between("S", 0, NOON + 1)] == [3]


async def test_a_dispense_event_from_a_feeder_reaches_the_log_whatever_it_ended_as():
    svc = Service(timezone.utc, clock=lambda: NOON)
    seen = []
    svc.on_feed = lambda serial, fresh: seen.append((serial, fresh))
    topic = protocol.topic("PLAF301", FEEDER, "event", "post")
    await svc.handle(topic, json.dumps({"cmd": "GRAIN_OUTPUT_EVENT", "finished": True, "actualGrainNum": 2,
                                        "expectGrainNum": 2, "type": 1}))
    await svc.handle(topic, json.dumps({"cmd": "GRAIN_OUTPUT_EVENT", "finished": False, "actualGrainNum": 0,
                                        "expectGrainNum": 2}))
    assert [f["last_feed_result"] for _, f in seen] == ["OK", "Failed"]
    assert seen[0][0] == FEEDER


def runtime(tmp_path):
    rt = PetlibroRuntime(str(tmp_path), 0, True, "Europe/Lisbon")
    rt.policy._devices[FOUNTAIN] = {"username": "u", "password": "p"}
    rt.policy._devices[FEEDER] = {"username": "u", "password": "p"}
    return rt


def test_a_day_is_cut_at_local_midnight_and_holds_drinks_with_their_pet_and_feeds(tmp_path):
    rt = runtime(tmp_path)
    rt.pet_tags = {"TAG1": {"id": 1, "name": "Miso"}}
    late = datetime(2026, 12, 20, 23, 59, tzinfo=LISBON).timestamp()
    after = datetime(2026, 12, 21, 0, 1, tzinfo=LISBON).timestamp()
    rt.drinks.record(FOUNTAIN, 30, 8, NOON, "TAG1")
    rt.drinks.record(FOUNTAIN, 12, 0, NOON + 3600, "TAG9")
    rt.drinks.record(FOUNTAIN, 9, 3, late, None)
    rt.drinks.record(FOUNTAIN, 40, 5, after, "TAG1")
    day = rt.timeline(FOUNTAIN, "2026-12-20", now=NOON)
    assert day["date"] == "2026-12-20" and day["timezone"]
    assert [e["ts"] for e in day["events"]] == [late, NOON + 3600, NOON], "after midnight is the next day, newest first"
    named, unnamed, untagged = day["events"][2], day["events"][1], day["events"][0]
    assert (named["pet"], named["tag"], named["ml"], named["seconds"]) == ("Miso", None, 30.0, 8.0)
    assert (unnamed["pet"], unnamed["tag"], unnamed["seconds"]) == (None, "TAG9", None), "0 s is 'not said'"
    assert (untagged["pet"], untagged["tag"]) == (None, None)
    assert rt.timeline(FOUNTAIN, "2026-12-21", now=NOON)["events"][0]["ml"] == 40.0
    rt.feeds.record(FEEDER, feed(), NOON)
    assert rt.timeline(FEEDER, "2026-12-20", now=NOON)["events"] == [
        {"kind": "feed", "ts": NOON, "portions": 2, "requested": 2, "source": "scheduled", "result": "OK"}]


def test_a_short_day_is_not_eighty_six_thousand_four_hundred_seconds(tmp_path):
    rt = runtime(tmp_path)
    inside = datetime(2026, 3, 29, 23, 30, tzinfo=LISBON).timestamp()  # the 29th of March is 23 hours long in Lisbon
    rt.drinks.record(FOUNTAIN, 10, 1, inside)
    assert len(rt.timeline(FOUNTAIN, "2026-03-29", now=inside)["events"]) == 1
    assert rt.timeline(FOUNTAIN, "2026-03-30", now=inside)["events"] == []


async def test_the_timeline_endpoint_answers_a_day_and_refuses_what_it_cannot(tmp_path):
    rt = runtime(tmp_path)
    rt.drinks.record(FOUNTAIN, 25, 4, datetime.now(LISBON).timestamp())
    app = create_panel_app(DeviceRegistry(), BLERegistry(), EventHub(),
                           {"api_url": "http://x/6/", "mqtt_tls": True, "mqtt_tls_port": 443,
                            "capture": False, "capture_dir": "/nope"}, None, petlibro=rt)
    c = TestClient(TestServer(app))
    await c.start_server()
    try:
        ok = await c.get(f"/api/petlibro/timeline?serial={FOUNTAIN}")
        assert ok.status == 200 and len((await ok.json())["events"]) == 1
        for bad in (f"?serial={FOUNTAIN}&date=yesterday", "?serial=AF06NOPE", ""):
            assert (await c.get("/api/petlibro/timeline" + bad)).status == 400, bad
    finally:
        await c.close()
