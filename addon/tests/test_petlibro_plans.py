"""A feeder's feeding plan: validation, next meal, and the UTC form a device would hold (LPW-104, fixtures only)."""
import json
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from localpaw.manufacturers.petlibro import plans
from localpaw.manufacturers.petlibro.plans import Meal, PlanError, PlanStore

LISBON = ZoneInfo("Europe/Lisbon")   # UTC+0 in winter, +1 in summer
NY = ZoneInfo("America/New_York")


def ts(y, mo, d, h, mi, tz):
    return datetime(y, mo, d, h, mi, tzinfo=tz).timestamp()


def test_a_plan_is_validated_and_nothing_half_valid_is_stored():
    ok = plans.parse_meals("PLAF301", [{"at": "08:00", "days": [0, 2], "portions": 3},
                                       {"at": "06:30", "portions": 1, "enabled": False}])
    assert [m.at for m in ok] == ["06:30", "08:00"] and ok[0].days == tuple(range(7)) and ok[0].enabled is False
    bad = [("PLAF301", [{"at": "8:00", "portions": 1}]), ("PLAF301", [{"at": "24:00", "portions": 1}]),
           ("PLAF301", [{"at": "08:00", "portions": 13}]), ("PLAF203", [{"at": "08:00", "portions": 6}]), ("PLAF108", [{"at": "08:00", "portions": 6}]), ("PLAF301", [{"at": "08:00", "portions": 0}]),
           ("PLAF301", [{"at": "08:00", "portions": True}]), ("PLAF301", [{"at": "08:00", "portions": 1.5}]),
           ("PLAF301", [{"at": "08:00", "portions": 1, "days": [7]}]), ("PLAF301", [{"at": "08:00", "portions": 1, "days": []}]),
           ("PLAF301", [{"at": "08:00", "portions": 1, "enabled": "yes"}]), ("PLAF301", ["08:00"]),
           ("PLAF301", "nope"), ("PLAF301", [{"at": "08:00", "portions": 1}] * 25),
           ("PLAF109", [{"at": "08:00", "portions": 1}])]
    for model, raw in bad:
        with pytest.raises(PlanError):
            plans.parse_meals(model, raw)
    assert plans.parse_meals("PLAF103", [{"at": "08:00", "portions": 12}])[0].portions == 12, "Granary goes to 12"
    assert plans.parse_meals("PLAF301", [{"at": "08:00", "portions": 12}])[0].portions == 12, "One RFID goes to 12"
    for model in ("PLAF203", "PLAF108"):    # no figure of their own: Petlibro Local's 5
        assert plans.parse_meals(model, [{"at": "08:00", "portions": 5}])[0].portions == 5
    assert plans.parse_meals("PLAF301", []) == [], "an empty plan is a plan"


def test_the_next_meal_follows_local_days_and_skips_disabled_meals():
    meals = [Meal("08:00", (0,), 2), Meal("12:00", (0, 1), 1, enabled=False), Meal("19:00", (1,), 3)]
    monday_9 = ts(2026, 12, 7, 9, 0, LISBON)     # Monday
    at, meal = plans.next_meal(meals, LISBON, monday_9)
    assert at == ts(2026, 12, 8, 19, 0, LISBON) and meal.portions == 3, "Tuesday 19:00; the 12:00 is disabled"
    assert plans.next_meal(meals, LISBON, ts(2026, 12, 8, 19, 0, LISBON))[0] == ts(2026, 12, 14, 8, 0, LISBON), \
        "a meal at exactly now is not the next one; the next is next Monday"
    assert plans.next_meal([], LISBON, monday_9) is None
    assert plans.next_meal([Meal("08:00", (0,), 1, enabled=False)], LISBON, monday_9) is None


def test_occurrences_across_midnight_and_a_clock_change_use_local_days():
    meals = [Meal("23:30", tuple(range(7)), 1), Meal("00:15", tuple(range(7)), 1)]
    start, end = ts(2026, 12, 7, 23, 0, LISBON), ts(2026, 12, 8, 1, 0, LISBON)
    got = [m.at for _, m in plans.occurrences(meals, LISBON, start, end)]
    assert got == ["23:30", "00:15"]
    # New York springs forward on 2026-03-08: 08:00 local that day is 12:00 UTC (EDT), the day before 13:00 UTC.
    daily = [Meal("08:00", tuple(range(7)), 1)]
    sat = plans.occurrences(daily, NY, ts(2026, 3, 7, 0, 0, NY), ts(2026, 3, 7, 23, 59, NY))[0][0]
    sun = plans.occurrences(daily, NY, ts(2026, 3, 8, 0, 0, NY), ts(2026, 3, 8, 23, 59, NY))[0][0]
    assert datetime.fromtimestamp(sat, timezone.utc).hour == 13 and datetime.fromtimestamp(sun, timezone.utc).hour == 12
    assert plans.occurrences(daily, NY, 10, 5) == []


def test_the_utc_form_moves_the_weekday_when_the_local_time_is_on_the_other_side_of_utc_midnight():
    # Lisbon in winter is UTC+0: nothing moves.
    assert plans.utc_form(Meal("08:00", (0, 2), 1), LISBON, date(2026, 12, 9)) == [("08:00", (0, 2))]
    # New York in winter is UTC-5: a local 20:00 Monday is 01:00 UTC TUESDAY; a local 20:00 Sunday is 01:00 Monday.
    assert plans.utc_form(Meal("20:00", (0, 6), 1), NY, date(2026, 12, 9)) == [("01:00", (0, 1))]
    # And the west side: Tokyo (UTC+9) local 07:00 Monday is 22:00 UTC SUNDAY.
    assert plans.utc_form(Meal("07:00", (0,), 1), ZoneInfo("Asia/Tokyo"), date(2026, 12, 9)) == [("22:00", (6,))]


def test_the_same_local_meal_is_a_different_utc_time_in_summer_so_a_winter_plan_is_an_hour_out():
    meal = Meal("08:00", tuple(range(7)), 1)
    winter = plans.utc_form(meal, NY, date(2026, 1, 14))
    summer = plans.utc_form(meal, NY, date(2026, 7, 15))
    assert winter == [("13:00", tuple(range(7)))] and summer == [("12:00", tuple(range(7)))]
    # The week of the change itself holds both.
    both = plans.utc_form(meal, NY, date(2026, 3, 8))
    assert [t for t, _ in both] == ["12:00", "13:00"]


def test_the_store_survives_a_restart_and_a_damaged_file_starts_empty(tmp_path, caplog):
    path = str(tmp_path / "plans.json")
    store = PlanStore(path)
    assert store.get("AF06X") is None
    store.set("AF06X", [Meal("08:00", (0,), 2)])
    store.set("AF06Y", [])
    again = PlanStore(path)
    assert again.get("AF06X") == [Meal("08:00", (0,), 2)] and again.get("AF06Y") == [], "empty is still a plan"
    again.forget("AF06X")
    assert PlanStore(path).get("AF06X") is None and PlanStore(path).get("AF06Y") == []
    (tmp_path / "plans.json").write_text("{not json")
    assert PlanStore(path).get("AF06Y") is None


def test_a_failed_write_keeps_the_previous_plan(tmp_path, monkeypatch):
    store = PlanStore(str(tmp_path / "plans.json"))
    store.set("S", [Meal("08:00", (0,), 1)])

    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(plans, "atomic_write_text", boom)
    with pytest.raises(OSError):
        store.set("S", [Meal("09:00", (1,), 2)])
    assert store.get("S") == [Meal("08:00", (0,), 1)]
    with pytest.raises(OSError):
        store.set("NEW", [Meal("09:00", (1,), 2)])
    assert store.get("NEW") is None
    assert json.loads((tmp_path / "plans.json").read_text())["plans"]["S"][0]["at"] == "08:00"


def test_the_wire_items_are_utc_with_weekdays_one_to_seven_and_enabled_meals_only():
    meals = [Meal("20:00", (0, 6), 2), Meal("08:00", (0, 2), 3), Meal("12:00", (1,), 1, enabled=False)]
    items = plans.wire_items(meals, NY, date(2026, 12, 9), 1_700_000_000_000)
    # 20:00 New York is 01:00 UTC the next day: Monday->Tuesday (2), Sunday->Monday (1). 08:00 is 13:00 UTC.
    assert [(i["executionTime"], i["repeatDay"], i["grainNum"]) for i in items] == [
        ("01:00", [1, 2], 2), ("13:00", [1, 3], 3)]
    assert all(i["syncTime"] == 1_700_000_000_000 and i["enableAudio"] is False and i["audioTimes"] == 1 for i in items)
    assert len({i["planId"] for i in items}) == 2 and all(i["planId"] >= plans.PLAN_ID_BASE for i in items)
    assert plans.wire_items(meals, NY, date(2026, 12, 9), 5)[0]["planId"] == items[0]["planId"]  # stable


def test_a_week_across_a_clock_change_gives_one_meal_two_items():
    # Europe/Lisbon changes on 2026-10-25: Sunday 08:00 local is 07:00 UTC after, 08:00 UTC before.
    items = plans.wire_items([Meal("08:00", (0, 6), 1)], LISBON, date(2026, 10, 25), 1)
    assert sorted(i["executionTime"] for i in items) == ["07:00", "08:00"]
    assert len({i["planId"] for i in items}) == 2


def test_the_plan_message_replaces_the_whole_list_and_never_erases_by_accident():
    import json as _json
    from localpaw.manufacturers.petlibro import feeder, protocol
    items = plans.wire_items([Meal("08:00", (0,), 2)], LISBON, date(2026, 12, 9), 9)
    body = _json.loads(feeder.plan_message(items, "lp1"))
    assert body["cmd"] == "FEEDING_PLAN_SERVICE" and body["msgId"] == "lp1" and body["plans"] == items
    with pytest.raises(protocol.Refused):
        feeder.plan_message([], "lp2")
    assert _json.loads(feeder.plan_message([], "lp3", allow_empty=True))["plans"] == []
