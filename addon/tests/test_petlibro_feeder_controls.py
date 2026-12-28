"""A feeder's volume, indicator light, Buttons Lock and display (LPW-201)."""
import json

import pytest

from localpaw.manufacturers.petlibro import families, feeder, polar, protocol
from localpaw.manufacturers.petlibro import ha as plha
from localpaw.manufacturers.petlibro.service import DeviceState, Service
from datetime import timezone

GRANARY = "AF01ABC1234BD0001"
RFID = "AF06ABC1234BD0001"
READINGS = {"volume": 40, "indicator_on": True, "buttons_locked": False, "audio_url": "x.mp3", "enable_audio": True,
            "light_aging": 2}


def _body(raw: bytes) -> dict:
    return json.loads(raw)


def test_the_report_gives_the_settings_and_keeps_what_only_the_bundle_needs():
    got = feeder.decode_attributes({"volume": 40, "lightSwitch": 1, "disableHardwareButton": False,
                                    "screenDisplaySwitch": True, "enableAudio": 0, "audioUrl": "x.mp3",
                                    "lightAgingType": 2})
    assert got == {"volume": 40, "indicator_on": True, "buttons_locked": False, "display_on": True,
                   "enable_audio": False, "audio_url": "x.mp3", "light_aging": 2}
    assert feeder.decode_attributes({"volume": 101, "lightSwitch": 2, "audioUrl": 5}) == {}


def test_a_granary_change_repeats_the_other_settings_in_one_message():
    msg = _body(feeder.set_buttons_lock(True, "m1", {**READINGS, "_model": "PLAF103"}))
    assert msg["cmd"] == "ATTR_SET_SERVICE" and msg["msgId"] == "m1"
    assert {k: msg[k] for k in ("volume", "audioUrl", "enableAudio", "lightSwitch", "lightAgingType",
                                "disableHardwareButton")} == {
        "volume": 40, "audioUrl": "x.mp3", "enableAudio": True, "lightSwitch": True, "lightAgingType": 2,
        "disableHardwareButton": True}
    assert _body(feeder.set_indicator_light(False, "m2", READINGS))["lightSwitch"] is False
    assert _body(feeder.set_volume(70, "m3", {**READINGS, "_model": "PLAF203"}))["volume"] == 70


def test_a_granary_bundle_is_refused_until_its_settings_are_known():
    for missing in ("volume", "indicator_on", "buttons_locked"):
        readings = {k: v for k, v in READINGS.items() if k != missing}
        with pytest.raises(protocol.Refused):
            feeder.set_buttons_lock(True, "m", {**readings, "_model": "PLAF103"})


def test_a_one_rfid_sends_the_one_field():
    msg = _body(feeder.set_volume(10, "m1", {"_model": "PLAF301"}))
    assert msg["volume"] == 10 and set(msg) == {"cmd", "ts", "msgId", "volume"}
    assert _body(feeder.set_display(False, "m2", {}))["screenDisplaySwitch"] is False


@pytest.mark.parametrize("bad", [-1, 101, 1.5, "5", True, None])
def test_the_volume_is_a_whole_number_from_0_to_100(bad):
    with pytest.raises(protocol.Refused):
        feeder.set_volume(bad, "m", {"_model": "PLAF301"})
    assert families._parse_volume("101") is None and families._parse_volume("55") == 55


def test_each_model_has_only_its_own_controls():
    un = families.FEEDER.unsupported
    assert un["PLAF301"] == {"indicator_light", "buttons_lock"} | polar.CONTROLS
    assert un["PLAF103"] == un["PLAF203"] == {"display", "display_text", "display_icon", "display_animation", "display_mode",
                                                "display_start", "display_end", "sound_mode", "sound_start",
                                                "sound_end"} | polar.CONTROLS
    assert un["PLAF109"] == feeder.ALL_CONTROLS - polar.CONTROLS
    assert un["PLAF108"] == feeder.ALL_CONTROLS - {"indicator_light"}, "the Air has only its light"


async def _svc(serial, model, readings):
    sent = []
    svc = Service(timezone.utc, clock=lambda: 1000.0)

    async def publish(topic, payload):
        sent.append(json.loads(payload))
    svc.attach_publisher(publish)
    svc.devices[serial] = DeviceState(serial, model, online=True, last_seen=1000.0, readings=dict(readings))
    return svc, sent


async def test_the_service_sends_a_model_its_controls_and_refuses_the_rest():
    svc, sent = await _svc(GRANARY, "PLAF103", READINGS)
    assert (await svc.command(GRANARY, "buttons_lock", True)).state.value == "sent"
    assert sent[-1]["disableHardwareButton"] is True
    assert (await svc.command(GRANARY, "display", True)).state.value == "rejected"
    svc2, sent2 = await _svc(RFID, "PLAF301", {})
    assert (await svc2.command(RFID, "volume", 20)).state.value == "sent" and sent2[-1]["volume"] == 20
    assert (await svc2.command(RFID, "indicator_light", True)).state.value == "rejected"
    svc3, sent3 = await _svc("AF05ABC1234BD0001", "PLAF109", {})
    assert (await svc3.command("AF05ABC1234BD0001", "volume", 20)).state.value == "rejected" and not sent3


def _dev(readings, model, serial="AF01X"):
    return {"serial": serial, "model": model, "readings": readings, "online": True, "rssi": None,
            "software": "", "hardware": ""}


def test_home_assistant_gets_each_models_entities_and_their_commands():
    doc = plha.state_document(_dev(READINGS, "PLAF103"))
    assert {"volume", "indicator_on", "buttons_locked"} <= set(doc)
    keys = [k for k in plha.entities_for("PLAF103") if k in doc]
    configs = {p["unique_id"]: p for _, p in plha.discovery(_dev({}, "PLAF103"), keys, "homeassistant")}
    assert configs["petlibro_AF01X_indicator_light"]["command_topic"].endswith("/cmd/indicator_light")
    assert configs["petlibro_AF01X_buttons_lock"]["command_topic"].endswith("/cmd/buttons_lock")
    assert configs["petlibro_AF01X_volume"]["command_topic"].endswith("/cmd/volume")
    assert configs["petlibro_AF01X_volume"]["max"] == 100
    # a feeder's table does not hold the fountain's pump, and a Polar has none of the settings
    assert "pump_on" not in plha.entities_for("PLAF103")
    assert not {"indicator_on", "buttons_locked", "display_on"} & set(plha.entities_for("PLAF109"))
    assert "display_on" not in plha.entities_for("PLAF103") and "indicator_on" not in plha.entities_for("PLAF301")


AIR = "AF04ABC1234BD0001"


async def test_an_air_light_is_sent_with_its_hours_and_nothing_else():
    svc, sent = await _svc(AIR, "PLAF108", {})
    assert (await svc.command(AIR, "indicator_light", True)).state.value == "sent"
    assert sent[-1] == {**sent[-1], "cmd": "ATTR_SET_SERVICE", "lightSwitch": True, "lightAgingType": 1,
                        "lightingStartTime": "08:00", "lightingStartTimeUtc": "08:00",
                        "lightingEndTime": "20:00", "lightingEndTimeUtc": "20:00", "filterLedSwitch": True}
    assert "lightingTimes" not in sent[-1], "the window length only goes with a scheduled light"
    assert not {"volume", "disableHardwareButton", "audioUrl", "enableAudio"} & set(sent[-1])


async def test_an_air_on_its_schedule_repeats_the_hours_it_reported_and_the_window_length():
    svc, sent = await _svc(AIR, "PLAF108", {"light_aging": 2, "light_start": "22:00", "light_end": "06:30"})
    assert (await svc.command(AIR, "indicator_light", False)).state.value == "sent"
    msg = sent[-1]
    assert msg["lightSwitch"] is False and msg["lightAgingType"] == 2
    assert (msg["lightingStartTime"], msg["lightingEndTime"]) == ("22:00", "06:30")
    assert msg["lightingTimes"] == 510, "8 h 30 min across midnight"


def test_an_air_hours_are_sent_in_utc_at_the_zones_offset():
    from datetime import timedelta
    plus2 = timezone(timedelta(hours=2))
    msg = _body(feeder.set_indicator_light(True, "m", {"_model": "PLAF108", "_tz": plus2, "light_start": "01:30",
                                                       "light_end": "20:00"}))
    assert (msg["lightingStartTime"], msg["lightingStartTimeUtc"]) == ("01:30", "23:30")
    assert (msg["lightingEndTime"], msg["lightingEndTimeUtc"]) == ("20:00", "18:00")


async def test_an_air_has_no_volume_or_lock_and_its_hours_are_read_from_its_report():
    svc, sent = await _svc(AIR, "PLAF108", {})
    for control, value in (("volume", 20), ("buttons_lock", True), ("display", True)):
        assert (await svc.command(AIR, control, value)).state.value == "rejected"
    assert sent == []
    for builder, arg in ((feeder.set_volume, 20), (feeder.set_buttons_lock, True)):
        with pytest.raises(protocol.Refused):
            builder(arg, "m", {"_model": "PLAF108"})
    assert feeder.decode_attributes({"lightingStartTime": "21:00", "lightingEndTime": "7:00"}) == {"light_start": "21:00"}


def test_home_assistant_gives_an_air_its_light_switch_and_no_other_setting():
    doc = plha.state_document(_dev({"indicator_on": True, "volume": 50}, "PLAF108", AIR))
    keys = set(plha.entities_for("PLAF108"))
    assert "indicator_on" in keys and not {"volume", "buttons_locked", "display_on"} & keys
    assert "indicator_on" in doc
