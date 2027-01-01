"""dev_feed_get must match the real cloud's responses — 21 of them were
captured through proxy mode from a D4SH on 2026-08-12, and the replay test
below reproduces one to the second."""
import json
import os
import time

import pytest
from aiohttp.test_utils import TestClient, TestServer

from localpaw.devices.registry import DeviceRegistry
from localpaw.http.handlers.feed import (
    _amount_fields,
    _build_latest,
    _compute_next_tick,
    migrate_minute_schedule,
)
from localpaw.http.server import create_app


@pytest.fixture
def warsaw_tz():
    """The capture came from a device in Europe/Warsaw; countdown values
    depend on where local midnight is."""
    old = os.environ.get("TZ")
    os.environ["TZ"] = "Europe/Warsaw"
    time.tzset()
    yield
    if old is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = old
    time.tzset()


def _app(device_type="d4sh"):
    reg = DeviceRegistry()
    reg.get_or_create(petkit_id=1, device_type=device_type, serial_number="SN1")
    config = {"api_url": "http://localhost:8080", "bucket_endpoint": "https://localhost:9000"}
    app = create_app(reg, config)
    return app, reg


async def _get_feed(client):
    r = await client.get("/6/d4sh/dev_feed_get",
                         headers={"X-Device": "id=1&nonce=x&timestamp=1&type=d4sh&sign=x"})
    return (await r.json())["result"]


# --- replay of a real cloud response ----------------------------------------
# proxy_http.jsonl, the longest dev_feed_get line: Wed 2026-08-12 18:01:38
# local. Four groups — Thursday's n_46560, Sunday's n_50100/n_71700,
# Wednesday's n_60540 (16:49, already past at capture time) — plus a deferred
# feed for Thursday 17:05. The cloud answered with exactly two latest entries:
# only tomorrow's feeds, Sunday's and next Wednesday's excluded.
CAPTURE_TS = 1786550498.7870133
CAPTURE_SCHEDULE = [
    {"re": "2,3,6,7", "it": []},
    {"re": "5", "it": [{"id": "n_46560", "t": 46560, "a1": 1, "a2": 0}]},
    {"re": "1", "it": [{"id": "n_50100", "t": 50100, "a1": 1, "a2": 0},
                       {"id": "n_71700", "t": 71700, "a1": 1, "a2": 6}]},
    {"re": "4", "it": [{"id": "n_60540", "t": 60540, "a1": 1, "a2": 0}]},
]
CLOUD_LATEST = [
    {"id": "s_20260813_46560", "t": 68061, "a1": 1, "a2": 0},
    {"id": "d_20260813_61500", "t": 83001, "a1": 0, "a2": 1},
]
CLOUD_NEXT_TICK = 83001


def test_replay_matches_cloud_exactly(warsaw_tz):
    deferred_fire = time.mktime((2026, 8, 13, 17, 5, 0, 0, 0, -1))
    feed = {
        "schedule": [dict(g, it=[dict(i) for i in g["it"]])
                     for g in CAPTURE_SCHEDULE],
        "deferred": [{"id": "d_20260813_61500", "a1": 0, "a2": 1,
                      "fire_at": deferred_fire}],
        "v": 2,
    }
    latest = _build_latest(feed, CAPTURE_TS)
    assert latest == CLOUD_LATEST
    assert _compute_next_tick(latest) == CLOUD_NEXT_TICK


def test_far_future_meals_stay_out_of_latest(warsaw_tz):
    """Sunday's meals, four days from the capture moment, are in `schedule`
    but the cloud never put them in `latest` — the window is today+tomorrow."""
    feed = {"schedule": [
        {"re": "1", "it": [{"id": "n_50100", "t": 50100, "a1": 1, "a2": 0}]},
    ], "v": 2}
    assert _build_latest(feed, CAPTURE_TS) == []
    assert _compute_next_tick([]) == 86340


def test_todays_own_passed_meal_is_excluded(warsaw_tz):
    """n_60540 is 16:49 on a Wednesday; at 18:01 the same Wednesday it is
    past, and the cloud did not list next week's instance either."""
    feed = {"schedule": [
        {"re": "4", "it": [{"id": "n_60540", "t": 60540, "a1": 1, "a2": 0}]},
    ], "v": 2}
    assert _build_latest(feed, CAPTURE_TS) == []


# --- single-hopper (D4H/D4H2) amount shape ----------------------------------
# A single-hopper feeder's meal carries one `a`, not the Dual-Hopper's a1/a2.
# The firmware fires from latest[], so latest must repeat `a`: a D4H handed
# a1/a2 runs the feed cycle and dispenses nothing (real_amount 0, err_code 8 —
# codes.FEED_RESULT[8], the mirror of the Dual-Hopper's issue #2).

def test_amount_fields_preserves_the_model_shape():
    assert _amount_fields({"a": 20}) == {"a": 20}
    assert _amount_fields({"a1": 1, "a2": 6}) == {"a1": 1, "a2": 6}
    assert _amount_fields({}) == {"a1": 0, "a2": 0}
    # `a` is the single-hopper key and wins when a payload carries both.
    assert _amount_fields({"a": 5, "a1": 9, "a2": 9}) == {"a": 5}


def test_single_hopper_meal_carries_a_into_latest():
    """The D4H2 bug: a meal with only `a` must reach latest[] as `a`, never
    downgraded to a1/a2. This is the deterministic form of the live check —
    'does latest now carry a:20 at fire time'."""
    now = time.time()
    lt = time.localtime(now)
    secs = lt.tm_hour * 3600 + lt.tm_min * 60 + lt.tm_sec
    future_t = (secs + 7200) % 86400
    feed = {"schedule": [{"re": "1,2,3,4,5,6,7", "it": [
        {"id": f"n_{future_t}", "t": future_t, "a": 20},
    ]}], "v": 2}
    latest = _build_latest(feed, now)
    assert latest, "an all-week meal 2h out must appear"
    assert all(e["a"] == 20 and "a1" not in e and "a2" not in e for e in latest)
    assert latest[0]["id"].startswith("s_")
    assert 7100 < latest[0]["t"] < 7300


def test_single_hopper_deferred_carries_a():
    now = time.time()
    feed = {
        "schedule": [{"re": "1,2,3,4,5,6,7", "it": []}],
        "deferred": [{"id": "d_20260819_43200", "a": 20, "fire_at": now + 3600}],
        "v": 2,
    }
    d_entries = [e for e in _build_latest(feed, now) if e["id"].startswith("d_")]
    assert len(d_entries) == 1
    assert d_entries[0]["a"] == 20
    assert "a1" not in d_entries[0] and "a2" not in d_entries[0]


async def test_http_serves_single_hopper_a_end_to_end():
    """What a D4H2 receives on its dev_feed_get poll: schedule[].it[] keeps `a`,
    itemJsonString echoes it, and the recomputed latest[] carries `a` — the
    thing that was zeroed to a1/a2 and made the feed dispense nothing."""
    app, reg = _app(device_type="d4h")
    d = reg.get(1)
    now = time.time()
    lt = time.localtime(now)
    secs = lt.tm_hour * 3600 + lt.tm_min * 60 + lt.tm_sec
    future_t = (secs + 7200) % 86400
    d.config["feed_schedule"] = {
        "schedule": [{"re": "1,2,3,4,5,6,7", "it": [
            {"id": f"n_{future_t}", "t": future_t, "a": 20},
        ]}],
        "v": 2,
    }
    async with TestClient(TestServer(app)) as c:
        r = await c.get(
            "/6/d4h/dev_feed_get",
            headers={"X-Device": "id=1&nonce=x&timestamp=1&type=d4h&sign=x"})
        result = (await r.json())["result"]
        meal = result["schedule"][0]["it"][0]
        assert meal == {"id": f"n_{future_t}", "t": future_t, "a": 20}
        assert result["schedule"][0]["itemJsonString"] == \
            f'[{{"a":20,"id":"n_{future_t}","t":{future_t}}}]'
        assert result["latest"]
        assert all(e["a"] == 20 and "a1" not in e for e in result["latest"])


# --- serve-time behaviour ----------------------------------------------------

async def test_empty_schedule_matches_cloud():
    """No schedule: one all-week empty group, latest [], and the cloud's
    86340 constant — never a computed tick."""
    app, reg = _app()
    async with TestClient(TestServer(app)) as c:
        result = await _get_feed(c)
        assert set(result.keys()) == {"schedule", "nextTick", "latest"}
        assert result["schedule"] == [
            {"re": "1,2,3,4,5,6,7", "it": [], "itemJsonString": "[]"}]
        assert result["nextTick"] == 86340
        assert result["latest"] == []


async def test_recurring_meal_appears_with_live_countdown():
    """An all-week meal 2h from now must produce an s_ entry whose t is the
    seconds until it fires, and nextTick must be the last entry's t."""
    app, reg = _app()
    d = reg.get(1)
    now = time.time()
    lt = time.localtime(now)
    secs_since_midnight = lt.tm_hour * 3600 + lt.tm_min * 60 + lt.tm_sec
    future_t = (secs_since_midnight + 7200) % 86400
    d.config["feed_schedule"] = {
        "schedule": [{"re": "1,2,3,4,5,6,7", "it": [
            {"id": f"n_{future_t}", "t": future_t, "a1": 1, "a2": 0},
        ]}],
        "v": 2,
    }
    async with TestClient(TestServer(app)) as c:
        result = await _get_feed(c)
        entry = result["latest"][0]
        assert entry["id"].startswith("s_")
        assert entry["a1"] == 1 and entry["a2"] == 0
        assert 7100 < entry["t"] < 7300
        assert result["nextTick"] == max(e["t"] for e in result["latest"])


async def test_itemJsonString_matches_cloud_byte_for_byte():
    """The cloud serializes it[] with keys in alphabetical order and no
    whitespace."""
    app, reg = _app()
    d = reg.get(1)
    d.config["feed_schedule"] = {
        "schedule": [{"re": "5", "it": [
            {"id": "n_46560", "t": 46560, "a1": 1, "a2": 0},
        ]}],
        "v": 2,
    }
    async with TestClient(TestServer(app)) as c:
        result = await _get_feed(c)
        assert result["schedule"][0]["itemJsonString"] == \
            '[{"a1":1,"a2":0,"id":"n_46560","t":46560}]'
        assert json.loads(result["schedule"][0]["itemJsonString"]) == \
            result["schedule"][0]["it"]


async def test_deferred_feed_appears_in_latest():
    app, reg = _app()
    d = reg.get(1)
    future = time.time() + 3600
    d.config["feed_schedule"] = {
        "schedule": [{"re": "1,2,3,4,5,6,7", "it": []}],
        "deferred": [{"id": "d_20260813_61500", "a1": 0, "a2": 1, "fire_at": future}],
        "v": 2,
    }
    async with TestClient(TestServer(app)) as c:
        result = await _get_feed(c)
        d_entries = [e for e in result["latest"] if e["id"].startswith("d_")]
        assert len(d_entries) == 1
        assert 3550 < d_entries[0]["t"] < 3650
        assert result["nextTick"] == d_entries[0]["t"]


async def test_expired_deferred_is_pruned():
    app, reg = _app()
    d = reg.get(1)
    d.config["feed_schedule"] = {
        "schedule": [{"re": "1,2,3,4,5,6,7", "it": []}],
        "deferred": [{"id": "d_20260812_10000", "a1": 1, "a2": 0, "fire_at": time.time() - 60}],
        "v": 2,
    }
    async with TestClient(TestServer(app)) as c:
        result = await _get_feed(c)
        assert result["latest"] == []
        assert d.config["feed_schedule"]["deferred"] == []


async def test_far_future_deferred_is_kept_but_not_listed():
    """A deferred feed past tomorrow stays stored — it must not be pruned —
    but does not enter latest until its day comes into the window."""
    app, reg = _app()
    d = reg.get(1)
    far = time.time() + 5 * 86400
    d.config["feed_schedule"] = {
        "schedule": [{"re": "1,2,3,4,5,6,7", "it": []}],
        "deferred": [{"id": "d_20260817_50000", "a1": 1, "a2": 0, "fire_at": far}],
        "v": 2,
    }
    async with TestClient(TestServer(app)) as c:
        result = await _get_feed(c)
        assert result["latest"] == []
        assert len(d.config["feed_schedule"]["deferred"]) == 1


# --- minute-schedule migration ----------------------------------------------

def test_minute_schedule_is_migrated():
    """A 2.0.0/2.0.1 panel save stored t in minutes; it must come back as
    seconds with cloud-scheme ids, exactly once."""
    feed = {"schedule": [{"re": "1,2,3,4,5,6,7", "it": [
        {"id": "n_1082", "t": 1082, "a1": 1, "a2": 0},
        {"id": 2, "t": 963, "a1": 1, "a2": 0},
    ]}]}
    assert migrate_minute_schedule(feed) is True
    assert feed["schedule"][0]["it"] == [
        {"id": "n_64920", "t": 64920, "a1": 1, "a2": 0},
        {"id": "n_57780", "t": 57780, "a1": 1, "a2": 0},
    ]
    assert feed["v"] == 2
    assert migrate_minute_schedule(feed) is False


def test_stamped_early_morning_schedule_is_not_migrated():
    """Post-fix, a meal before 00:24 has t < 1440 legitimately; the v stamp
    is what keeps the migration off it."""
    feed = {"schedule": [{"re": "1", "it": [
        {"id": "n_1200", "t": 1200, "a1": 1, "a2": 0},
    ]}], "v": 2}
    assert migrate_minute_schedule(feed) is False
    assert feed["schedule"][0]["it"][0]["t"] == 1200


def test_seconds_schedule_without_stamp_is_left_alone():
    """Any meal at or past 00:24 proves the schedule is seconds-based; only
    the stamp is added."""
    feed = {"schedule": [{"re": "1", "it": [
        {"id": "n_46560", "t": 46560, "a1": 1, "a2": 0},
    ]}]}
    assert migrate_minute_schedule(feed) is False
    assert feed["schedule"][0]["it"][0]["t"] == 46560
    assert feed["v"] == 2


# --- D4: one `a`, in tenths of a portion; `latest` capped at five ---------------
# Real cloud dev_feed_get for a D4 (firmware 1.267), captured through proxy mode
# on 2026-12-13 at 15:52 local (upstream PR #68). Four meals a day; `latest`
# holds FIVE entries in time order -- 19:01 appears today AND tomorrow while
# tomorrow's 23:30 is cut off -- and nextTick is the last one.
D4_CLOUD_REPLY = {"result": {
    "schedule": [{"re": "1,2,3,4,5,6,7", "it": [
        {"id": "n_18000", "t": 18000, "a": 10}, {"id": "n_43200", "t": 43200, "a": 10},
        {"id": "n_68460", "t": 68460, "a": 10}, {"id": "n_84600", "t": 84600, "a": 10}],
        "itemJsonString": '[{"a":10,"id":"n_18000","t":18000},{"a":10,"id":"n_43200","t":43200},'
                          '{"a":10,"id":"n_68460","t":68460},{"a":10,"id":"n_84600","t":84600}]'}],
    "nextTick": 97752,
    "latest": [{"id": "s_20261213_68460", "t": 11352, "a": 10},
               {"id": "s_20261213_84600", "t": 27492, "a": 10},
               {"id": "s_20261214_18000", "t": 47292, "a": 10},
               {"id": "s_20261214_43200", "t": 72492, "a": 10},
               {"id": "s_20261214_68460", "t": 97752, "a": 10}]}}


@pytest.fixture
def capture_time(monkeypatch):
    """The handler's clock at the capture's own moment (2026-12-13 15:52 local). `latest` is today and tomorrow counted from
    NOW, so with four meals a day it holds four entries late at night and five by day: unpinned, the cap test passed or
    failed with the hour it ran (LPW-229)."""
    import types
    fixed = time.mktime((2026, 12, 13, 15, 52, 0, 0, 0, -1))
    proxy = types.SimpleNamespace(**{n: getattr(time, n) for n in ("localtime", "mktime", "strftime")}, time=lambda: fixed)
    monkeypatch.setattr("localpaw.http.handlers.feed.time", proxy)


def _stored_app(device_type, meals, amount_key="a1", amount=1):
    app, reg = _app(device_type)
    item = (lambda t: {"id": f"n_{t}", "t": t, amount_key: amount}
            | ({"a2": 0} if amount_key == "a1" else {}))
    reg.get(1).config["feed_schedule"] = {"v": 2, "schedule": [
        {"re": "1,2,3,4,5,6,7", "it": [item(t) for t in meals]}]}
    return app


async def _get_feed_as(client, device_type):
    r = await client.get(f"/6/{device_type}/dev_feed_get",
                         headers={"X-Device": f"id=1&nonce=x&timestamp=1&type={device_type}&sign=x"})
    return (await r.json())["result"]


async def test_d4_meals_carry_one_a_in_tenths(capture_time):
    app = _stored_app("d4", [18000, 43200])
    async with TestClient(TestServer(app)) as client:
        res = await _get_feed_as(client, "d4")
    items = res["schedule"][0]["it"]
    assert items == [{"id": "n_18000", "t": 18000, "a": 10}, {"id": "n_43200", "t": 43200, "a": 10}]
    assert json.loads(res["schedule"][0]["itemJsonString"]) == items
    assert all(set(e) == {"id", "t", "a"} and e["a"] == 10 for e in res["latest"])
    # What is STORED is still portions: the wire form is not written back.
    stored = app["registry"].get(1).config["feed_schedule"]["schedule"][0]["it"][0]
    assert stored["a1"] == 1 and "a" not in stored


async def test_d4_latest_is_capped_at_five_in_time_order(capture_time):
    app = _stored_app("d4", [18000, 43200, 68460, 84600])
    async with TestClient(TestServer(app)) as client:
        res = await _get_feed_as(client, "d4")
    latest = res["latest"]
    assert len(latest) == 5
    assert [e["t"] for e in latest] == sorted(e["t"] for e in latest)
    assert res["nextTick"] == latest[-1]["t"]
    # Same shape as the cloud's reply, key for key.
    assert set(res) == set(D4_CLOUD_REPLY["result"])
    assert [set(e) for e in latest] == [set(e) for e in D4_CLOUD_REPLY["result"]["latest"]]


async def test_d4sh_wire_format_is_unchanged():
    app = _stored_app("d4sh", [18000, 28800, 43200, 68460, 75600, 84600])
    async with TestClient(TestServer(app)) as client:
        res = await _get_feed_as(client, "d4sh")
    assert all({"a1", "a2"} <= set(i) and "a" not in i for i in res["schedule"][0]["it"])
    assert len(res["latest"]) > 5  # no cap: today's remaining + all of tomorrow's (six meals, so it holds at any hour)


async def test_d4h_stored_a_is_served_as_stored_not_scaled_again():
    """The D4H already STORES the raw `a` (10 ~ one portion); it must not be x10."""
    app = _stored_app("d4h", [18000, 28800, 43200, 68460, 75600, 84600], amount_key="a", amount=10)
    async with TestClient(TestServer(app)) as client:
        res = await _get_feed_as(client, "d4h")
    assert [i["a"] for i in res["schedule"][0]["it"]] == [10] * 6
    assert all(e["a"] == 10 for e in res["latest"])
    assert len(res["latest"]) > 5


@pytest.mark.parametrize("t", [68400, 68418, 0, 86399])
def test_a_latest_entry_names_the_second_of_its_item_and_counts_down_to_that_same_second(warsaw_tz, t):
    """localkit 1.3.0 (PR #69): a schedule item at HH:MM:18 with a countdown cut to HH:MM:00 made a
    D4SH fire, find no item at that second and answer err_code 10 with nothing dispensed. Ours
    builds the id and the countdown from the same `t`, so they cannot drift; this pins it, for a
    whole minute and for a second the panel's raw editor could still store."""
    now = time.mktime((2026, 12, 23, 6, 0, 0, 0, 0, -1))
    feed = {"schedule": [{"re": "1,2,3,4,5,6,7",
                          "it": [{"id": f"n_{t}", "t": t, "a1": 1, "a2": 0}]}], "v": 2}
    today = [e for e in _build_latest(feed, now) if e["id"].startswith("s_20261223_")]
    assert len(today) <= 1
    if t > 6 * 3600:
        (entry,) = today
        midnight = time.mktime((2026, 12, 23, 0, 0, 0, 0, 0, -1))
        assert entry["id"] == f"s_20261223_{t}"
        assert midnight + t - now - 1 < entry["t"] <= midnight + t - now
