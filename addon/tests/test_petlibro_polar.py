"""The Polar wet-food feeder (PLAF109) is only watched: what it reports is read, and nothing is sent to it (LPW-208)."""
import json
from datetime import timezone

from localpaw.manufacturers.petlibro import families, feeder, protocol
from localpaw.manufacturers.petlibro import ha as plha
from localpaw.manufacturers.petlibro.service import Service

POLAR = "AF05ABC1234BD0001"
NOW = 1_800_000_000.0


def t(channel, direction="post"):
    return protocol.topic("PLAF109", POLAR, channel, direction)


def body(**kw):
    return json.dumps(kw).encode()


def wet(**kw):
    return t("event"), body(cmd="WET_GRAIN_OUTPUT_EVENT", msgId="w1", execStep="OPEN_DOOR", **kw)


def _read(event):
    """What a feed report says, without the guard `polar_busy_until` it also sets (a clock time: see test_petlibro_polar_controls)."""
    got = feeder.decode_wet_grain_output(event)
    got.pop("polar_busy_until", None)
    return got


def test_a_polar_feed_report_gives_the_step_the_plate_and_the_outcome():
    assert _read({"execStep": "GRAIN_THAW"}) == {"feed_step": "GRAIN_THAW"}
    assert _read({"execStep": "OPEN_DOOR", "plate": 2}) == {"feed_step": "OPEN_DOOR", "last_feed_plate": 2}
    done = _read({"execStep": "OPEN_DOOR", "finished": True, "plate": 3})
    assert done == {"feed_step": "finished", "last_feed_plate": 3, "feed_completed": True, "last_feed_result": "OK"}
    assert _read({"execStep": "GRAIN_END"})["feed_completed"] is True
    failed = feeder.decode_wet_grain_output({"finished": True, "errorCode": 7})
    assert failed["last_feed_result"] == "Failed" and failed["feed_completed"] is False and failed["last_feed_error"] == 7


def test_a_plate_outside_one_to_three_and_a_step_nobody_saw_are_left_out():
    for plate in (0, 4, -1, True, "2", 2.0):
        assert "last_feed_plate" not in feeder.decode_wet_grain_output({"plate": plate})
    assert _read({"execStep": "SELF_DESTRUCT"}) == {"feed_step": "running"}


async def test_a_finished_feed_is_acknowledged_once_and_recorded_with_our_own_clock():
    svc = Service(timezone.utc, clock=lambda: NOW)
    out = await svc.handle(*wet(finished=True, plate=1))
    assert [topic for topic, _ in out] == [t("event", "sub")]
    ack = json.loads(out[0][1])
    assert ack["cmd"] == "WET_GRAIN_OUTPUT_EVENT" and ack["msgId"] == "w1" and ack["code"] == 0
    assert ack["execStep"] == "OPEN_DOOR"
    r = svc.devices[POLAR].readings
    assert r["last_fed_at"] == NOW and r["last_feed_result"] == "OK" and r["last_feed_plate"] == 1


async def test_a_message_carrying_a_link_id_is_never_answered():
    svc = Service(timezone.utc, clock=lambda: NOW)
    assert await svc.handle(*wet(linkId="abc", finished=True)) == [], "echoing one made a Polar repeat for ever"


async def test_a_polar_battery_and_power_type_are_not_shown():
    svc = Service(timezone.utc, clock=lambda: NOW)
    await svc.handle(t("event"), body(cmd="ATTR_PUSH_EVENT", msgId="a", electricQuantity=0, powerType=1,
                                      surplusGrain=True, volume=40))
    r = svc.devices[POLAR].readings
    assert "battery_percent" not in r and "power_type" not in r and "on_battery" not in r
    assert r["food_present"] is True and r["volume"] == 40, "what it did report is kept"


async def test_a_polar_is_never_given_a_corrected_clock_even_when_a_plan_is_stored():
    svc = Service(timezone.utc, clock=lambda: NOW)
    svc.planned_feeds = lambda serial, a, b: []        # even a plan known to be empty must not let the clock be set
    out = await svc.handle(t("heart"), body(cmd="HEARTBEAT", rssi=-50, ts=int((NOW - 900) * 1000)))
    assert out == [] and svc.devices[POLAR].readings["clock_offset_s"] == -900
    assert "only observed" in svc.devices[POLAR].clock_note


async def test_a_polar_is_sent_no_plan_and_no_command():
    svc = Service(timezone.utc, clock=lambda: NOW)
    sent = []

    async def publish(topic, payload):
        sent.append(payload)
    svc.attach_publisher(publish)
    await svc.handle(t("heart"), body(cmd="HEARTBEAT", rssi=-50, ts=int(NOW * 1000)))
    plan = await svc.send_plan(POLAR, [{"planId": 1, "executionTime": "08:00", "repeatDay": [1], "grainNum": 1}])
    assert plan.state.value == "rejected"
    for control, value in (("feed_now", 1), ("volume", 20), ("indicator_light", True), ("buttons_lock", True)):
        assert (await svc.command(POLAR, control, value)).state.value == "rejected", control
    assert sent == []


def test_a_polar_shows_its_feed_in_home_assistant_with_no_battery_or_upkeep():
    dev = {"serial": POLAR, "model": "PLAF109", "online": True, "rssi": None, "software": "", "hardware": "",
           "readings": {"feed_step": "OPEN_DOOR", "last_feed_plate": 2, "last_feed_result": "OK",
                        "last_fed_at": NOW}}
    doc = plha.state_document(dev)
    assert doc["feed_step"] == "OPEN_DOOR" and doc["last_feed_plate"] == 2 and "last_fed" in doc
    assert not {"battery_percent", "desiccant_days", "volume"} & set(doc)
    assert families.family_of("PLAF109").corrects_clock("PLAF109") is False
    assert families.family_of("PLAF301").corrects_clock("PLAF301") is True
