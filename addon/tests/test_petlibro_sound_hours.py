"""A One RFID's sound hours (LPW-106; the message shape Petlibro Local captured from the vendor app, `reported`)."""
import json
from datetime import timedelta, timezone

import pytest

from localpaw.manufacturers.petlibro import families, feeder, protocol
from localpaw.manufacturers.petlibro import ha as plha
from localpaw.manufacturers.petlibro.service import Service

RFID = "AF06ABC1234BD0001"
GRANARY = "AF01ABC1234BD0002"


def msg(raw):
    return json.loads(raw)


def test_sound_hours_are_one_message_with_both_times_their_utc_twins_and_soundTimes():
    got = msg(feeder.set_sound_mode(feeder.CUSTOM_HOURS, "m1", {"sound_start": "08:51", "sound_end": "01:51",
                                                               "_tz": timezone(timedelta(hours=2)), "audio_url": "a.aac"}))
    assert got["cmd"] == "ATTR_SET_SERVICE" and got["msgId"] == "m1" and got["soundSwitch"] is True
    assert (got["soundAgingType"], got["soundStartTime"], got["soundStartTimeUtc"]) == (2, "08:51", "06:51")
    assert (got["soundEndTime"], got["soundEndTimeUtc"]) == ("01:51", "23:51")
    assert got["soundTimes"] == -420, "end minus start with no wrap: the app sent -420 for 08:51 to 01:51"
    assert got["audioUrl"] == "a.aac", "a custom sound is repeated so the change cannot clobber it"
    assert "screenDisplaySwitch" not in got, "sound hours are one message, not the display's off-then-on"


def test_all_day_still_carries_the_times_and_one_time_keeps_the_other_and_the_mode():
    got = msg(feeder.set_sound_mode(feeder.ALL_DAY, "m", {}))
    assert got["soundAgingType"] == 1 and (got["soundStartTime"], got["soundEndTime"]) == ("08:00", "20:00")
    assert got["soundTimes"] == 720 and "audioUrl" not in got
    moved = msg(feeder.set_sound_end("22:15", "m", {"sound_aging": 2, "sound_start": "19:00"}))
    assert (moved["soundStartTime"], moved["soundEndTime"], moved["soundAgingType"]) == ("19:00", "22:15", 2)
    assert msg(feeder.set_sound_start("07:00", "m", {"sound_end": "09:00"}))["soundTimes"] == 120
    for bad in ("Sometimes", None, 3):
        with pytest.raises(protocol.Refused):
            feeder.set_sound_mode(bad, "m", {})
    with pytest.raises(protocol.Refused):
        feeder.set_sound_start("25:00", "m", {})


def test_a_display_message_repeats_the_sound_window_it_knows():
    off, on = [msg(b) for b in feeder.set_display_mode(feeder.ALL_DAY, "m", {"sound_start": "10:00", "sound_end": "18:00"}).bodies]
    assert off["soundTimes"] == on["soundTimes"] == 480
    kept = msg(feeder.set_display_mode(feeder.ALL_DAY, "m", {"sound_times": -60}).bodies[1])
    assert kept["soundTimes"] == -60, "with no hours of ours, what the feeder last said"
    assert "soundTimes" not in msg(feeder.set_display_mode(feeder.ALL_DAY, "m", {}).bodies[1])


def test_the_hours_are_read_back_when_the_feeder_reports_them():
    got = feeder.decode_attributes({"soundAgingType": 2, "soundStartTime": "19:00", "soundEndTime": "7:00", "soundTimes": 720})
    assert got == {"sound_aging": 2, "sound_start": "19:00", "sound_times": 720}
    assert feeder.decode_attributes({"soundAgingType": 3, "soundTimes": True}) == {}


def test_only_the_one_rfid_has_them():
    assert {"sound_mode", "sound_start", "sound_end"} <= feeder.CONTROLS_OF["PLAF301"]
    for model in ("PLAF103", "PLAF203", "PLAF108", "PLAF109"):
        assert {"sound_mode", "sound_start", "sound_end"} <= families.FEEDER.unsupported[model]
    assert {"sound_mode", "sound_start", "sound_end"} <= set(plha.entities_for("PLAF301"))
    assert not {"sound_mode", "sound_start", "sound_end"} & set(plha.entities_for("PLAF103"))


async def test_the_command_is_sent_once_remembered_and_shown_in_home_assistant():
    svc = Service(timezone.utc, clock=lambda: 1_800_000_000.0)
    sent = []

    async def publish(topic, body):
        sent.append(json.loads(body))
    svc.attach_publisher(publish)
    await svc.handle(protocol.topic("PLAF301", RFID, "heart", "post"), json.dumps({"cmd": "HEARTBEAT", "rssi": -50,
                                                                                    "ts": 1_800_000_000_000}))
    assert (await svc.command(RFID, "sound_mode", feeder.CUSTOM_HOURS)).state.value == "sent"
    assert len(sent) == 1 and sent[0]["soundAgingType"] == 2
    assert (await svc.command(RFID, "sound_start", "21:30")).state.value == "sent"
    assert sent[1]["soundStartTime"] == "21:30" and sent[1]["soundAgingType"] == 2, "the mode survives a time change"
    doc = plha.state_document({"serial": RFID, "model": "PLAF301", "readings": dict(svc.devices[RFID].readings)})
    assert (doc["sound_mode"], doc["sound_start"], doc["sound_end"]) == (feeder.CUSTOM_HOURS, "21:30", "20:00")
    refused = await svc.command(GRANARY, "sound_mode", feeder.ALL_DAY)
    assert refused.state.value == "rejected" and len(sent) == 2
