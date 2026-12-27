"""Naming the tag at an RFID fountain's bowl, and what each pet drank (LPW-111): the pets are LocalPaw's own, linked by tag."""
import json
from datetime import timezone

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from localpaw.manufacturers.petlibro import drinks, ha as plha
from localpaw.manufacturers.petlibro.runtime import PetlibroRuntime
from localpaw.manufacturers.petlibro.service import DeviceState
from localpaw.web.api.petlibro import api_petlibro_pets

FOUNTAIN = "WF02ABC1234BD0001"
NOW = 1_800_000_000.0
DAY = 86400.0


class Registry:
    def __init__(self, pets):
        self.pets = pets

    async def all(self):
        return self.pets


def pet(pid, name, *links):
    return {"id": pid, "name": name, "links_json": json.dumps(list(links))}


def tag_link(tag, maker="petlibro"):
    return {"manufacturer": maker, "ref": tag, "label": ""}


def runtime(tmp_path):
    rt = PetlibroRuntime(str(tmp_path), 0, True, "UTC")
    rt.policy.open_enrolment(FOUNTAIN)
    rt.policy.authenticate(FOUNTAIN, "u", "p")
    return rt


def test_a_drink_keeps_its_tag_and_an_old_row_without_one_still_loads(tmp_path):
    path = tmp_path / "d.json"
    log = drinks.DrinkLog(path)
    assert log.record("S", 20, 4, NOW, "E200B") and log.record("S", 10, 2, NOW + 100)
    again = drinks.DrinkLog(path)
    assert again._drinks["S"] == [[NOW, 20.0, 4.0, "E200B"], [NOW + 100, 10.0, 2.0]]
    path.write_text(json.dumps({"S": [[NOW, 5, 1], [NOW + 20, 6, 1, "T"], [NOW + 40, 7, 1, ""], [NOW + 60, 8, 1, 5]]}))
    assert [r[:2] for r in drinks.DrinkLog(path)._drinks["S"]] == [[NOW, 5.0], [NOW + 20, 6.0]], "a bad tag drops the row"
    assert drinks.DrinkLog(path).figures("S", timezone.utc, NOW + 100)["drinks_today"] >= 1


def test_each_tags_drinks_are_counted_per_day_for_a_week(tmp_path):
    log = drinks.DrinkLog()
    log.record("S", 30, 5, NOW - 2 * DAY, "A")
    log.record("S", 40, 5, NOW - 60, "A")
    log.record("S", 25, 5, NOW - 30, "B")
    log.record("S", 12, 5, NOW - 5, None)
    got = log.by_tag("S", timezone.utc, NOW)
    assert sorted(got) == ["A", "B"], "a drink with no tag belongs to nobody"
    a = got["A"]
    assert (a["drinks_today"], a["water_today_ml"], a["last_drink_ml"]) == (1, 40.0, 40.0)
    assert [d["drinks"] for d in a["history"]] == [0, 0, 0, 0, 1, 0, 1] and len(a["history"]) == 7
    assert a["history"][4]["ml"] == 30.0 and a["history"][-1]["day"] == "2027-01-15"
    assert log.by_tag("nobody", timezone.utc, NOW) == {}


async def test_a_pet_owns_a_tag_through_a_petlibro_link_and_nothing_else_does(tmp_path):
    rt = runtime(tmp_path)
    rt.attach_pets(Registry([
        pet(1, "Miso", tag_link("E200B"), tag_link("E200Z")),
        pet(2, "Kiwi", tag_link("E200C", maker="tuya")),            # another manufacturer's link
        {"id": 3, "name": "Broken", "links_json": "{nope"},         # a damaged row
        {"id": 4, "name": None, "links_json": json.dumps([tag_link("E200D")])}]))
    await rt.refresh_pets()
    assert rt.pet_tags == {"E200B": {"id": 1, "name": "Miso"}, "E200Z": {"id": 1, "name": "Miso"},
                           "E200D": {"id": 4, "name": "Unnamed pet"}}


async def test_a_pets_fault_keeps_the_last_answer_and_never_raises(tmp_path):
    rt = runtime(tmp_path)
    rt.attach_pets(Registry([pet(1, "Miso", tag_link("E200B"))]))
    await rt.refresh_pets()

    class Broken:
        async def all(self):
            raise RuntimeError("database is locked")
    rt.pet_registry = Broken()
    await rt.refresh_pets()
    assert rt.pet_tags["E200B"]["name"] == "Miso"
    rt.pet_registry = None
    await rt.refresh_pets()                                          # no registry at all is fine


async def test_the_drinks_say_who_drank_and_the_last_drinker_reaches_home_assistant(tmp_path):
    rt = runtime(tmp_path)
    rt.attach_pets(Registry([pet(1, "Miso", tag_link("E200B"))]))
    await rt.refresh_pets()
    rt.service.devices[FOUNTAIN] = DeviceState(FOUNTAIN, "PLWF305", online=True, last_seen=NOW,
                                               readings={"water_grams": 1, "last_drink_tag": "E200B"})
    rt._drink(FOUNTAIN, {"fluctuatingWeight": 33, "fluctuatingSeconds": 9, "rfids": [{"rfid": "E200B", "count": 4}]})
    rt.drinks.record(FOUNTAIN, 18, 9, time_now() + 100, "E999")   # a repeat within 15 s of the last is not a new drink
    dev = next(d for d in rt.devices(now=time_now()) if d["serial"] == FOUNTAIN)
    assert dev["readings"]["last_drink_by"] == "Miso"
    assert plha.state_document(dev)["last_drink_by"] == "Miso"
    rt.service.devices[FOUNTAIN].readings["last_drink_tag"] = "E999"   # a tag no pet owns: no name, no guess
    dev = next(d for d in rt.devices(now=time_now()) if d["serial"] == FOUNTAIN)
    assert "last_drink_by" not in dev["readings"]
    report = rt.pets(now=time_now())
    assert [t["tag"] for t in report["fountains"][0]["tags"]] == ["E200B", "E999"]
    miso, stranger = report["fountains"][0]["tags"]
    assert miso["pet"] == {"id": 1, "name": "Miso"} and stranger["pet"] is None
    assert miso["drinks_today"] == 1 and miso["water_today_ml"] == 33.0


def time_now():
    import time
    return time.time()


async def test_the_api_lists_who_drank_and_answers_when_petlibro_is_off(tmp_path):
    rt = runtime(tmp_path)
    rt.drinks.record(FOUNTAIN, 21, 3, time_now(), "E200B")
    rt.pet_tags = {"E200B": {"id": 1, "name": "Miso"}}
    app = web.Application()
    app["petlibro"] = rt
    app.router.add_get("/api/petlibro/pets", api_petlibro_pets)
    async with TestClient(TestServer(app)) as c:
        body = await (await c.get("/api/petlibro/pets")).json()
        assert body["fountains"][0]["serial"] == FOUNTAIN
        assert body["fountains"][0]["tags"][0]["pet"]["name"] == "Miso"
    off = web.Application()
    off.router.add_get("/api/petlibro/pets", api_petlibro_pets)
    async with TestClient(TestServer(off)) as c:
        assert (await c.get("/api/petlibro/pets")).status == 200


def test_how_long_the_last_drink_took_is_kept_only_when_the_device_said(tmp_path):
    log = drinks.DrinkLog()
    log.record("S", 30, 7, NOW - 60, "A")
    assert log.figures("S", timezone.utc, NOW)["last_drink_s"] == 7.0
    assert log.by_tag("S", timezone.utc, NOW)["A"]["last_drink_s"] == 7.0
    log.record("S", 20, 0, NOW - 30, "A")
    assert "last_drink_s" not in log.figures("S", timezone.utc, NOW), "0 is 'not said', never an instant drink"
    assert log.by_tag("S", timezone.utc, NOW)["A"]["last_drink_s"] is None


def test_the_duration_is_a_home_assistant_sensor_with_a_unit():
    from localpaw.manufacturers.petlibro import ha as plha
    assert plha.entities_for("PLWF305")["last_drink_s"][2]["unit_of_measurement"] == "s"
    dev = {"serial": "S", "model": "PLWF305", "readings": {"water_grams": 1, "last_drink_s": 6.0}}
    assert plha.state_document(dev)["last_drink_s"] == 6.0
