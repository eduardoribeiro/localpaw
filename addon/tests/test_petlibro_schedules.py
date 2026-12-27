"""Run schedules and Skip next feeding for a Petlibro feeder (LPW-206).

Pausing sends the feeder an EMPTY plan and keeps the stored one; a skip is the plan item's `skipEndTime`, the end of the
skipped run's local day. Both mirror what Petlibro Local does on hardware (MIT, see THIRD_PARTY.md). A change that the
feeder refuses is put back, so what Home Assistant shows is what the feeder holds.
"""
import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from aiohttp.test_utils import TestClient, TestServer

from localpaw.devices.ble import BLERegistry
from localpaw.devices.registry import DeviceRegistry
from localpaw.manufacturers.petlibro import ha as plha
from localpaw.manufacturers.petlibro import plans, protocol
from localpaw.manufacturers.petlibro.plans import Meal, PlanError, PlanStore
from localpaw.manufacturers.petlibro.runtime import PetlibroRuntime
from localpaw.manufacturers.petlibro.service import Service
from localpaw.web.hub import EventHub
from localpaw.web.panel import create_panel_app

LISBON = ZoneInfo("Europe/Lisbon")
FEEDER = "AF06ABC1234BD0001"      # PLAF301
DAILY = list(range(7))


def at(y, mo, d, h, mi, tz=LISBON):
    return datetime(y, mo, d, h, mi, tzinfo=tz).timestamp()


# ---- the plan model ----------------------------------------------------------------------------------------

def test_a_skipped_run_does_not_happen_and_the_next_day_does():
    meal = Meal("08:00", tuple(DAILY), 1, skip_end_ms=int(at(2026, 6, 11, 0, 0) * 1000))
    got = plans.occurrences([meal], LISBON, at(2026, 6, 10, 0, 0), at(2026, 6, 12, 23, 0))
    assert [datetime.fromtimestamp(t, LISBON).day for t, _ in got] == [11, 12], "the 10th is skipped, nothing else"
    assert plans.next_meal([meal], LISBON, at(2026, 6, 10, 6, 0))[0] == at(2026, 6, 11, 8, 0)


def test_a_skip_ends_at_local_midnight_and_a_short_day_is_not_86400_seconds():
    meal = Meal("08:00", tuple(DAILY), 1)
    # 29 March 2026 is 23 hours long in Lisbon (the clocks go forward at 01:00 UTC)
    end = plans.skip_end_ms(meal, LISBON, at(2026, 3, 29, 0, 30))
    assert end == int(at(2026, 3, 30, 0, 0) * 1000)
    assert end == int(datetime(2026, 3, 29, 23, 0, tzinfo=timezone.utc).timestamp() * 1000)
    assert plans.skip_end_ms(Meal("08:00", (), 1), LISBON, at(2026, 3, 29, 0, 30)) is None


def test_a_skip_reaches_the_feeder_as_skipEndTime_only_while_it_is_ahead():
    now = at(2026, 6, 10, 6, 0)
    ahead = Meal("08:00", tuple(DAILY), 1, skip_end_ms=int(at(2026, 6, 11, 0, 0) * 1000))
    past = Meal("09:00", tuple(DAILY), 1, skip_end_ms=int(at(2026, 6, 9, 0, 0) * 1000))
    plain = Meal("10:00", tuple(DAILY), 1)
    items = plans.wire_items([ahead, past, plain], LISBON, datetime.fromtimestamp(now, LISBON).date(), int(now * 1000))
    by_time = {i["executionTime"]: i for i in items}
    assert by_time["07:00"]["skipEndTime"] == ahead.skip_end_ms     # 08:00 Lisbon summer time is 07:00 UTC
    assert "skipEndTime" not in by_time["08:00"] and "skipEndTime" not in by_time["09:00"]


def test_a_skip_survives_the_api_round_trip_and_a_bad_one_is_refused():
    meals = plans.parse_meals("PLAF301", [{"at": "08:00", "portions": 1, "skip_end_ms": 1_800_000_000_000}])
    assert meals[0].skip_end_ms == 1_800_000_000_000 and meals[0].as_dict()["skip_end_ms"] == 1_800_000_000_000
    assert "skip_end_ms" not in plans.parse_meals("PLAF301", [{"at": "08:00", "portions": 1}])[0].as_dict()
    for bad in ("tomorrow", -1, True, 1.5):
        with pytest.raises(PlanError):
            plans.parse_meals("PLAF301", [{"at": "08:00", "portions": 1, "skip_end_ms": bad}])


# ---- the store ---------------------------------------------------------------------------------------------

def test_pause_and_skip_persist_and_change_what_the_feeder_is_known_to_hold(tmp_path):
    path = str(tmp_path / "plans.json")
    store = PlanStore(path)
    store.set(FEEDER, [Meal("08:00", (0,), 1), Meal("18:00", (0,), 1)])
    store.mark_sent(FEEDER)
    assert store.is_sent(FEEDER)
    store.set_paused(FEEDER, True)
    assert store.is_paused(FEEDER) and not store.is_sent(FEEDER), "the feeder has not been told about the pause"
    store.mark_sent(FEEDER)
    store.set_skip(FEEDER, 1, 1_800_000_000_000)
    assert not store.is_sent(FEEDER)
    again = PlanStore(path)
    assert again.is_paused(FEEDER) and again.get(FEEDER)[1].skip_end_ms == 1_800_000_000_000
    again.forget(FEEDER)
    assert not PlanStore(path).is_paused(FEEDER)
    with pytest.raises(PlanError):
        again.set_skip("nobody", 0, 1)


def test_a_failed_write_puts_the_pause_and_the_skip_back(tmp_path, monkeypatch):
    store = PlanStore(str(tmp_path / "plans.json"))
    store.set(FEEDER, [Meal("08:00", (0,), 1)])
    monkeypatch.setattr(PlanStore, "_save", lambda self: (_ for _ in ()).throw(OSError("full")))
    with pytest.raises(OSError):
        store.set_paused(FEEDER, True)
    with pytest.raises(OSError):
        store.set_skip(FEEDER, 0, 5)
    assert not store.is_paused(FEEDER) and store.get(FEEDER)[0].skip_end_ms is None


# ---- the runtime -------------------------------------------------------------------------------------------

class Receipt:
    def __init__(self, state):
        self.state = state

    def to_dict(self):
        return {"state": self.state, "detail": ""}


def runtime(tmp_path, answer="sent"):
    rt = PetlibroRuntime(str(tmp_path), 0, True, "UTC")
    rt.policy._devices[FEEDER] = {"username": "u", "password": "p"}
    rt.sent = []

    async def send_plan(serial, items, *, allow_empty=False):
        rt.sent.append((list(items), allow_empty))
        return Receipt(answer)
    rt.service.send_plan = send_plan
    return rt


MEALS = [{"at": "03:00", "days": DAILY, "portions": 1}, {"at": "15:00", "days": DAILY, "portions": 2}]


async def test_pausing_needs_a_stored_plan_because_it_erases_the_feeders_own(tmp_path):
    rt = runtime(tmp_path)
    with pytest.raises(ValueError, match="store a feeding plan"):
        await rt.set_paused(FEEDER, True)
    rt.set_plan(FEEDER, [dict(m, enabled=False) for m in MEALS])
    with pytest.raises(ValueError, match="enabled meal"):
        await rt.set_paused(FEEDER, True)
    assert rt.sent == []


async def test_pausing_sends_an_empty_plan_keeps_the_stored_one_and_resuming_sends_it_back(tmp_path):
    rt = runtime(tmp_path)
    rt.set_plan(FEEDER, MEALS)
    assert (await rt.set_paused(FEEDER, True))["state"] == "sent"
    assert rt.sent == [([], True)] and rt.plans.is_paused(FEEDER)
    assert [m["at"] for m in rt.plan(FEEDER)["meals"]] == ["03:00", "15:00"] and rt.plan(FEEDER)["paused"] is True
    assert rt.plan(FEEDER)["next_meal_at"] is None and rt._plan_wire(FEEDER) == []
    assert (await rt.set_paused(FEEDER, True))["detail"].endswith("already paused"), "nothing is sent twice"
    assert len(rt.sent) == 1
    await rt.set_paused(FEEDER, False)
    items, allow_empty = rt.sent[-1]
    assert [i["executionTime"] for i in items] == ["03:00", "15:00"] and allow_empty is False
    assert rt.plan(FEEDER)["next_meal_at"] is not None


async def test_a_pause_the_feeder_did_not_take_is_put_back(tmp_path):
    rt = runtime(tmp_path, answer="rejected")
    rt.set_plan(FEEDER, MEALS)
    assert (await rt.set_paused(FEEDER, True))["state"] == "rejected"
    assert not rt.plans.is_paused(FEEDER), "shown as running because that is what the feeder still does"


async def test_while_paused_no_meal_is_due_so_a_clock_change_is_never_held_for_one(tmp_path):
    rt = runtime(tmp_path)
    rt.set_plan(FEEDER, MEALS)
    rt.service.on_plan_acked(FEEDER)
    start, end = at(2026, 6, 10, 0, 0, timezone.utc), at(2026, 6, 11, 0, 0, timezone.utc)
    assert len(rt._planned_feeds(FEEDER, start, end)) == 2
    await rt.set_paused(FEEDER, True)
    assert rt._planned_feeds(FEEDER, start, end) is None, "the empty plan has not been acknowledged yet"
    rt.service.on_plan_acked(FEEDER)
    assert rt._planned_feeds(FEEDER, start, end) == []


async def test_skipping_the_next_meal_moves_the_next_meal_and_goes_out_as_skipEndTime(tmp_path):
    rt = runtime(tmp_path)
    rt.set_plan(FEEDER, MEALS)
    before = rt.plan(FEEDER)["next_meal_at"]
    assert (await rt.set_skip(FEEDER, True))["state"] == "sent"
    after = rt.plan(FEEDER)["next_meal_at"]
    assert after > before, "the skipped run no longer counts"
    skipped = [m for m in rt.plan(FEEDER)["meals"] if "skip_end_ms" in m]
    assert len(skipped) == 1 and skipped[0]["skip_end_ms"] > before * 1000
    items, allow_empty = rt.sent[-1]
    assert allow_empty is False and sum("skipEndTime" in i for i in items) == 1
    again = await rt.set_skip(FEEDER, True)
    assert "already skipped" in again["detail"] and len(rt.sent) == 1, "a repeated skip does not skip a second meal"


async def test_taking_a_skip_away_and_the_refusals(tmp_path):
    rt = runtime(tmp_path)
    rt.set_plan(FEEDER, MEALS)
    await rt.set_skip(FEEDER, True, 1)
    assert [i for i, m in enumerate(rt.plans.get(FEEDER)) if m.skip_end_ms] == [1]
    await rt.set_skip(FEEDER, False)
    assert not any(m.skip_end_ms for m in rt.plans.get(FEEDER))
    assert "nothing was skipped" in (await rt.set_skip(FEEDER, False))["detail"]
    with pytest.raises(ValueError, match="not in the plan"):
        await rt.set_skip(FEEDER, True, 9)
    await rt.set_paused(FEEDER, True)
    with pytest.raises(ValueError, match="paused"):
        await rt.set_skip(FEEDER, True)


async def test_a_skip_the_feeder_did_not_take_is_put_back(tmp_path):
    rt = runtime(tmp_path, answer="rejected")
    rt.set_plan(FEEDER, MEALS)
    assert (await rt.set_skip(FEEDER, True))["state"] == "rejected"
    assert not any(m.skip_end_ms for m in rt.plans.get(FEEDER))


async def test_the_switches_report_the_stored_state_and_answer_through_the_command_path(tmp_path):
    rt = runtime(tmp_path)
    rt.set_plan(FEEDER, MEALS)
    device = next(d for d in rt.devices() if d["serial"] == FEEDER)
    assert device["readings"]["schedules_on"] is True and device["readings"]["skip_next"] is False
    assert (await rt.command(FEEDER, "run_schedules", False))["state"] == "sent"
    assert next(d for d in rt.devices() if d["serial"] == FEEDER)["readings"]["schedules_on"] is False
    answer = await rt.command(FEEDER, "skip_next", True)
    assert answer["state"] == "rejected" and "paused" in answer["detail"], "a refusal is an answer, not an exception"
    await rt.command(FEEDER, "run_schedules", True)
    await rt.command(FEEDER, "skip_next", True)
    assert next(d for d in rt.devices() if d["serial"] == FEEDER)["readings"]["skip_next"] is True


# ---- the service -------------------------------------------------------------------------------------------

async def test_a_paused_feeder_that_asks_for_its_plan_is_answered_with_an_empty_one():
    svc = Service(timezone.utc)
    topic = protocol.topic("PLAF301", FEEDER, "event", "post")
    body = json.dumps({"cmd": "GET_FEEDING_PLAN_EVENT", "msgId": "m1"})
    svc.plan_wire = lambda serial: []
    out = await svc.handle(topic, body)
    assert out and json.loads(out[0][1])["plans"] == [], "the pause must survive the feeder's reboot"
    svc.plan_wire = lambda serial: None
    assert await svc.handle(topic, body) == [], "no stored plan: the feeder keeps what it holds"


# ---- Home Assistant ----------------------------------------------------------------------------------------

def test_the_two_switches_appear_with_a_plan_and_not_without_one():
    with_plan = {"serial": FEEDER, "model": "PLAF301", "readings": {"battery_percent": 80, "schedules_on": False,
                                                                     "skip_next": True}}
    doc = plha.state_document(with_plan)
    assert doc["schedules_on"] is False and doc["skip_next"] is True
    assert {"schedules_on", "skip_next"} <= set(plha.entities_for("PLAF301"))
    without = plha.state_document({"serial": FEEDER, "model": "PLAF301", "readings": {"battery_percent": 80}})
    assert "schedules_on" not in without and "skip_next" not in without
    topics = {t: p for t, p in plha.discovery(with_plan, ["schedules_on", "skip_next"], "homeassistant")}
    cmd = {p["command_topic"] for p in topics.values()}
    assert cmd == {f"localpaw/petlibro/{FEEDER}/cmd/run_schedules", f"localpaw/petlibro/{FEEDER}/cmd/skip_next"}
    assert all(t.startswith("homeassistant/switch/") for t in topics)


async def test_only_on_and_off_reach_the_schedule_controls():
    calls = []

    async def command(serial, control, value):
        calls.append((control, value))
        return {"state": "sent", "detail": ""}
    handler = plha.PetlibroHA(object()).handle_command
    for control in ("run_schedules", "skip_next"):
        for word in (b"ON", b"OFF", b"on", b"maybe", b""):
            await handler(f"localpaw/petlibro/{FEEDER}/cmd/{control}", word, command)
    assert calls == [("run_schedules", True), ("run_schedules", False), ("run_schedules", True),
                     ("skip_next", True), ("skip_next", False), ("skip_next", True)]


# ---- the API -----------------------------------------------------------------------------------------------

async def test_the_schedules_endpoint_pauses_skips_and_refuses_what_it_cannot_do(tmp_path):
    rt = runtime(tmp_path)
    app = create_panel_app(DeviceRegistry(), BLERegistry(), EventHub(),
                           {"api_url": "http://x/6/", "mqtt_tls": True, "mqtt_tls_port": 443,
                            "capture": False, "capture_dir": "/nope"}, None, petlibro=rt)
    c = TestClient(TestServer(app))
    await c.start_server()
    try:
        post = lambda body: c.post("/api/petlibro/schedules", json=body)  # noqa: E731
        r = await post({"serial": FEEDER, "paused": True})
        assert r.status == 400 and "store a feeding plan" in (await r.json())["error"]
        rt.set_plan(FEEDER, MEALS)
        assert (await post({"serial": FEEDER, "paused": True})).status == 200
        assert rt.plans.is_paused(FEEDER)
        for bad in ({"serial": FEEDER}, {"serial": FEEDER, "paused": True, "skip": True},
                    {"serial": FEEDER, "paused": "yes"}, {"serial": FEEDER, "skip": True, "meal": "x"}):
            assert (await post(bad)).status == 400
        r = await post({"serial": FEEDER, "skip": True})
        assert r.status == 400 and "paused" in (await r.json())["error"]
        assert (await post({"serial": FEEDER, "paused": False})).status == 200
        assert (await post({"serial": FEEDER, "skip": True, "meal": 0})).status == 200
        assert rt.plans.get(FEEDER)[0].skip_end_ms is not None
    finally:
        await c.close()
