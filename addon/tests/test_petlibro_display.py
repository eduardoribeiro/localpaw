"""A One RFID's LED display: text, icons and animations (LPW-107; ported from Petlibro Local, `reported`)."""
import json
from datetime import timedelta, timezone

import pytest

from localpaw.manufacturers.petlibro import display, display_library, families, feeder, protocol
from localpaw.manufacturers.petlibro.display_library import DisplayLibrary, LibraryError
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
    assert families._parse_icon("Heart") == "Heart" and families._parse_icon("") is None
    assert families._parse_animation("Fish swimming") == "Fish swimming" and families._parse_animation("x" * 40) is None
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


# ---- display hours -----------------------------------------------------------------------------------------

def test_display_hours_go_as_the_app_sends_them_off_then_on_with_the_times_kept():
    burst = feeder.set_display_mode(feeder.CUSTOM_HOURS, "m1", {"display_start": "21:00", "display_end": "06:30",
                                                                "_tz": timezone(timedelta(hours=2)), "audio_url": "x.mp3"})
    off, on = _bodies(burst)
    assert burst.gap == 1.0 and off["screenDisplaySwitch"] is False and on["screenDisplaySwitch"] is True
    for msg in (off, on):
        assert (msg["screenDisplayAgingType"], msg["screenDisplayStartTime"], msg["screenDisplayStartTimeUtc"]) == (
            2, "21:00", "19:00")
        assert (msg["screenDisplayEndTime"], msg["screenDisplayEndTimeUtc"], msg["screenDisplayInterval"]) == (
            "06:30", "04:30", 2)
        assert msg["audioUrl"] == "x.mp3" and msg["msgId"] == "m1"
    all_day = _bodies(feeder.set_display_mode(feeder.ALL_DAY, "m", {}))[1]
    assert all_day["screenDisplayAgingType"] == 1 and all_day["screenDisplayStartTime"] == "08:00", \
        "all day still carries the times, with the app's own window when none was reported"
    with pytest.raises(protocol.Refused):
        feeder.set_display_mode("Sometimes", "m", {})
    with pytest.raises(protocol.Refused):
        feeder.set_display_start("25:00", "m", {})


def test_changing_one_time_keeps_the_other_and_the_mode():
    msg = _bodies(feeder.set_display_end("22:15", "m", {"display_aging": 2, "display_start": "19:00"}))[1]
    assert (msg["screenDisplayStartTime"], msg["screenDisplayEndTime"], msg["screenDisplayAgingType"]) == (
        "19:00", "22:15", 2)


def test_the_hours_are_read_back_when_the_feeder_reports_them():
    assert feeder.decode_attributes({"screenDisplayAgingType": 2, "screenDisplayStartTime": "19:00",
                                     "screenDisplayEndTime": "7:00"}) == {"display_aging": 2, "display_start": "19:00"}
    assert feeder.decode_attributes({"screenDisplayAgingType": 3}) == {}


async def test_the_hours_are_sent_twice_and_remembered_for_home_assistant(monkeypatch):
    async def no_sleep(seconds):
        pass
    monkeypatch.setattr("localpaw.manufacturers.petlibro.service.asyncio.sleep", no_sleep)
    svc, sent = await _svc("PLAF301")
    assert (await svc.command(RFID, "display_mode", feeder.CUSTOM_HOURS)).state.value == "sent" and len(sent) == 2
    assert svc.devices[RFID].readings["display_aging"] == 2
    doc = plha.state_document(_dev(dict(svc.devices[RFID].readings)))
    assert (doc["display_mode"], doc["display_start"], doc["display_end"]) == (feeder.CUSTOM_HOURS, "08:00", "20:00")
    assert not {"display_mode", "display_start", "display_end"} & set(plha.entities_for("PLAF103"))


# ---- saved icons and animations -----------------------------------------------------------------------------

FRAMES = [[0, 1, 2, 3, 4, 5, 6]] * 3


def test_a_saved_icon_goes_as_its_rows_shifted_into_the_frame(tmp_path):
    lib = DisplayLibrary(tmp_path / "d.json")
    icon = lib.save_icon("Paw", [1, 2, 3, 4, 5])
    assert icon["id"] == display_library.FIRST_ICON_ID and icon["name"] == "Paw"
    msg = _bodies(feeder.show_icon("Paw", "m", {"_library": lib}))[0]
    assert msg["screenDisplayMatrix"] == [[0, 1 << 7, 2 << 7, 3 << 7, 4 << 7, 5 << 7, 0]]
    assert msg["screenDisplayId"] == 0 and "loopDisplay" not in msg
    with pytest.raises(protocol.Refused):
        feeder.show_icon("Nope", "m", {"_library": lib})
    with pytest.raises(protocol.Refused):
        feeder.show_icon("Paw", "m", {})


def test_a_saved_animation_goes_at_its_own_speed(tmp_path):
    lib = DisplayLibrary(tmp_path / "d.json")
    lib.save_animation("Wave", FRAMES, 7)
    msgs = _bodies(feeder.show_animation("Wave", "m", {"_library": lib}))
    assert len(msgs) == 1 and msgs[0]["screenDisplayInterval"] == 7 and msgs[0]["screenDisplayNumber"] == 3
    assert msgs[0]["loopDisplay"] is True


def test_names_are_made_unique_across_built_in_and_saved_and_the_limits_hold(tmp_path):
    lib = DisplayLibrary(tmp_path / "d.json")
    assert lib.save_icon("Heart", [0] * 5)["name"] == "Heart (2)", "a built-in name is taken"
    assert lib.save_icon("Heart", [0] * 5)["name"] == "Heart (3)"
    assert lib.save_animation("Catnap", FRAMES, 4)["name"] == "Catnap (2)"
    assert lib.save_animation("No animation", FRAMES, 4)["name"] == "No animation (2)"
    for _ in range(display_library.MAX_ICONS - 2):
        lib.save_icon("x", [0] * 5)
    with pytest.raises(LibraryError):
        lib.save_icon("one too many", [0] * 5)
    for bad in ([0] * 4, [0, 0, 0, 0, 4096], [0, 0, 0, 0, True], "rows"):
        with pytest.raises(LibraryError):
            lib.save_icon("bad", bad)
    with pytest.raises(LibraryError):
        lib.save_animation("bad", [[0] * 6], 4)


def test_the_library_survives_a_restart_and_a_damaged_file_starts_empty(tmp_path):
    path = tmp_path / "d.json"
    lib = DisplayLibrary(path)
    icon = lib.save_icon("Paw", [1, 2, 3, 4, 5])
    anim = lib.save_animation("Wave", FRAMES, 99)
    assert anim["interval"] == 10, "speed is 1 to 10"
    again = DisplayLibrary(path)
    assert again.icon_names() == ["Paw"] and again.animation_names() == ["Wave"]
    assert again.delete_icon(icon["id"]) and not again.delete_icon(icon["id"]) and again.delete_animation(anim["id"])
    path.write_text("not json")
    assert DisplayLibrary(path).icons == []


def test_home_assistant_offers_the_saved_names_after_the_built_in_ones():
    dev = {**_dev({"volume": 40}), "display_icons": ["Paw"], "display_animations": ["Wave"]}
    keys = [k for k in plha.entities_for("PLAF301") if k in plha.state_document(dev)]
    configs = {p["unique_id"]: p for _, p in plha.discovery(dev, keys, "homeassistant")}
    assert configs["petlibro_AF06X_display_icon"]["options"][-1] == "Paw"
    assert configs["petlibro_AF06X_display_animation"]["options"][-1] == "Wave"
    assert configs["petlibro_AF06X_display_mode"]["options"] == list(feeder.HOURS_MODES)


async def test_a_new_saved_icon_makes_home_assistant_announce_the_select_again():
    published = []

    class Pub:
        connected = True

        async def publish_raw(self, topic, payload, retain=False):
            published.append(topic)
            return True
    ha = plha.PetlibroHA(Pub())
    dev = {**_dev({"volume": 40}), "display_icons": []}
    await ha.sync([dev])
    first = len(published)
    await ha.sync([dev])
    assert len(published) == first, "nothing changed: nothing re-announced"
    await ha.sync([{**dev, "display_icons": ["Paw"]}])
    assert any(t.endswith("petlibro_AF06X_display_icon/config") for t in published[first:])


async def test_the_display_api_saves_lists_and_deletes(tmp_path):
    from tests.test_petlibro_runtime import client
    c, rt = await client(tmp_path)
    try:
        r = await c.post("/api/petlibro/display", json={"kind": "icon", "name": "Paw", "rows": [1, 2, 3, 4, 5]})
        icon = await r.json()
        assert r.status == 200 and icon["name"] == "Paw" and rt.display_library.icon_names() == ["Paw"]
        r = await c.post("/api/petlibro/display", json={"kind": "icon", "name": "Paw2", "rows": [9] * 4})
        assert r.status == 400 and "5 rows" in (await r.json())["error"]
        r = await c.post("/api/petlibro/display", json={"kind": "animation", "name": "Wave", "frames": FRAMES, "interval": 3})
        assert r.status == 200
        got = await (await c.get("/api/petlibro/display")).json()
        assert [i["name"] for i in got["icons"]] == ["Paw"] and "Heart" in got["builtin_icons"]
        assert (await c.post("/api/petlibro/display", json={"kind": "tune"})).status == 400
        assert (await c.delete("/api/petlibro/display", json={"kind": "icon", "id": icon["id"]})).status == 200
        assert (await c.delete("/api/petlibro/display", json={"kind": "icon", "id": icon["id"]})).status == 404
    finally:
        await c.close()
