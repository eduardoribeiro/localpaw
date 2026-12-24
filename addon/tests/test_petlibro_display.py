"""A One RFID's LED display: text, icons and animations (LPW-107; ported from Petlibro Local, `reported`)."""
import json
from datetime import timezone

import pytest

from localpaw.manufacturers.petlibro import display, families, feeder, protocol
from localpaw.manufacturers.petlibro import ha as plha
from localpaw.manufacturers.petlibro.service import DeviceState, Service

RFID = "AF06ABC1234BD0001"


def _bodies(burst):
    return [json.loads(b) for b in burst.bodies]


def test_short_text_is_one_still_centred_frame():
    msgs = _bodies(display.show_text("hi", "m1"))
    assert len(msgs) == 1
    msg = msgs[0]
    assert msg["cmd"] == "DISPLAY_MATRIX_SERVICE" and msg["msgId"] == "m1"
    assert msg["screenDisplayNumber"] == 1 and len(msg["screenDisplayMatrix"][0]) == 7
    assert "loopDisplay" not in msg and msg["subNum"] == 1 and msg["subIndex"] == 0


def test_long_text_scrolls_in_chunks_of_twenty_with_one_msg_id():
    burst = display.show_text("FEED THE CAT PLEASE", "m1")
    msgs = _bodies(burst)
    total = msgs[0]["screenDisplayNumber"]
    assert total > display.CHUNK and len(msgs) == -(-total // display.CHUNK)
    assert [m["subIndex"] for m in msgs] == list(range(len(msgs)))
    assert {m["msgId"] for m in msgs} == {"m1"} and {m["subNum"] for m in msgs} == {len(msgs)}
    assert all(m["loopDisplay"] is True and m["screenDisplayInterval"] == 2 for m in msgs)
    assert sum(len(m["screenDisplayMatrix"]) for m in msgs) == total <= display.MAX_FRAMES
    assert burst.gap == display.TEXT_GAP


def test_text_is_cut_to_twenty_characters_and_never_makes_more_than_140_frames():
    msgs = _bodies(display.show_text("W" * 60, "m"))
    assert msgs[0]["screenDisplayNumber"] <= display.MAX_FRAMES
    with pytest.raises(protocol.Refused):
        display.show_text("", "m")


def test_an_icon_goes_with_its_id_and_the_salute_is_a_custom_frame():
    msg = _bodies(display.show_icon("Cat", "m"))[0]
    assert msg["screenDisplayId"] == 7 and msg["loopDisplay"] is True
    assert msg["screenDisplayMatrix"] == [display.ICON_FRAMES[7]]
    salute = _bodies(display.show_icon("Petlibro Salute", "m"))[0]
    assert salute["screenDisplayId"] == 0 and "loopDisplay" not in salute
    with pytest.raises(protocol.Refused):
        display.show_icon("Unicorn", "m")


def test_every_preset_is_valid_and_goes_one_second_apart_at_the_drawn_speed():
    for name in display.ANIMATION_NAMES:
        assert display.validate_frames(display.animation_frames(name)), name
    burst = display.show_animation("Catnap", "m")
    msgs = _bodies(burst)
    assert burst.gap == display.ANIMATION_GAP and all(m["screenDisplayInterval"] == 4 for m in msgs)
    assert msgs[0]["screenDisplayNumber"] == 60 and len(msgs) == 3
    with pytest.raises(protocol.Refused):
        display.show_animation("Nope", "m")


def test_frames_are_checked_before_they_would_be_sent():
    assert not display.validate_frames([])
    assert not display.validate_frames([[0] * 6])
    assert not display.validate_frames([[1 << 26] + [0] * 6])
    assert not display.validate_frames([[True] + [0] * 6])
    assert not display.validate_frames([[0] * 7] * (display.MAX_FRAMES + 1))


def test_home_assistant_words_are_parsed_and_the_resting_options_are_refused():
    assert families._parse_text("  hello   there ") == "hello there" and families._parse_text("   ") is None
    assert len(families._parse_text("x" * 50)) == display.MAX_TEXT
    assert families._parse_icon("Heart") == "Heart" and families._parse_icon("Bear") is None
    assert families._parse_animation("Fish swimming") == "Fish swimming" and families._parse_animation("x") is None
    for builder, rest in ((feeder.show_icon, display.NO_ICON), (feeder.show_animation, display.NO_ANIMATION)):
        with pytest.raises(protocol.Refused):
            builder(rest, "m", {})


async def _svc(model, readings=None):
    sent = []
    svc = Service(timezone.utc, clock=lambda: 1000.0)

    async def publish(topic, payload):
        sent.append(json.loads(payload))
    svc.attach_publisher(publish)
    svc.devices[RFID] = DeviceState(RFID, model, online=True, last_seen=1000.0, readings=dict(readings or {}))
    return svc, sent


async def test_the_service_sends_every_chunk_and_remembers_what_it_showed(monkeypatch):
    waits = []

    async def no_sleep(seconds):
        waits.append(seconds)
    monkeypatch.setattr("localpaw.manufacturers.petlibro.service.asyncio.sleep", no_sleep)
    svc, sent = await _svc("PLAF301")
    receipt = await svc.command(RFID, "display_animation", "Catnap")
    assert receipt.state.value == "sent" and len(sent) == 3 and waits == [display.ANIMATION_GAP] * 2
    readings = svc.devices[RFID].readings
    assert (readings["display_animation"], readings["display_text"], readings["display_icon"]) == (
        "Catnap", "", display.NO_ICON)
    assert (await svc.command(RFID, "display_text", "HELLO")).state.value == "sent"
    assert (readings["display_text"], readings["display_animation"]) == ("HELLO", display.NO_ANIMATION)


async def test_only_a_one_rfid_has_a_display():
    for model in ("PLAF103", "PLAF108", "PLAF109"):
        svc, sent = await _svc(model)
        assert (await svc.command(RFID, "display_text", "HI")).state.value == "rejected" and not sent


def _dev(readings, model="PLAF301"):
    return {"serial": "AF06X", "model": model, "readings": readings, "online": True, "rssi": None,
            "software": "", "hardware": ""}


def test_home_assistant_gets_the_three_display_entities_from_the_first_report():
    doc = plha.state_document(_dev({"volume": 40}))
    assert (doc["display_text"], doc["display_icon"], doc["display_animation"]) == ("", display.NO_ICON,
                                                                                 display.NO_ANIMATION)
    keys = [k for k in plha.entities_for("PLAF301") if k in doc]
    configs = {p["unique_id"]: (t, p) for t, p in plha.discovery(_dev({}), keys, "homeassistant")}
    topic, text = configs["petlibro_AF06X_display_text"]
    assert topic.startswith("homeassistant/text/") and text["max"] == display.MAX_TEXT
    assert text["command_topic"].endswith("/cmd/display_text")
    _, icon = configs["petlibro_AF06X_display_icon"]
    assert icon["options"][0] == display.NO_ICON and "Heart" in icon["options"]
    _, animation = configs["petlibro_AF06X_display_animation"]
    assert animation["options"][0] == display.NO_ANIMATION and "Heartbeat" in animation["options"]
    # a model with no display gets none of them
    assert not {"display_text", "display_icon", "display_animation"} & set(plha.entities_for("PLAF103"))
    assert "display_text" not in plha.state_document(_dev({"volume": 40}, "PLAF103"))
