"""The fountain's light schedule (LPW-116): times as the vendor app sends them."""
import json
from datetime import timezone
from zoneinfo import ZoneInfo

import pytest

from localpaw.manufacturers.petlibro import dockstream, protocol
from localpaw.manufacturers.petlibro import ha as plha

LISBON = ZoneInfo("Europe/Lisbon")
KNOWN = {"light_scheduled": True, "light_start": "08:00", "light_end": "20:00", "_tz": timezone.utc}


def sent(builder, value, readings):
    return json.loads(builder(value, "m1", readings))


def test_the_device_report_gives_the_window_and_a_malformed_one_gives_nothing():
    got = dockstream.decode_attributes({"lightingStartTime": "07:30", "lightingEndTime": "22:05", "lightAgingType": 2})
    assert got == {"light_start": "07:30", "light_end": "22:05", "light_scheduled": True}
    assert dockstream.decode_attributes({"lightingStartTime": "7:30", "lightingEndTime": "24:00"}) == {}
    assert dockstream.decode_attributes({"lightingStartTime": 730}) == {}


def test_a_time_change_resends_the_whole_window_with_its_utc_twins_and_keeps_the_schedule_flag():
    msg = sent(dockstream.set_light_start, "09:15", {**KNOWN, "light_scheduled": False})
    assert msg["cmd"] == "ATTR_SET_SERVICE"
    assert (msg["lightingStartTime"], msg["lightingEndTime"]) == ("09:15", "20:00")
    assert msg["lightingTimes"] == 645 and msg["lightAgingType"] == 1, "applying times never switches the schedule on"
    assert (msg["lightingStartTimeUtc"], msg["lightingEndTimeUtc"]) == ("09:15", "20:00")


def test_the_utc_twin_follows_the_zone_and_the_window_wraps_past_midnight():
    summer = dockstream._to_utc("08:00", ZoneInfo("America/Chicago"))
    assert summer in ("13:00", "14:00")  # CDT or CST depending on the date the test runs
    assert dockstream._to_utc("00:30", ZoneInfo("Asia/Kathmandu")) == "18:45"
    assert dockstream._window("22:00", "06:00") == 480 and dockstream._window("08:00", "08:00") == 0


def test_switching_the_schedule_off_resends_the_times_with_type_one_and_on_with_type_two():
    off = sent(dockstream.set_light_scheduled, False, KNOWN)
    on = sent(dockstream.set_light_scheduled, True, {**KNOWN, "light_scheduled": False})
    assert off["lightAgingType"] == 1 and on["lightAgingType"] == 2
    assert off["lightingStartTime"] == "08:00" and off["lightingTimes"] == 720


def test_nothing_is_sent_when_the_schedule_flag_is_unknown_or_the_time_is_not_a_time():
    for bad in ("9:00", "24:00", "08:60", "", None, 800, True):
        with pytest.raises(protocol.Refused):
            dockstream.set_light_start(bad, "m", KNOWN)
    with pytest.raises(protocol.Refused):
        dockstream.set_light_end("21:00", "m", {"light_start": "08:00", "_tz": timezone.utc})
    with pytest.raises(protocol.Refused):
        dockstream.set_light_scheduled(True, "m", {})


def test_home_assistant_gets_a_switch_and_two_text_entities_with_the_window_shown_or_defaulted():
    dev = {"serial": "WF04010302AB61323F2F", "model": "PLWF116", "online": True,
           "readings": {"water_grams": 1, "light_scheduled": True}}
    doc = plha.state_document(dev)
    assert doc["light_scheduled"] is True and (doc["light_start"], doc["light_end"]) == ("08:00", "20:00")
    assert plha.state_document({**dev, "readings": {"water_grams": 1, "light_scheduled": False, "light_start": "06:00",
                                                    "light_end": "21:30"}})["light_start"] == "06:00"
    assert "light_start" not in plha.state_document({**dev, "readings": {"water_grams": 1}}), "unknown stays unknown"
    configs = {p["unique_id"]: p for _, p in plha.discovery(dev, ["light_scheduled", "light_start"], "homeassistant")}
    switch = configs["petlibro_WF04010302AB61323F2F_light_schedule"]
    assert switch["command_topic"].endswith("/cmd/light_schedule")
    text = configs["petlibro_WF04010302AB61323F2F_light_start"]
    assert text["command_topic"].endswith("/cmd/light_start") and text["pattern"].startswith("^([01]")
