"""Feeder alerts that need no new hardware reading: food refill due, backup battery low, door jammed (LPW-105).

All three follow Petlibro Local (MIT): the refill reminder is a calendar backup for the hopper sensor, the battery
level is the feeder's own `electricQuantity`, and a jam is an `ERROR_EVENT` with `errorCode` 2032 (one capture, issue #7).
"""
import json
from datetime import timezone

from localpaw.manufacturers.petlibro import conditions, feeder, maintenance, migration, protocol
from localpaw.manufacturers.petlibro import ha as plha
from localpaw.manufacturers.petlibro.maintenance import MaintenanceStore
from localpaw.manufacturers.petlibro.service import Service

ONE_RFID = "AF06ABC1234BD0001"
DAY = 86400.0
NOW = 1_800_000_000.0


# ---- food refill due ---------------------------------------------------------------------------------------

def test_the_food_refill_is_a_fourth_upkeep_item_due_the_day_its_interval_is_up(tmp_path):
    store = MaintenanceStore(str(tmp_path / "m.json"))
    assert store.feeder_figures("S", NOW)["food_interval_days"] == 14, "Petlibro Local's default"
    store.mark_item("S", "food", NOW - 10 * DAY)
    got = store.feeder_figures("S", NOW)
    assert got["food_days"] == 4 and got["food_due"] is False, "no early warning: nothing is due while days remain"
    store.mark_item("S", "food", NOW - 14 * DAY)
    assert store.feeder_figures("S", NOW)["food_due"] is True
    store.set_item_interval("S", "food", 7)
    store.mark_item("S", "food", NOW - 3 * DAY)
    assert store.feeder_figures("S", NOW)["food_due"] is False
    assert "mark_food" in maintenance.LOCAL_CONTROLS and "food_interval" in maintenance.LOCAL_CONTROLS


def test_home_assistant_gets_the_refill_entities_with_their_own_names():
    dev = {"serial": ONE_RFID, "model": "PLAF301",
           "readings": {"battery_percent": 80, "food_days": 3, "food_due": False, "food_interval_days": 14}}
    doc = plha.state_document(dev)
    assert doc["food_days"] == 3 and doc["mark_food"] == "ready"
    names = {key: plha.entities_for("PLAF301")[key][1] for key in ("food_days", "food_due", "mark_food", "food_interval_days")}
    assert names == {"food_days": "Food refill days remaining", "food_due": "Food refill due",
                     "mark_food": "Food tank filled", "food_interval_days": "Food refill interval"}


# ---- backup battery low ------------------------------------------------------------------------------------

def test_the_backup_battery_is_low_at_or_under_twenty_percent_and_zero_is_unknown():
    assert feeder.derive({"battery_percent": 20})["battery_low"] is True
    assert feeder.derive({"battery_percent": 21})["battery_low"] is False
    assert feeder.derive({"battery_percent": 0})["battery_low"] is False, "0 is how an unread battery looks"
    assert "battery_low" not in feeder.derive({}), "a feeder that reports no battery has no such reading"
    assert "battery_low" not in feeder.derive({"battery_percent": True})


# ---- door jammed -------------------------------------------------------------------------------------------

def test_only_error_2032_is_a_jam_and_a_closed_door_ends_it():
    assert feeder.decode_error_event({"errorCode": 2032}) == {"door_jammed": True}
    for code in (2048, 0, None, "2032x", True):
        assert feeder.decode_error_event({"errorCode": code}) == {}, "another code says nothing about the door"
    assert feeder.decode_door_event({"barnDoorState": True}) == {"door_open": True}
    assert feeder.decode_door_event({"barnDoorState": False}) == {"door_open": False, "door_jammed": False}
    assert feeder.decode_door_event({"barnDoorState": "open"}) == {} and feeder.decode_door_event({}) == {}
    assert feeder.decode_attributes({"barnDoorState": False})["door_jammed"] is False
    assert "door_jammed" not in feeder.decode_attributes({"barnDoorState": True})


def test_a_feeder_with_a_lid_reports_not_jammed_from_its_first_report():
    assert feeder.derive({"door_open": False})["door_jammed"] is False
    assert "door_jammed" not in feeder.derive({}), "a feeder with no lid never has the reading"
    assert "door_jammed" not in feeder.derive({"door_open": True, "door_jammed": True})


async def test_a_jam_is_read_from_the_event_and_cleared_when_the_lid_closes():
    svc = Service(timezone.utc, clock=lambda: NOW)
    topic = protocol.topic("PLAF301", ONE_RFID, "event", "post")
    await svc.handle(topic, json.dumps({"cmd": "WAREHOUSE_DOOR_EVENT", "barnDoorState": True}))
    assert svc.devices[ONE_RFID].readings["door_jammed"] is False
    await svc.handle(topic, json.dumps({"cmd": "ERROR_EVENT", "errorCode": 2032}))
    assert svc.devices[ONE_RFID].readings["door_jammed"] is True
    await svc.handle(topic, json.dumps({"cmd": "ERROR_EVENT", "errorCode": 2048}))
    assert svc.devices[ONE_RFID].readings["door_jammed"] is True, "an unrelated code changes nothing"
    await svc.handle(topic, json.dumps({"cmd": "WAREHOUSE_DOOR_EVENT", "barnDoorState": False}))
    assert svc.devices[ONE_RFID].readings["door_jammed"] is False and svc.devices[ONE_RFID].readings["door_open"] is False


def test_home_assistant_announces_the_two_binary_sensors_only_once_reported():
    dev = {"serial": ONE_RFID, "model": "PLAF301",
           "readings": {"battery_percent": 15, "battery_low": True, "door_open": False, "door_jammed": False}}
    doc = plha.state_document(dev)
    assert doc["battery_low"] is True and doc["door_jammed"] is False
    table = plha.entities_for("PLAF301")
    assert table["battery_low"][0:2] == ("binary_sensor", "Backup battery low")
    assert table["door_jammed"][0:2] == ("binary_sensor", "Food door jammed")
    assert "door_jammed" not in plha.state_document({"serial": ONE_RFID, "model": "PLAF301", "readings": {"battery_percent": 80}})


# ---- the notification conditions --------------------------------------------------------------------------

def test_each_alert_is_a_condition_reported_both_ways_and_absent_when_unknown():
    dev = {"serial": ONE_RFID, "model": "PLAF301", "enrolled": True,
           "readings": {"food_due": True, "battery_low": False, "door_jammed": True, "on_battery": True}}
    got = {c.kind: c for c in conditions.conditions(dev)}
    assert got["food_refill_due"].active and got["door_jammed"].active and got["on_battery"].active
    assert got["battery_low"].active is False, "cleared is reported, so the layer can tell it from never seen"
    assert got["door_jammed"].severity.name == "PROBLEM"
    assert not {"low_food", "door_open"} & set(got), "a reading that is absent yields nothing"


# ---- the migration -----------------------------------------------------------------------------------------

def test_petlibro_locals_refill_dates_are_carried_and_the_battery_threshold_is_not():
    assert "food_refill_interval_days" not in migration.NOT_CARRIED and "last_food_refill_ts" not in migration.NOT_CARRIED
    assert migration._ITEMS["food"] == ("food_refill_interval_days", "last_food_refill_ts")
    assert "battery_low_pct" in migration.NOT_CARRIED, "ours is fixed at 20 for now"
