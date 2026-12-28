"""Petlibro dispenses and drinks in the shared history (LPW-159): as the device said, never as a count."""
import json

from sqlalchemy import select

from localpaw.events.episodes import episode_from_report
from localpaw.events.models import HistoryEpisode, HistoryEvent
from localpaw.events.store import EventStore
from localpaw.manufacturers.petlibro import history, protocol
from localpaw.manufacturers.petlibro.runtime import PetlibroRuntime

RFID = "AF06ABC1234BD0001"
POLAR = "AF05ABC1234BD0001"
FOUNTAIN = "WF02ABC1234BD0003"


def body(**kw):
    return json.dumps(kw).encode()


async def rows(store):
    async with store._read() as session:
        return list(await session.scalars(select(HistoryEvent).order_by(HistoryEvent.received_at)))


async def drain(rt):
    import asyncio
    await asyncio.gather(*list(rt._history_tasks))


def test_a_dispense_row_keeps_the_devices_own_words_and_says_it_is_reported():
    row = history.feed_event("PLAF301", {"last_feed_result": "OK", "last_feed_portions": 2, "last_feed_requested": 2,
                                         "last_feed_source": "scheduled"}, 1_800_000_000.5)
    assert row["event_type"] == "feed_dispensed" and row["event_kind"] == "feeding"
    assert row["content"] == {"portions": 2, "requested": 2, "source": "scheduled", "result": "OK", "grade": "reported"}
    short = history.feed_event("PLAF103", {"last_feed_result": "Short", "last_feed_portions": 1,
                                           "last_feed_requested": 3}, 5.0)
    assert short["event_type"] == "feed_short" and short["content"]["requested"] == 3


def test_only_feeders_that_have_run_on_real_hardware_are_filed():
    fresh = {"last_feed_result": "OK", "last_feed_portions": 1}
    for model in ("PLAF109", "PLAF108", "PLAF203", "PLWF106", ""):
        assert history.feed_event(model, fresh, 1.0) is None, model
    assert history.feed_event("PLAF301", {}, 1.0) is None
    assert history.feed_event("PLAF301", {"last_feed_result": 5}, 1.0) is None


def test_a_drink_row_has_the_measured_amount_the_time_and_the_tag():
    row = history.drink_event({"fluctuatingWeight": 31.04, "fluctuatingSeconds": 9.5}, "TAG1", 7.0)
    assert row["event_type"] == "drink" and row["event_kind"] == "drinking"
    assert row["content"] == {"grade": "reported", "ml": 31.0, "seconds": 9.5, "tag": "TAG1"}
    bare = history.drink_event({"fluctuatingWeight": True, "fluctuatingSeconds": 0}, None, 7.0)
    assert bare["content"] == {"grade": "reported"}, "no number is invented"


async def test_a_dispense_and_a_drink_reach_the_shared_history_once(tmp_path):
    store = EventStore(tmp_path / "h.db")
    rt = PetlibroRuntime(str(tmp_path), 0, True, "UTC", store=store)
    rt.policy._devices[RFID] = {"username": "u", "password": "p"}
    try:
        feed = {"last_feed_result": "OK", "last_feed_portions": 2, "last_feed_requested": 2, "last_feed_source": "manual"}
        rt._feed(RFID, feed)
        rt._feed(RFID, feed)  # the feeder repeats a report until it is acknowledged: one dispense
        await drain(rt)
        got = await rows(store)
        assert [(r.manufacturer, r.native_id, r.event_type, r.event_kind, r.time_source) for r in got] == [
            ("petlibro", RFID, "feed_dispensed", "feeding", "receipt")]
        assert got[0].occurred_at is None, "receipt time is never presented as when it happened"
        assert json.loads(got[0].content_json)["grade"] == "reported"
        # nothing here becomes a visit or a cleaning
        assert episode_from_report(got[0].as_dict()) is None
        async with store._read() as session:
            assert list(await session.scalars(select(HistoryEpisode))) == []
    finally:
        await store.close()


async def test_a_drink_is_filed_with_the_pet_its_tag_belongs_to(tmp_path):
    store = EventStore(tmp_path / "h.db")
    rt = PetlibroRuntime(str(tmp_path), 0, True, "UTC", store=store)
    rt.policy._devices[FOUNTAIN] = {"username": "u", "password": "p"}
    rt.pet_tags = {"TAG1": {"id": 7, "name": "Miso"}}
    try:
        await rt.service.handle(protocol.topic("PLWF305", FOUNTAIN, "event", "post"), body(cmd="ATTR_PUSH_EVENT", currentWeight=2000))
        rt._drink(FOUNTAIN, {"fluctuatingWeight": 30, "fluctuatingSeconds": 8, "rfids": [{"rfid": "TAG1", "count": 4}]})
        rt._drink(FOUNTAIN, {"fluctuatingWeight": 0.1, "fluctuatingSeconds": 1})  # noise: not a drink, not filed
        await drain(rt)
        (got,) = await rows(store)
        assert (got.event_type, got.event_kind, got.pet_id, got.device_type) == ("drink", "drinking", 7, "PLWF305")
        assert json.loads(got.content_json) == {"grade": "reported", "ml": 30.0, "seconds": 8.0, "tag": "TAG1"}
    finally:
        await store.close()


async def test_a_store_that_fails_never_reaches_the_device(tmp_path):
    class Broken:
        async def record_history_event(self, *a, **k):
            raise RuntimeError("disk")

        async def record_readings(self, *a, **k):
            return None

    rt = PetlibroRuntime(str(tmp_path), 0, True, "UTC", store=Broken())
    rt.policy._devices[RFID] = {"username": "u", "password": "p"}
    rt._feed(RFID, {"last_feed_result": "OK", "last_feed_portions": 1})
    await drain(rt)  # raises nothing
