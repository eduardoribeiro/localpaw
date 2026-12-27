"""A feeder's desiccant, bowl and housing upkeep (LPW-200)."""
import time

import pytest

from localpaw.manufacturers.petlibro import ha as plha
from localpaw.manufacturers.petlibro import maintenance
from localpaw.manufacturers.petlibro.runtime import PetlibroRuntime
from localpaw.manufacturers.petlibro.service import DeviceState

NOW = 1_800_000_000.0
DAY = 86400


def _store(tmp_path):
    return maintenance.MaintenanceStore(tmp_path / "m.json")


def test_defaults_and_nothing_counted_until_one_is_recorded(tmp_path):
    f = _store(tmp_path).feeder_figures("S", NOW)
    assert f == {"desiccant_interval_days": 14, "bowl_interval_days": 7, "housing_interval_days": 30, "food_interval_days": 14}


def test_days_round_up_and_due_starts_inside_the_warning_window(tmp_path):
    store = _store(tmp_path)
    store.mark_item("S", "desiccant", NOW - 10.5 * DAY)      # 3.5 days left: not yet inside 3
    f = store.feeder_figures("S", NOW)
    assert f["desiccant_days"] == 4 and f["desiccant_due"] is False
    store.mark_item("S", "desiccant", NOW - 11 * DAY)        # exactly 3 left: due
    assert store.feeder_figures("S", NOW)["desiccant_due"] is True
    store.mark_item("S", "desiccant", NOW - 20 * DAY)        # past it: 0 days, still due
    f = store.feeder_figures("S", NOW)
    assert f["desiccant_days"] == 0 and f["desiccant_due"] is True


def test_each_item_has_its_own_lead_and_the_lead_is_capped_at_half_the_interval(tmp_path):
    store = _store(tmp_path)
    store.mark_item("S", "bowl", NOW - 6 * DAY)               # 1 day left of 7: bowl warns at 1
    assert store.feeder_figures("S", NOW)["bowl_due"] is True
    store.mark_item("S", "bowl", NOW - 5 * DAY)               # 2 left
    assert store.feeder_figures("S", NOW)["bowl_due"] is False
    store.set_item_interval("S", "housing", 4)                # lead 3 capped to 2
    store.mark_item("S", "housing", NOW - 1.5 * DAY)          # 2.5 left
    assert store.feeder_figures("S", NOW)["housing_due"] is False
    store.mark_item("S", "housing", NOW - 2 * DAY)            # 2 left
    assert store.feeder_figures("S", NOW)["housing_due"] is True


def test_intervals_are_whole_days_1_to_365_and_survive_a_restart(tmp_path):
    store = _store(tmp_path)
    assert store.set_item_interval("S", "bowl", 10) == 10
    for bad in (0, 366, 1.5, "7", True, None):
        with pytest.raises(ValueError):
            store.set_item_interval("S", "bowl", bad)
    store.mark_item("S", "bowl", NOW)
    again = _store(tmp_path)
    assert again.item_interval("S", "bowl") == 10 and again.item_last("S", "bowl") == NOW


def _dev(readings, model="PLAF301"):
    return {"serial": "AF06X", "model": model, "readings": readings, "online": True, "rssi": None,
            "software": "", "hardware": ""}


def test_the_entities_are_announced_for_the_models_that_have_them_only():
    figures = {"desiccant_interval_days": 14, "bowl_interval_days": 7, "housing_interval_days": 30}
    doc = plha.state_document(_dev({"low_food": False, **figures}))
    assert {"mark_desiccant", "mark_bowl", "mark_housing"} <= set(doc)
    assert doc["desiccant_interval_days"] == 14
    assert not {"mark_desiccant"} & set(plha.state_document(_dev({"low_food": False}, model="PLAF109")))
    configs = {p["unique_id"]: p for _, p in plha.discovery(_dev({}), list(doc), "homeassistant")}
    assert configs["petlibro_AF06X_mark_desiccant"]["command_topic"].endswith("/cmd/mark_desiccant")
    assert configs["petlibro_AF06X_bowl_interval_days"]["command_topic"].endswith("/cmd/bowl_interval")
    assert "mark_cleaned" not in "".join(configs), "a feeder is not given the fountain's buttons"


def _runtime(tmp_path, model, serial):
    rt = PetlibroRuntime(str(tmp_path), 0, True, "UTC")
    rt.policy.open_enrolment(serial)
    rt.policy.authenticate(serial, "u", "p")
    rt.service.devices[serial] = DeviceState(serial, model, online=True, last_seen=time.time())
    return rt


async def test_the_runtime_marks_and_sets_for_an_upkeep_feeder_and_refuses_the_others(tmp_path):
    serial = "AF06000000000001"
    rt = _runtime(tmp_path, "PLAF301", serial)
    assert (await rt.command(serial, "mark_desiccant", True))["state"] == "applied"
    assert (await rt.command(serial, "bowl_interval", 3))["state"] == "applied"
    assert (await rt.command(serial, "bowl_interval", 999))["state"] == "rejected"
    readings = rt.devices()[0]["readings"]
    assert readings["desiccant_days"] == 14 and readings["bowl_interval_days"] == 3

    polar = "AF05000000000001"
    rt2 = _runtime(tmp_path, "PLAF109", polar)
    assert (await rt2.command(polar, "mark_desiccant", True))["state"] == "rejected"
    assert "desiccant_interval_days" not in [d for d in rt2.devices() if d["serial"] == polar][0]["readings"]
