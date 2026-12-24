"""The feeding-schedule text entity (LPW-192): HA caps a text entity at 255 characters, so it
shows a compact view, and a save from HA must not erase what the view hides."""
import json
import time

import pytest

from localpaw.devices.base import Device, Refused
from localpaw.ha.categories import get_entities_for_device
from localpaw.ha.commands import handle_ha_command
from localpaw.http.handlers.feed import (
    HA_TEXT_LIMIT,
    TOO_LONG_NOTE,
    compact_feed,
    feed_schedule_text,
    parse_compact_feed,
)


DEFERRED = {"id": "d_1", "fire_at": time.time() + 7 * 86400, "a1": 1, "a2": 0}


def _sched(meals, re_="1,2,3,4,5,6,7", **extra):
    items = [{"id": f"n_{t}", "t": t, "a1": a, "a2": 0} for t, a in meals]
    return {"v": 2, "schedule": [{"re": re_, "it": items,
                                  "itemJsonString": json.dumps(items)}], **extra}


def _entity(device):
    return next(e for e in get_entities_for_device(device)
                if e.unique_id_suffix == "feeding_schedule")


def test_round_trip():
    text = compact_feed(_sched([(43200, 2), (18000, 1), (84600, 1)]))
    assert text == "05:00=1, 12:00=2, 23:30=1"
    back = parse_compact_feed(text)
    assert [(i["t"], i["a1"]) for i in back["schedule"][0]["it"]] == [(18000, 1), (43200, 2), (84600, 1)]
    assert back["v"] == 2


def test_empty_and_none():
    assert compact_feed({"schedule": []}) == "none"
    assert parse_compact_feed("none")["schedule"][0]["it"] == []


@pytest.mark.parametrize("bad", ["", "   ", "25:00=1", "07:60=1", "07:00=0", "07:00=999", "lunch", "07:00=x"])
def test_malformed_is_none(bad):
    assert parse_compact_feed(bad) is None


def test_bare_time_is_one_portion():
    assert parse_compact_feed("07:00")["schedule"][0]["it"][0]["a1"] == 1


def test_not_compactable_falls_back():
    weekday = _sched([(3600, 1)], re_="1,3,5")
    assert compact_feed(weekday) is None
    assert compact_feed(_sched([(3600, 1)]) | {"schedule": [{"re": _sched([])["schedule"][0]["re"],
                                                            "it": [{"id": "x", "t": 60, "a": 20}]}]}) is None


def test_text_fits_ha_limit_and_hides_bookkeeping():
    feed = _sched([(h * 3600, 1) for h in range(6, 22)], deferred=[{"x": 1}])
    for device_type in ("d4", "d4sh", "d4h"):
        text = feed_schedule_text(feed, device_type)
        assert len(text) <= HA_TEXT_LIMIT, device_type
        assert "deferred" not in text and "itemJsonString" not in text


def test_dual_hopper_gets_a_line_with_both_hoppers():
    feed = _sched([(25200, 1), (64800, 2)])
    feed["schedule"][0]["it"][1]["a1"], feed["schedule"][0]["it"][1]["a2"] = 0, 2
    assert feed_schedule_text(feed, "d4sh") == "07:00=1/0, 18:00=0/2"
    assert feed_schedule_text(feed, "d4s") == "07:00=1/0, 18:00=0/2"


def test_the_owners_six_meal_d4s_schedule_is_not_shown_as_empty():
    """LPW-202: six meals as JSON passed 255 characters and the fallback showed {"schedule":[]}."""
    items = [(0, 0, 1), (32400, 1, 1), (45000, 0, 1), (64800, 1, 1), (69600, 0, 1), (75600, 0, 1)]
    feed = {"v": 2, "schedule": [{"re": "1,2,3,4,5,6,7", "it": [
        {"id": f"n_{t}", "t": t, "a1": a, "a2": b} for t, a, b in items]}]}
    text = feed_schedule_text(feed, "d4s")
    assert text == "00:00=0/1, 09:00=1/1, 12:30=0/1, 18:00=1/1, 19:20=0/1, 21:00=0/1"
    assert len(json.dumps(feed["schedule"][0]["it"], separators=(",", ":"))) > HA_TEXT_LIMIT - 40


def test_dual_round_trip_and_it_needs_both_hoppers():
    back = parse_compact_feed("07:00=1/0, 18:30=0/2", dual=True)
    assert [(i["t"], i["a1"], i["a2"]) for i in back["schedule"][0]["it"]] == [(25200, 1, 0), (66600, 0, 2)]
    for bad in ("07:00", "07:00=1", "07:00=0/0", "07:00=1/999", "25:00=1/1"):
        assert parse_compact_feed(bad, dual=True) is None, bad
    assert parse_compact_feed("07:00=1/0") is None, "a single hopper has no second amount"


def test_too_long_is_a_note_never_a_cut_or_empty_schedule():
    groups = [{"re": str(d), "it": [{"id": f"n_{t}", "t": t, "a1": 1, "a2": 0}
                                    for t in range(3600, 3600 * 12, 3600)]} for d in range(1, 8)]
    text = feed_schedule_text({"schedule": groups}, "d4sh")
    assert text == TOO_LONG_NOTE and len(text) <= HA_TEXT_LIMIT


def test_save_from_ha_keeps_deferred_and_v():
    d = Device(device_type="d4", petkit_id=7)
    d.config["feed_schedule"] = _sched([(25200, 1)], deferred=[DEFERRED])
    res = handle_ha_command(d, _entity(d), "08:00=2, 18:00=1")
    assert d.config["feed_schedule"]["deferred"] == [DEFERRED]
    assert [i["t"] for i in d.config["feed_schedule"]["schedule"][0]["it"]] == [28800, 64800]
    assert res is not None


def test_a_dual_hopper_saves_from_its_line():
    d = Device(device_type="d4s", petkit_id=11)
    d.config["feed_schedule"] = _sched([(25200, 1)], deferred=[DEFERRED])
    handle_ha_command(d, _entity(d), "08:00=0/1, 20:00=1/1")
    sched = d.config["feed_schedule"]
    assert [(i["t"], i["a1"], i["a2"]) for i in sched["schedule"][0]["it"]] == [(28800, 0, 1), (72000, 1, 1)]
    assert sched["deferred"] == [DEFERRED]
    with pytest.raises(Refused):
        handle_ha_command(d, _entity(d), "08:00=1")


def test_json_save_also_merges():
    d = Device(device_type="d4sh", petkit_id=8)
    d.config["feed_schedule"] = _sched([(25200, 1)], deferred=[DEFERRED])
    handle_ha_command(d, _entity(d), json.dumps({"schedule": [{"re": "1,2,3,4,5,6,7", "it": []}]}))
    assert d.config["feed_schedule"]["deferred"] == [DEFERRED]
    assert d.config["feed_schedule"]["schedule"][0]["it"] == []


@pytest.mark.parametrize("payload", ["", "garbage", "07:00=0"])
def test_blank_or_malformed_compact_save_is_refused_and_keeps_schedule(payload):
    d = Device(device_type="d4", petkit_id=9)
    before = _sched([(25200, 1)])
    d.config["feed_schedule"] = before
    with pytest.raises(Refused):
        handle_ha_command(d, _entity(d), payload)
    assert d.config["feed_schedule"] is before


def test_d4h_is_not_a_portion_feeder_and_keeps_raw_a():
    d = Device(device_type="d4h", petkit_id=10)
    feed = {"v": 2, "schedule": [{"re": "1,2,3,4,5,6,7", "it": [{"id": "n_1", "t": 60, "a": 20}]}]}
    d.config["feed_schedule"] = feed
    assert compact_feed(feed) is None
    assert json.loads(feed_schedule_text(feed, "d4h"))["schedule"][0]["it"][0]["a"] == 20
    # a compact line means nothing to it (no portions to invent): refused, schedule untouched
    with pytest.raises(Refused):
        handle_ha_command(d, _entity(d), "07:00=1")
    assert d.config["feed_schedule"] is feed
