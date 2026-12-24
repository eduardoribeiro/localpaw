"""Moving from Petlibro Local: reading its data file, converting its plans, and what Home Assistant keeps (LPW-113)."""
import json
from datetime import date, timezone
from zoneinfo import ZoneInfo

import pytest
from localpaw.manufacturers.petlibro import maintenance, migration, plans

FOUNTAIN = "WF03ABC1234BD0001"
FEEDER = "AF06ABC1234BD0001"
LISBON = ZoneInfo("Europe/Lisbon")
TODAY = date(2026, 12, 24)  # a Thursday, winter: Lisbon is UTC+0


def _file(**over):
    data = {
        "devices": {
            FOUNTAIN: {"name": "Water", "device_type": "dockstream_rfid", "mqtt_user": "u", "mqtt_pass": "SECRET",
                       "filter_life_days": 21, "cleaning_interval_days": 10, "last_cleaned_ts": 1_766_000_000_000,
                       "notifications": {"water_low": True}, "notify_push": True},
            FEEDER: {"name": "Feeder", "device_type": "one_rfid", "desiccant_life_days": 20,
                     "last_desiccant_ts": 1_766_100_000_000, "bowl_cleaning_interval_days": 5,
                     "housing_cleaning_interval_days": 40},
            "ZZ99NOPE": {"name": "unknown model"},
        },
        "pets": {"p1": {"name": "Misty", "rfid_tag": "ABC123", "device_serials": [FEEDER], "mqtt_pass": "x"}},
        "settings": {"feeder_timezone": "Europe/Lisbon", "mqtt_pass": "HUNTER2"},
        "_feeding_plans": {FEEDER: [
            {"planId": 1, "executionTime": "07:30", "repeatDay": [1, 2, 3, 4, 5, 6, 7], "grainNum": 2},
            {"planId": 2, "executionTime": "23:30", "repeatDay": [5], "grainNum": 1},
            {"planId": 3, "executionTime": "12:00", "repeatDay": [], "grainNum": 99},
            {"planId": 4, "executionTime": "not a time", "grainNum": 1}]},
        "_feeding_plans_tz": {FEEDER: {"tz": "Europe/Lisbon", "offset": 0}},
    }
    data.update(over)
    return data


def test_only_a_petlibro_local_file_is_accepted_and_unknown_serials_are_dropped():
    for bad in (b"not json", b"[]", b'{"nodevices": 1}', b'{"devices": []}'):
        with pytest.raises(migration.MigrationError):
            migration.parse(bad)
    got = migration.parse(json.dumps(_file()).encode())
    assert set(got.devices) == {FOUNTAIN, FEEDER} and set(got.pets) == {"p1"}
    with pytest.raises(migration.MigrationError):
        migration.parse(b"x" * (migration.MAX_BYTES + 1))


def test_their_utc_plans_become_local_meals_and_bad_ones_are_named():
    meals, notes = migration.convert_plan("PLAF301", _file()["_feeding_plans"][FEEDER], LISBON, TODAY)
    assert [(m.at, m.days, m.portions) for m in meals] == [("07:30", tuple(range(7)), 2), ("23:30", (4,), 1)]
    assert any("99 portions" in n for n in notes) and any("not a time" in n for n in notes)
    assert migration.convert_plan("PLAF109", [{"executionTime": "07:30", "grainNum": 1}], LISBON, TODAY)[0] == []


def test_a_meal_moves_across_midnight_to_the_local_weekday():
    tokyo = ZoneInfo("Asia/Tokyo")  # UTC+9: Friday 23:30 UTC is Saturday 08:30 there
    meals, _ = migration.convert_plan("PLAF301", [{"executionTime": "23:30", "repeatDay": [5], "grainNum": 1}], tokyo,
                                      TODAY)
    assert [(m.at, m.days) for m in meals] == [("08:30", (5,))]


def test_the_report_has_no_secret_and_says_what_is_not_carried():
    export = migration.parse(_file())
    out = migration.report(export, tz=timezone.utc, today=TODAY)
    text = json.dumps(out)
    assert "SECRET" not in text and "HUNTER2" not in text, "names of what is not carried, never their values"
    fountain = next(d for d in out["devices"] if d["serial"] == FOUNTAIN)
    assert {"mqtt_user", "mqtt_pass", "notifications", "notify_push"} <= set(fountain["not_carried"])
    assert fountain["upkeep"]["filter_life_days"] == 21 and fountain["upkeep"]["last_cleaned_ts"] == 1_766_000_000
    feeder = next(d for d in out["devices"] if d["serial"] == FEEDER)
    assert feeder["plan_zone"] == "Europe/Lisbon" and len(feeder["plan"]) == 2
    assert feeder["upkeep"]["desiccant_interval_days"] == 20 and feeder["upkeep"]["desiccant_last_s"] == 1_766_100_000
    assert out["pets"] == [{"name": "Misty", "tag": "ABC123", "matched": False, "pet_id": None, "devices": [FEEDER]}]


def test_entity_continuity_is_computed_from_the_entities_we_really_publish():
    by_key = {e["key"]: e for e in migration.continuity(FOUNTAIN, "PLWF305")}
    assert by_key["pump"]["status"] == "kept" and by_key["light_schedule"]["status"] == "kept"
    assert by_key["rssi"]["status"] == "kept"
    renamed = by_key["intake_today"]
    assert renamed["status"] == "renamed" and renamed["ours"] == "water_today_ml"
    assert renamed["old_entity_id"] == f"sensor.petlibro_{FOUNTAIN.lower()}_intake_today"
    assert renamed["new_entity_id"] == f"sensor.petlibro_{FOUNTAIN.lower()}_water_today_ml"
    assert by_key["temperature"]["status"] == "none" and by_key["feed_now"]["status"] == "none", "a fountain has no feed"
    feeder = {e["key"]: e for e in migration.continuity(FEEDER, "PLAF301")}
    assert feeder["feed_now"]["status"] == "kept" and feeder["display_switch"]["status"] == "renamed"
    assert feeder["light"]["status"] == "none", "a One RFID has no indicator light"
    assert {e["key"]: e for e in migration.continuity("AF01ABC1234BD0001", "PLAF103")}["light"]["ours"] == "indicator_light"


def test_applying_writes_plans_and_upkeep_and_keeps_a_plan_already_here(tmp_path):
    export = migration.parse(_file())
    store = plans.PlanStore(str(tmp_path / "plans.json"))
    upkeep = maintenance.MaintenanceStore(tmp_path / "m.json")
    got = migration.apply(export, [FOUNTAIN, FEEDER, "ZZ"], tz=timezone.utc, today=TODAY, plan_store=store, upkeep=upkeep)
    assert got["ZZ"] == {"error": "not in the file"}
    assert "imported 2 meal(s)" in got[FEEDER]["plan"] and len(store.get(FEEDER)) == 2
    assert upkeep.filter_life_days(FOUNTAIN) == 21 and upkeep.cleaning_interval_days(FOUNTAIN) == 10
    assert upkeep.last_cleaned(FOUNTAIN) == 1_766_000_000
    assert upkeep.item_interval(FEEDER, "desiccant") == 20 and upkeep.item_last(FEEDER, "desiccant") == 1_766_100_000
    store.set(FEEDER, [plans.Meal("09:00", (0,), 1)])
    again = migration.apply(export, [FEEDER], tz=timezone.utc, today=TODAY, plan_store=store, upkeep=upkeep)
    assert again[FEEDER]["plan"] == "kept the plan already here" and store.get(FEEDER)[0].at == "09:00"
    migration.apply(export, [FEEDER], tz=timezone.utc, today=TODAY, plan_store=store, upkeep=upkeep, overwrite_plans=True)
    assert len(store.get(FEEDER)) == 2


async def test_the_api_reports_then_applies_and_refuses_anything_that_is_not_their_file(tmp_path):
    from tests.test_petlibro_runtime import client
    c, rt = await client(tmp_path)
    try:
        r = await c.post("/api/petlibro/migration", json=_file())
        got = await r.json()
        assert r.status == 200 and {d["serial"] for d in got["devices"]} == {FOUNTAIN, FEEDER} and "applied" not in got
        assert rt.plans.get(FEEDER) is None, "a report writes nothing"
        r = await c.post("/api/petlibro/migration", json={"file": _file(), "apply": [FEEDER]})
        got = await r.json()
        assert r.status == 200 and "imported" in got["applied"][FEEDER]["plan"] and rt.plans.get(FEEDER) is not None
        assert (await c.post("/api/petlibro/migration", json={"hello": 1})).status == 400
        assert (await c.post("/api/petlibro/migration", json={"file": _file(), "apply": "all"})).status == 400
    finally:
        await c.close()
    c2, _ = await client(tmp_path, with_runtime=False)
    try:
        assert (await c2.post("/api/petlibro/migration", json=_file())).status == 409
    finally:
        await c2.close()


class _Pets:
    def __init__(self, rows):
        self.rows = rows
        self.updates = []

    async def all(self):
        return self.rows

    async def update(self, pet_id, **fields):
        self.updates.append((pet_id, fields))
        for row in self.rows:
            if row["id"] == pet_id:
                row.update(fields)


def _rt(tmp_path, rows):
    from localpaw.manufacturers.petlibro.runtime import PetlibroRuntime
    rt = PetlibroRuntime(str(tmp_path), 0, True, "UTC")
    rt.attach_pets(_Pets(rows))
    return rt


async def test_a_pet_with_the_same_name_gets_the_tag_as_a_link_and_keeps_its_other_links(tmp_path):
    rows = [{"id": 7, "name": "misty", "links_json": json.dumps([{"manufacturer": "tuya", "ref": "x", "label": ""}])},
            {"id": 8, "name": "Other", "links_json": "[]"}]
    rt = _rt(tmp_path, rows)
    seen = await rt.migration(_file())
    assert seen["pets"][0]["matched"] is True and seen["pets"][0]["pet_id"] == 7 and rt.pet_registry.updates == []
    done = await rt.migration(_file(), [FEEDER], link_pets=True)
    assert done["linked"] == ["Misty"]
    links = json.loads(rows[0]["links_json"])
    assert {"manufacturer": "tuya", "ref": "x", "label": ""} in links
    assert {"manufacturer": "petlibro", "ref": "ABC123", "label": "From Petlibro Local"} in links
    assert rows[1]["links_json"] == "[]" and rt.pet_tags["ABC123"]["id"] == 7
    again = await rt.migration(_file(), [FEEDER], link_pets=True)
    assert again["linked"] == [] and len(rt.pet_registry.updates) == 1, "a tag already linked is not added twice"


async def test_no_pet_is_linked_unless_asked_and_none_is_created(tmp_path):
    rows = [{"id": 7, "name": "Misty", "links_json": "[]"}]
    rt = _rt(tmp_path, rows)
    assert (await rt.migration(_file(), [FEEDER]))["linked"] == [] and rt.pet_registry.updates == []
    unmatched = _rt(tmp_path, [{"id": 1, "name": "Someone else", "links_json": "[]"}])
    done = await unmatched.migration(_file(), [FEEDER], link_pets=True)
    assert done["linked"] == [] and done["pets"][0]["matched"] is False and unmatched.pet_registry.updates == []


async def test_the_api_links_pets_when_asked(tmp_path):
    from tests.test_petlibro_runtime import client
    c, rt = await client(tmp_path)
    rt.attach_pets(_Pets([{"id": 3, "name": "Misty", "links_json": "[]"}]))
    try:
        got = await (await c.post("/api/petlibro/migration", json={"file": _file(), "apply": [FEEDER], "link_pets": True})).json()
        assert got["linked"] == ["Misty"]
    finally:
        await c.close()
