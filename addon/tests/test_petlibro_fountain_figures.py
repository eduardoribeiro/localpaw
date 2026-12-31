"""A fountain's owner figures: the empty container weight, the low-water level and the smallest drink (LPW-228).

Kept here and never sent; every default is what it was before, so nothing changes until an owner sets one."""
import json
from datetime import date, timezone

import pytest

from localpaw.manufacturers.petlibro import device_settings, dockstream, drinks, maintenance, migration, plans
from localpaw.manufacturers.petlibro import ha as plha
from localpaw.manufacturers.petlibro.service import DeviceState, Service

FOUNTAIN = "WF03ABC1234BD0001"
CORDLESS = "WF04ABC1234BD0001"


def test_nothing_changes_until_an_owner_sets_a_figure():
    plain = {"water_grams": 1000, "low_water_below_g": 1100, "_model": "PLWF106"}
    assert dockstream.low_water(plain) is True and dockstream.water_ml(plain) is None
    small = {"water_grams": 700, "low_water_below_g": 500, "_model": "PLWF105"}  # 700 - 600 = 100 < 500, as before
    assert dockstream.low_water(small) is True


def test_a_measured_empty_weight_gives_the_water_and_replaces_the_default_for_the_small_dockstream():
    r = {"water_grams": 1616, "low_water_below_g": 500, "_model": "PLWF105", "_settings": {"empty_weight_grams": 599}}
    assert dockstream.water_ml(r) == 1017
    # the device's level (500) is water alone on this model, so its own container's weight comes off the scale first
    assert dockstream.low_water({**r, "water_grams": 1200}) is False   # 601 of water
    assert dockstream.low_water({**r, "water_grams": 1050}) is True    # 451 of water


def test_the_owners_low_water_level_is_grams_of_water_alone():
    mine = {"water_grams": 1300, "_model": "PLWF106", "low_water_below_g": 1100, "_settings": {"low_water_grams": 800}}
    assert dockstream.low_water(mine) is True        # 1300 - 600 = 700 < 800, though the device's own level says fine
    assert dockstream.low_water({**mine, "water_grams": 1500}) is False  # 900 of water
    cordless = {"water_grams": 500, "_model": "PLWF116", "_settings": {"low_water_grams": 800}}
    assert dockstream.low_water(cordless) is True    # nothing taken off a model nobody measured
    both = {**cordless, "water_grams": 1500, "_settings": {"low_water_grams": 800, "empty_weight_grams": 700}}
    assert dockstream.low_water(both) is False and dockstream.water_ml(both) == 800


def test_the_figures_are_checked_and_zero_clears_them(tmp_path):
    store = device_settings.DeviceSettings(tmp_path / "d.json")
    assert store.update(FOUNTAIN, {"empty_weight_grams": 599, "low_water_grams": "700", "min_drink_grams": 2}) == {
        "empty_weight_grams": 599.0, "low_water_grams": 700.0, "min_drink_grams": 2.0}
    for bad in ({"empty_weight_grams": 5000}, {"min_drink_grams": 500}, {"low_water_grams": "lots"},
                {"low_water_grams": True}, {"empty_weight_grams": -3}):
        with pytest.raises(device_settings.SettingsError):
            store.update(FOUNTAIN, bad)
    assert store.get(FOUNTAIN)["empty_weight_grams"] == 599.0, "a refused write changes nothing"
    store.update(FOUNTAIN, {"empty_weight_grams": 0, "low_water_grams": None})
    assert set(store.get(FOUNTAIN)) == {"min_drink_grams"}
    assert device_settings.DeviceSettings(tmp_path / "d.json").get(FOUNTAIN) == {"min_drink_grams": 2.0}


def test_a_small_sip_counts_only_above_the_owners_smallest_drink():
    log = drinks.DrinkLog()
    assert log.record(FOUNTAIN, 3, 4, 1000.0) is False                       # under the default 5 g
    assert log.record(FOUNTAIN, 3, 4, 1000.0, min_grams=2) is True           # a kitten's sip, with a lower floor
    assert log.record(FOUNTAIN, 8, 4, 2000.0, min_grams=10) is False         # a higher floor drops it
    assert log.record(FOUNTAIN, 8, 4, 3000.0, min_grams=None) is True


async def test_changing_a_figure_reworks_the_readings_at_once_and_clearing_it_removes_the_water():
    store = device_settings.DeviceSettings()
    svc = Service(timezone.utc)
    svc.settings_of = store.get
    st = svc.devices[FOUNTAIN] = DeviceState(serial=FOUNTAIN, model="PLWF106")
    st.readings.update({"water_grams": 1700, "low_water_below_g": 1100})
    svc.rederive(FOUNTAIN)
    assert "water_ml" not in st.readings and st.readings["low_water"] is False
    store.update(FOUNTAIN, {"empty_weight_grams": 620})
    svc.rederive(FOUNTAIN)
    assert st.readings["water_ml"] == 1080
    store.update(FOUNTAIN, {"empty_weight_grams": 0})
    svc.rederive(FOUNTAIN)
    assert "water_ml" not in st.readings
    assert svc.rederive("nobody") is False


def test_home_assistant_has_three_number_entities_that_show_zero_for_the_default_and_parse_whole_grams():
    dev = {"serial": FOUNTAIN, "model": "PLWF106", "readings": {"water_grams": 1000},
           "settings": {"empty_weight_grams": 599.0}}
    state = plha.state_document(dev)
    assert state["empty_weight_grams"] == 599.0 and state["low_water_grams"] == 0 and state["min_drink_grams"] == 0
    keys = {e["key"]: e for e in plha.panel_entities(dev)}
    for key in ("empty_weight_grams", "low_water_grams", "min_drink_grams"):
        assert keys[key]["component"] == "number" and keys[key]["writable"]
    assert plha.parse_control("empty_weight", "599") == 599 and plha.parse_control("empty_weight", "0") == 0
    assert plha.parse_control("empty_weight", "2000") is None and plha.parse_control("min_drink", "x") is None
    assert plha.control_for("low_water_grams") == "low_water_level"


def test_importing_from_petlibro_local_carries_the_three_figures_and_skips_one_out_of_range(tmp_path):
    raw = json.dumps({"devices": {FOUNTAIN: {"name": "Water", "device_type": "dockstream_rfid", "low_water_grams": 700,
                                             "empty_weight_grams": 599, "min_drink_grams": 9999}}})
    export = migration.parse(raw)
    assert "low_water_grams" not in migration.NOT_CARRIED
    store = device_settings.DeviceSettings(tmp_path / "d.json")
    got = migration.apply(export, [FOUNTAIN], tz=timezone.utc, today=date(2026, 12, 24),
                          plan_store=plans.PlanStore(str(tmp_path / "p.json")),
                          upkeep=maintenance.MaintenanceStore(tmp_path / "m.json"), settings=store)
    assert store.get(FOUNTAIN) == {"low_water_grams": 700.0, "empty_weight_grams": 599.0}
    assert got[FOUNTAIN]["skipped"] == ["min_drink_grams"]


# ---- the RFID fountain's container (LPW-239, Petlibro Local v2026.12.7, issue #54) ---------------------------------------
def test_the_rfid_fountain_takes_its_measured_container_off_the_scale_by_default():
    r = {"water_grams": 711, "_model": "PLWF305"}
    assert dockstream.empty_weight(r) == 711
    assert dockstream.water_ml(r) == 0                       # an empty container on the scale is no water
    assert dockstream.water_ml({**r, "water_grams": 1711}) == 1000
    assert dockstream.water_ml({"water_grams": 0, "_model": "PLWF305"}) == 0   # container off


def test_with_the_container_on_and_empty_the_default_low_water_level_can_now_trip():
    empty = {"water_grams": 711, "_model": "PLWF305"}
    assert dockstream.low_water(empty) is True               # before: 711 > 500, so it could never go off
    assert dockstream.low_water({**empty, "water_grams": 1311}) is False       # 600 left
    assert dockstream.low_water({**empty, "water_grams": 1100}) is True        # 389 left


def test_the_owners_own_figures_still_win_for_the_rfid_fountain():
    own = {"water_grams": 1500, "_model": "PLWF305", "_settings": {"empty_weight_grams": 700, "low_water_grams": 900}}
    assert dockstream.empty_weight(own) == 700 and dockstream.water_ml(own) == 800
    assert dockstream.low_water(own) is True                 # 800 < 900


def test_no_other_model_changes():
    cordless = {"water_grams": 711, "_model": "PLWF116"}
    assert dockstream.empty_weight(cordless) == 0 and dockstream.water_ml(cordless) is None
    assert dockstream.low_water(cordless) is None            # still unknown, not a guess
    assert dockstream.empty_weight({"_model": "PLWF106"}) == 600 and dockstream.empty_weight({"_model": "PLWF105"}) == 600
