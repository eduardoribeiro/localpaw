"""Petlibro's topics, envelope, time answer and the Dockstream's state, against fixtures written from the
reference notes (docs/protocols/petlibro.md). Synthetic: no Petlibro device has been seen here."""
import json
from datetime import timezone
from zoneinfo import ZoneInfo

import pytest


from localpaw.manufacturers.petlibro import dockstream, protocol
from localpaw.manufacturers.petlibro.protocol import POST, TopicRef

SERIAL = "WF01ABC1234BD0001"


def test_the_model_comes_from_the_serial_prefix_and_unknown_is_none():
    assert protocol.model_for_serial(SERIAL) == "PLWF106"
    assert protocol.model_for_serial("wf04xx") == "PLWF116"
    assert protocol.model_for_serial("AF06ZZ") == "PLAF301"
    assert protocol.model_for_serial("ZZ99") is None and protocol.model_for_serial("") is None


def test_topics_round_trip_and_bad_ones_are_none():
    t = protocol.topic("PLWF106", SERIAL, "heart", POST)
    assert t == f"dl/PLWF106/{SERIAL}/device/heart/post"
    assert protocol.parse_topic(t) == TopicRef("PLWF106", SERIAL, "heart", POST)
    for bad in ("", "dl/PLWF106/x/device/heart", "dl/PLWF106/x/dev/heart/post", "dl/PLWF106/x/device/nope/post",
                "dl/PLWF106/x/device/heart/up", "sys/PLWF106/x/device/heart/post", "dl//x/device/heart/post", None):
        assert protocol.parse_topic(bad) is None


def test_decode_is_lenient_about_input_and_strict_about_shape():
    assert protocol.decode(b'{"cmd":"HEARTBEAT"}') == {"cmd": "HEARTBEAT"}
    assert protocol.decode('{"a":1}') == {"a": 1}
    for bad in (b"", b"[1]", b"nope", b"\xff\xfe", b'"x"', b"x" * (protocol.MAX_PAYLOAD + 1)):
        assert protocol.decode(bad) is None


def test_a_message_carries_cmd_clock_and_the_msg_id_it_answers():
    got = json.loads(protocol.message("X", msg_id="m1", ts=5, code=0))
    assert got == {"cmd": "X", "ts": 5, "msgId": "m1", "code": 0}
    assert "msgId" not in json.loads(protocol.message("X", ts=5))


def test_ack_repeats_the_cmd_msg_id_and_the_fields_it_is_given():
    got = json.loads(protocol.ack("GRAIN_OUTPUT_EVENT", {"msgId": "m9", "execStep": "GRAIN_END"},
                                  execStep="GRAIN_END"))
    assert got["cmd"] == "GRAIN_OUTPUT_EVENT" and got["msgId"] == "m9" and got["code"] == 0
    assert got["execStep"] == "GRAIN_END"


def test_a_message_with_a_link_id_is_a_cloud_echo_and_never_answered():
    assert protocol.is_cloud_echo({"cmd": "X", "linkId": "abc"}) and not protocol.is_cloud_echo({"cmd": "X"})


def test_the_time_answer_for_a_zone_without_changes_repeats_the_current_offset():
    got = json.loads(protocol.ntp_answer(timezone.utc, now_ms=1_790_000_000_000, msg_id="n1"))
    assert got["cmd"] == "NTP" and got["code"] == 0 and got["calibrationTag"] is False
    assert got["timezone"] == 0 and got["timezoneOffsetSeconds"] == 0 and got["msgId"] == "n1"
    assert got["nextDSTOffsetSeconds"] == 0 and got["nextDSTTransitionTs"] == 0


def test_the_time_answer_names_the_next_two_changes_of_a_dst_zone():
    tz = ZoneInfo("America/Denver")
    now = 1_790_000_000_000  # 2026-09, MDT (UTC-6)
    got = json.loads(protocol.ntp_answer(tz, now_ms=now))
    assert got["timezone"] == -6 and got["timezoneOffsetSeconds"] == -21600
    assert got["nextDSTOffsetSeconds"] == -25200          # back to MST in November
    assert got["secondNextDSTOffsetSeconds"] == -21600    # and to MDT in March
    assert now < got["nextDSTTransitionTs"] < got["secondNextDSTTransitionTs"]
    assert got["nextDSTTransitionTs"] % 60_000 == 0


def test_quarter_hour_zone_rounds_hours_down_and_keeps_the_seconds():
    got = json.loads(protocol.ntp_answer(ZoneInfo("Asia/Kathmandu"), now_ms=1_790_000_000_000))
    assert got["timezoneOffsetSeconds"] == 20700 and got["timezone"] == 5


def test_dockstream_state_decodes_only_what_is_present_and_inverts_the_pump():
    got = dockstream.decode_attributes({
        "currentWeight": 1840.5, "waterStopSwitch": 0, "lightSwitch": 1,
        "filterNextReplacementTimestamp": 1_795_000_000_000, "electricQuantity": 87, "lowWater": 750,
        "somethingNew": 5})
    assert got == {"water_grams": 1840.5, "pump_on": True, "light_on": True,
                   "filter_due_ms": 1_795_000_000_000, "battery_percent": 87, "low_water_below_g": 750}
    assert dockstream.decode_attributes({"waterStopSwitch": 1}) == {"pump_on": False}
    assert dockstream.decode_attributes({}) == {}, "absence is not off"


def test_dockstream_state_ignores_nonsense():
    assert dockstream.decode_attributes({"currentWeight": "x", "waterStopSwitch": 7, "lightSwitch": "?",
                                         "electricQuantity": 900, "filterNextReplacementTimestamp": 0}) == {}


def test_water_cap_reads_the_newest_sample_and_the_tag_only_when_present():
    ev = {"content": [{"ts": 1, "weight": 2300, "weightPercent": 90},
                      {"ts": 3, "weight": 2284, "weightPercent": 89, "rfid": "ABC", "radarDetected": True},
                      {"ts": 2, "weight": 2290, "weightPercent": 90}]}
    assert dockstream.decode_water_cap(ev) == {"water_grams": 2284.0, "water_percent": 89, "radar": True,
                                               "pet_detected": True, "rfid": "ABC"}
    assert dockstream.decode_water_cap({"content": [{"ts": 1, "weight": 5, "rfid": ""}]}) == {"water_grams": 5.0}
    assert dockstream.decode_water_cap({"content": []}) == {} and dockstream.decode_water_cap({}) == {}


def test_pump_and_light_writes_use_the_inverted_switch_and_carry_the_msg_id():
    on = json.loads(dockstream.set_pump(True, "m1"))
    off = json.loads(dockstream.set_pump(False, "m2"))
    assert on["cmd"] == off["cmd"] == "ATTR_SET_SERVICE"
    assert on["waterStopSwitch"] == 0 and off["waterStopSwitch"] == 1 and on["msgId"] == "m1"
    assert json.loads(dockstream.set_light(True, "m3"))["lightSwitch"] == 1
    assert json.loads(dockstream.set_light(False, "m4"))["lightSwitch"] == 0


def test_the_attribute_request_is_a_service_message():
    assert json.loads(protocol.attr_get("g1"))["cmd"] == "ATTR_GET_SERVICE"


def test_this_package_imports_nothing_from_the_petkit_side():
    import ast
    import pathlib
    root = pathlib.Path(protocol.__file__).parent
    bad = []
    for path in root.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            mod = node.module if isinstance(node, ast.ImportFrom) else None
            if mod and mod.startswith(("localpaw.ha", "localpaw.mqtt", "localpaw.http", "localpaw.devices",
                                       "localpaw.manufacturers.petkit")):
                bad.append((path.name, mod))
    assert not bad


@pytest.mark.parametrize("zone,offset,hours,changes", [
    ("America/Sao_Paulo", -10800, -3, 0),       # no DST since 2019
    ("Asia/Kathmandu", 20700, 5, 0),            # +5:45, truncated
    ("America/St_Johns", -12600, -3, 2),        # -3:30, truncated toward zero, and it has DST
    ("Australia/Lord_Howe", 39600, 11, 2),      # a 30-minute DST step
    ("Pacific/Chatham", 49500, 13, 2),          # +13:45
    ("Europe/London", 0, 0, 2),
])
def test_awkward_zones_give_the_exact_seconds_and_truncated_hours(zone, offset, hours, changes):
    got = json.loads(protocol.ntp_answer(ZoneInfo(zone), now_ms=1_796_601_600_000))  # 2026-12-07
    assert got["timezoneOffsetSeconds"] == offset and got["timezone"] == hours
    if changes:
        assert got["nextDSTTransitionTs"] > 1_796_601_600_000 and got["nextDSTOffsetSeconds"] != offset
    else:
        assert got["nextDSTTransitionTs"] == 0 and got["nextDSTOffsetSeconds"] == offset


def test_a_transition_is_found_to_the_minute_and_it_is_the_moment_the_offset_changes():
    tz = ZoneInfo("America/Denver")
    (ts, off), = protocol.dst_transitions(tz, 1_796_601_600_000, count=1)
    assert off == -21600 and ts % 60_000 == 0
    before = protocol._offset(tz, ts - 60_000)
    after = protocol._offset(tz, ts)
    assert (before, after) == (-25200, -21600)


def test_asking_for_the_time_is_cheap_even_for_a_zone_that_never_changes():
    import time
    t0 = time.perf_counter()
    for _ in range(20):
        protocol.ntp_answer(ZoneInfo("Asia/Kathmandu"), now_ms=1_796_601_600_000)
    assert time.perf_counter() - t0 < 1.0


def test_low_water_is_a_level_in_grams_and_a_flag_is_not_a_level():
    assert dockstream.decode_attributes({"lowWater": True}) == {} and dockstream.decode_attributes({"lowWater": 0}) == {}
    assert dockstream.low_water({"water_grams": 2746, "low_water_below_g": 750}) is False, "a full reservoir"
    assert dockstream.low_water({"water_grams": 700, "low_water_below_g": 750}) is True
    assert dockstream.low_water({"water_grams": 700}) is None and dockstream.low_water({}) is None


def test_battery_state_gives_charging_and_mains_and_an_unknown_word_gives_nothing():
    assert dockstream.decode_attributes({"batteryState": "CHARGING"}) == {"charging": True, "on_ac_power": True}
    assert dockstream.decode_attributes({"batteryState": "charged"}) == {"charging": False, "on_ac_power": True}
    assert dockstream.decode_attributes({"batteryState": "DISCHARGING"}) == {"charging": False, "on_ac_power": False}
    assert dockstream.decode_attributes({"batteryState": "WAT"}) == {}
    assert dockstream.decode_attributes({}) == {}, "absence is not off"


def test_pet_detected_is_any_radar_sample_in_the_burst_and_silent_without_a_radar():
    quiet = {"content": [{"ts": i, "weight": 2285, "radarDetected": False} for i in range(1, 4)]}
    assert dockstream.decode_water_cap(quiet)["pet_detected"] is False
    flicker = {"content": [{"ts": 1, "weight": 2285, "radarDetected": True},
                           {"ts": 2, "weight": 2285, "radarDetected": False}]}
    got = dockstream.decode_water_cap(flicker)
    assert got["radar"] is False and got["pet_detected"] is True  # the newest sample alone would say no
    assert "pet_detected" not in dockstream.decode_water_cap({"content": [{"ts": 1, "weight": 5}]})
