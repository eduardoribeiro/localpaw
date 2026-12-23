"""What a feeder reports (LPW-196): food, door, battery, power source and how the last feed went."""
import json
from datetime import timezone

from localpaw.manufacturers.petlibro import feeder, protocol
from localpaw.manufacturers.petlibro import ha as plha
from localpaw.manufacturers.petlibro.service import Service

ONE_RFID = "AF06ABC1234BD0001"
CAMERA = "AF03ABC1234BD0002"


def test_the_report_gives_food_door_battery_and_the_raw_power_type_and_junk_gives_nothing():
    got = feeder.decode_attributes({"surplusGrain": False, "barnDoorState": True, "electricQuantity": 80,
                                    "powerType": 3, "volume": 40, "wifiSsid": "x"})
    assert got == {"food_present": False, "door_open": True, "battery_percent": 80, "power_type": 3, "volume": 40}
    assert feeder.decode_attributes({}) == {}, "absence is not a value"
    assert feeder.decode_attributes({"surplusGrain": 1, "barnDoorState": "yes", "electricQuantity": 300,
                                     "powerType": True}) == {}


def test_low_food_follows_the_hopper_sensor_and_stays_unknown_without_it():
    assert feeder.derive({"food_present": False}) == {"low_food": True}
    assert feeder.derive({"food_present": True}) == {"low_food": False}
    assert feeder.derive({}) == {}


def test_the_power_source_is_read_only_for_the_models_that_confirmed_it():
    on_battery = feeder.derive({"power_type": 2, "_model": "PLAF301"})
    assert on_battery == {"on_battery": True, "on_ac_power": False}
    assert feeder.derive({"power_type": 3, "_model": "PLAF103"}) == {"on_battery": False, "on_ac_power": True}
    assert feeder.derive({"power_type": 1, "_model": "PLAF103"})["on_ac_power"] is True, "no batteries fitted"
    for model in ("PLAF203", "PLAF108", "PLAF109", None):
        assert feeder.derive({"power_type": 2, "_model": model}) == {}


def test_a_dispense_is_ok_short_failed_or_busy():
    ok = feeder.decode_grain_output({"finished": True, "actualGrainNum": 2, "expectGrainNum": 2, "type": 1})
    assert ok["last_feed_result"] == "OK" and ok["feed_completed"] is True and ok["last_feed_requested"] == 2
    short = feeder.decode_grain_output({"finished": True, "actualGrainNum": 1, "expectGrainNum": 3})
    assert short["last_feed_result"] == "Short" and short["feed_completed"] is True
    failed = feeder.decode_grain_output({"finished": True, "actualGrainNum": 0, "expectGrainNum": 2, "errorCode": 8})
    assert failed["last_feed_result"] == "Failed" and failed["last_feed_error"] == 8 and not failed["feed_completed"]
    busy = feeder.decode_grain_output({"finished": True, "actualGrainNum": 0, "expectGrainNum": 1, "errorCode": 2002})
    assert busy["last_feed_result"] == "Busy"
    assert feeder.decode_grain_output({"finished": True, "actualGrainNum": 2})["last_feed_result"] == "OK"


async def test_a_pushed_power_type_is_trusted_but_the_reply_to_our_own_request_is_not():
    svc = Service(timezone.utc)
    topic = protocol.topic("PLAF301", ONE_RFID, "event", "post")
    await svc.handle(topic, json.dumps({"cmd": "ATTR_GET_SERVICE", "powerType": 3, "surplusGrain": True}).encode())
    r = svc.devices[ONE_RFID].readings
    assert r["food_present"] is True and "on_ac_power" not in r and "power_type" not in r
    await svc.handle(topic, json.dumps({"cmd": "ATTR_PUSH_EVENT", "powerType": 2, "electricQuantity": 100}).encode())
    r = svc.devices[ONE_RFID].readings
    assert r["on_battery"] is True and r["on_ac_power"] is False and r["battery_percent"] == 100


async def test_the_camera_feeder_reports_food_and_battery_but_no_power_source():
    svc = Service(timezone.utc)
    topic = protocol.topic("PLAF203", CAMERA, "event", "post")
    await svc.handle(topic, json.dumps({"cmd": "ATTR_PUSH_EVENT", "powerType": 2, "surplusGrain": False,
                                        "electricQuantity": 55}).encode())
    r = svc.devices[CAMERA].readings
    assert r["low_food"] is True and r["battery_percent"] == 55 and "on_battery" not in r


def test_home_assistant_gets_the_feeder_entities_only_for_what_was_reported():
    dev = {"serial": ONE_RFID, "model": "PLAF301", "online": True, "enrolled": True, "rssi": None,
           "readings": {"low_food": False, "door_open": False, "battery_percent": 70, "on_ac_power": True,
                        "on_battery": False}}
    doc = plha.state_document(dev)
    assert {"low_food", "door_open", "battery_percent", "on_ac_power", "on_battery"} <= set(doc)
    table = plha.entities_for("PLAF301")
    assert table["door_open"][2]["device_class"] == "door" and table["low_food"][2]["device_class"] == "problem"
    assert "water_grams" not in table, "a feeder does not get fountain entities"
    assert not {"door_open", "on_battery"} & set(plha.state_document({**dev, "readings": {"battery_percent": 5}}))
