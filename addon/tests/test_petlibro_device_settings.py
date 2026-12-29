"""A Petlibro device's name, room, colour and calibrated portion (LPW-114; display only, ADR-0017)."""
import json

import pytest

from localpaw.manufacturers.petlibro import cards
from localpaw.manufacturers.petlibro import ha as plha
from localpaw.manufacturers.petlibro.device_settings import DeviceSettings, SettingsError

FEEDER = "AF06ABC1234BD0001"


def test_settings_are_validated_stored_and_cleared(tmp_path):
    path = tmp_path / "d.json"
    store = DeviceSettings(path)
    got = store.update(FEEDER, {"name": "  Kitchen   feeder ", "room": "Kitchen", "variant": "white", "grams_per_portion": "9.5"})
    assert got == {"name": "Kitchen feeder", "room": "Kitchen", "variant": "white", "grams_per_portion": 9.5}
    assert DeviceSettings(path).get(FEEDER) == got, "kept across a restart"
    assert store.update(FEEDER, {"room": None, "grams_per_portion": ""}) == {"name": "Kitchen feeder", "variant": "white"}
    store.update(FEEDER, {"name": "", "variant": None})
    assert store.get(FEEDER) == {} and json.loads(path.read_text()) == {}


@pytest.mark.parametrize("bad", [{"grams_per_portion": 0}, {"grams_per_portion": 251}, {"grams_per_portion": "ten"},
                                 {"grams_per_portion": True}, {"variant": "White Gold"}, {"variant": 5},
                                 {"name": "x" * 61}, {"name": 7}, {"colour": "red"}])
def test_a_bad_value_is_refused_and_nothing_is_written(tmp_path, bad):
    store = DeviceSettings(tmp_path / "d.json")
    store.update(FEEDER, {"name": "Kept"})
    with pytest.raises(SettingsError):
        store.update(FEEDER, {"room": "Hall", **bad})
    assert store.get(FEEDER) == {"name": "Kept"}


def test_a_damaged_file_starts_empty(tmp_path):
    path = tmp_path / "d.json"
    path.write_text("not json")
    assert DeviceSettings(path).get(FEEDER) == {}


def test_a_feed_is_portions_until_the_owner_calibrates_it():
    assert cards.amount(2, None) == {"portions": 2}, "no built-in grams per portion"
    assert cards.amount(2, 9.5) == {"portions": 2, "grams": 19.0, "grams_source": "calibrated by you"}
    assert cards.amount(None, 9.5) is None and cards.amount(True, 9.5) is None


def test_the_photo_is_the_chosen_colour_only_when_that_photo_exists(tmp_path):
    for name in ("plaf301.png", "plaf301-white.png", "plaf301-black.png", "plwf116-blue.png"):
        (tmp_path / name).write_bytes(b"x")
    assert cards.image_variants("PLAF301", tmp_path) == ["black", "white"]
    assert cards.image_for("PLAF301", "white", tmp_path) == "plaf301-white"
    assert cards.image_for("PLAF301", "pink", tmp_path) == "plaf301"
    assert cards.image_for("PLAF301", None, tmp_path) == "plaf301"
    assert cards.image_variants("PLAF301", tmp_path / "missing") == []


def _dev(settings, readings=None):
    return {"serial": FEEDER, "model": "PLAF301", "online": True, "last_seen": 1.0, "rssi": None, "software": "",
            "hardware": "", "enrolled": True, "readings": readings or {"last_feed_portions": 3, "feed_portions": 1},
            "settings": settings}


def test_the_card_carries_the_name_room_amounts_and_the_photo():
    plain = cards.card(_dev({}))
    assert plain["name"] == "One RFID feeder" and plain["image"] == "plaf301" and plain["room"] == ""
    assert plain["petlibro"]["last_feed"] == {"portions": 3}
    mine = cards.card(_dev({"name": "Kitchen feeder", "room": "Kitchen", "grams_per_portion": 10}))
    assert mine["name"] == "Kitchen feeder" and mine["room"] == "Kitchen"
    assert mine["petlibro"]["last_feed"]["grams"] == 30.0 and mine["petlibro"]["feed_portions"]["grams"] == 10.0


def test_home_assistant_gets_the_name_and_the_room():
    keys = [k for k in plha.entities_for("PLAF301") if k in plha.state_document(_dev({}))]
    plain = plha.discovery(_dev({}), keys, "homeassistant")[0][1]["device"]
    assert plain["name"] == "Petlibro PLAF301" and "suggested_area" not in plain
    named = plha.discovery(_dev({"name": "Kitchen feeder", "room": "Kitchen"}), keys, "homeassistant")[0][1]["device"]
    assert (named["name"], named["suggested_area"]) == ("Kitchen feeder", "Kitchen")


async def test_a_rename_announces_the_entities_again_and_nothing_else_does():
    published = []

    class Pub:
        connected = True

        async def publish_raw(self, topic, payload, retain=False):
            published.append(topic)
            return True
    ha = plha.PetlibroHA(Pub())
    await ha.sync([_dev({})])
    first = len(published)
    await ha.sync([_dev({})])
    assert len(published) == first
    await ha.sync([_dev({"name": "Kitchen feeder"})])
    assert any(t.endswith("/config") for t in published[first:])


async def test_the_api_reads_and_changes_a_device_and_refuses_a_stranger(tmp_path):
    from tests.test_petlibro_runtime import SERIAL, client
    c, rt = await client(tmp_path)
    try:
        rt.policy.open_enrolment(SERIAL)
        rt.policy.authenticate(SERIAL, "u", "p")
        got = await (await c.get(f"/api/petlibro/device?serial={SERIAL}")).json()
        assert got["settings"] == {} and got["variants"] == []
        r = await c.put("/api/petlibro/device", json={"serial": SERIAL, "name": "Water", "grams_per_portion": 9})
        assert r.status == 200 and (await r.json())["settings"] == {"name": "Water", "grams_per_portion": 9.0}
        assert rt.devices()[0]["settings"]["name"] == "Water"
        assert (await c.put("/api/petlibro/device", json={"serial": SERIAL, "grams_per_portion": 0})).status == 400
        assert (await c.put("/api/petlibro/device", json={"serial": "AF06OTHER", "name": "x"})).status == 400
        assert (await c.get("/api/petlibro/device?serial=AF06OTHER")).status == 400
        rt.forget(SERIAL)
        assert rt.device_settings.get(SERIAL) == {}, "forgetting a device forgets its settings"
    finally:
        await c.close()


def test_an_alert_names_the_device_by_the_name_the_owner_gave_it():
    from localpaw.manufacturers.petlibro import conditions
    named = conditions.conditions({**_dev({"name": "Kitchen feeder"}, {"low_food": True})})
    assert named and named[0].title.startswith("Kitchen feeder:")
    assert conditions.conditions(_dev({}, {"low_food": True}))[0].title.startswith("PLAF301 ")


def test_the_clock_threshold_is_five_to_three_hundred_whole_seconds_and_zero_clears_it(tmp_path):
    store = DeviceSettings(tmp_path / "d.json")
    assert store.update("AF06X", {"clock_threshold_secs": "20"}) == {"clock_threshold_secs": 20}
    for bad in (4, 301, 12.5, "soon", True):
        with pytest.raises(SettingsError):
            store.update("AF06X", {"clock_threshold_secs": bad})
    assert store.get("AF06X") == {"clock_threshold_secs": 20}, "a refused write changes nothing"
    assert store.update("AF06X", {"clock_threshold_secs": 0}) == {}
