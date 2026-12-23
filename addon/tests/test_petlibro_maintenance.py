"""A fountain's filter and cleaning upkeep (LPW-102)."""
import json
import time

from localpaw.manufacturers.petlibro import dockstream, maintenance, protocol
from localpaw.manufacturers.petlibro import ha as plha
from localpaw.manufacturers.petlibro.runtime import PetlibroRuntime

SERIAL = "WF04010302AB61323F2F"
NOW = 1_800_000_000.0


def test_days_are_rounded_up_never_negative_and_unknown_without_a_date():
    assert maintenance.days_left(NOW + 86400 * 2 + 1, NOW) == 3
    assert maintenance.days_left(NOW + 86400 * 3, NOW) == 3
    assert maintenance.days_left(NOW - 5 * 86400, NOW) == 0
    assert maintenance.days_left(None, NOW) is None and maintenance.days_left(True, NOW) is None


def test_figures_have_the_settings_always_and_the_days_only_with_a_date(tmp_path):
    store = maintenance.MaintenanceStore(tmp_path / "m.json")
    assert store.figures(SERIAL, None, NOW) == {"filter_life_days": 30, "cleaning_interval_days": 30}
    f = store.figures(SERIAL, int((NOW + 2 * 86400) * 1000), NOW)
    assert f["filter_days"] == 2 and f["filter_due_soon"] is True
    assert store.figures(SERIAL, int((NOW + 20 * 86400) * 1000), NOW)["filter_due_soon"] is False
    store.mark_cleaned(SERIAL, NOW - 10 * 86400)
    f = store.figures(SERIAL, None, NOW)
    assert f["cleaning_days"] == 20 and f["cleaning_overdue"] is False
    store.set_cleaning_interval(SERIAL, 7)
    f = store.figures(SERIAL, None, NOW)
    assert f["cleaning_days"] == 0 and f["cleaning_overdue"] is True


def test_settings_are_whole_days_from_one_to_365_and_survive_a_restart(tmp_path):
    store = maintenance.MaintenanceStore(tmp_path / "m.json")
    assert store.set_filter_life(SERIAL, 60) == 60
    for bad in (0, 366, 1.5, "7", True, None):
        try:
            store.set_filter_life(SERIAL, bad)
        except ValueError:
            continue
        raise AssertionError(f"{bad!r} was accepted")
    store.mark_cleaned(SERIAL, NOW)
    again = maintenance.MaintenanceStore(tmp_path / "m.json")
    assert again.filter_life_days(SERIAL) == 60 and again.last_cleaned(SERIAL) == NOW
    (tmp_path / "bad.json").write_text("{nope")
    assert maintenance.MaintenanceStore(tmp_path / "bad.json").filter_life_days(SERIAL) == 30


def test_the_filter_write_carries_the_date_and_refuses_anything_else():
    got = json.loads(dockstream.set_filter_due(1_800_000_000_000, "m1", {}))
    assert got["cmd"] == "ATTR_SET_SERVICE" and got["filterNextReplacementTimestamp"] == 1_800_000_000_000
    for bad in (0, -5, "x", True, 1.5, None):
        try:
            dockstream.set_filter_due(bad, "m", {})
        except protocol.Refused:
            continue
        raise AssertionError(f"{bad!r} was accepted")


def test_home_assistant_payloads_for_the_local_controls():
    assert maintenance.LOCAL_CONTROLS["mark_cleaned"]("PRESS") is True
    assert maintenance.LOCAL_CONTROLS["mark_cleaned"]("press ") is True
    assert maintenance.LOCAL_CONTROLS["reset_filter"]("ON") is None
    assert maintenance.LOCAL_CONTROLS["filter_life"]("45") == 45 and maintenance.LOCAL_CONTROLS["filter_life"]("4.5") is None
    assert maintenance.LOCAL_CONTROLS["cleaning_interval"]("x") is None


def _dev(readings):
    return {"serial": SERIAL, "model": "PLWF116", "enrolled": True, "online": True, "rssi": None, "readings": readings}


def test_entities_buttons_are_stateless_and_numbers_are_writable():
    doc = plha.state_document(_dev({"water_grams": 1, "filter_life_days": 30, "cleaning_interval_days": 30}))
    assert {"mark_cleaned", "reset_filter", "filter_life_days"} <= set(doc)
    assert not {"mark_cleaned", "reset_filter"} & set(plha.state_document(_dev({})))
    configs = {p["unique_id"]: p for _, p in plha.discovery(
        _dev({}), ["mark_cleaned", "reset_filter", "filter_life_days", "cleaning_overdue"], "homeassistant")}
    button = configs[f"petlibro_{SERIAL}_mark_cleaned"]
    assert button["command_topic"] == f"localpaw/petlibro/{SERIAL}/cmd/mark_cleaned" and button["payload_press"] == "PRESS"
    assert "state_topic" not in button and "value_template" not in button
    number = configs[f"petlibro_{SERIAL}_filter_life_days"]
    assert number["command_topic"].endswith("/cmd/filter_life") and number["min"] == 1 and number["max"] == 365
    assert configs[f"petlibro_{SERIAL}_cleaning_overdue"]["device_class"] == "problem"


def _runtime(tmp_path, model="PLWF106", serial="WF01ABC1234BD0001"):
    from localpaw.manufacturers.petlibro.service import DeviceState
    rt = PetlibroRuntime(str(tmp_path), 0, True, "UTC")
    rt.policy.open_enrolment(serial)
    rt.policy.authenticate(serial, "u", "p")
    rt.service.devices[serial] = DeviceState(serial, model, online=True, last_seen=time.time())
    return rt, serial


async def test_the_runtime_applies_local_controls_and_rejects_a_bad_value(tmp_path):
    rt, serial = _runtime(tmp_path)
    out = await rt.command(serial, "filter_life", 45)
    assert out["state"] == "applied" and rt.maintenance.filter_life_days(serial) == 45
    assert (await rt.command(serial, "filter_life", 999))["state"] == "rejected"
    assert rt.maintenance.filter_life_days(serial) == 45, "a refused value changes nothing"
    assert (await rt.command(serial, "mark_cleaned", True))["state"] == "applied"
    readings = rt.devices()[0]["readings"]
    assert readings["cleaning_days"] == 30 and readings["cleaning_overdue"] is False
    assert readings["filter_life_days"] == 45


async def test_resetting_the_filter_writes_now_plus_its_life_to_the_device(tmp_path):
    rt, serial = _runtime(tmp_path)
    rt.maintenance.set_filter_life(serial, 10)
    sent = []

    async def publish(topic, body):
        sent.append(json.loads(body))
    rt.service.attach_publisher(publish)
    out = await rt.command(serial, "reset_filter", True)
    assert out["state"] == "sent" and len(sent) == 1
    due = sent[0]["filterNextReplacementTimestamp"]
    assert abs(due / 1000 - (time.time() + 10 * 86400)) < 5
    # A firmware that never reports it back must not leave the date blank.
    assert rt.devices()[0]["readings"]["filter_days"] == 10


async def test_a_feeder_has_no_upkeep_and_a_silent_fountain_cannot_be_reset(tmp_path):
    feeder, fserial = _runtime(tmp_path, "PLAF301", "AF01ABC1234BD0001")
    assert (await feeder.command(fserial, "mark_cleaned", True))["state"] == "rejected"
    fountain, serial = _runtime(tmp_path)
    out = await fountain.command(serial, "reset_filter", True)  # no broker connection in this test
    assert out["state"] == "rejected"
