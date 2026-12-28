"""The Polar wet-food feeder's controls (LPW-109): serve, stop, lid, plate, and the rules that keep them safe."""
import json
from datetime import timezone

import pytest

from localpaw.manufacturers.petlibro import device_settings, feeder, polar, protocol
from localpaw.manufacturers.petlibro import ha as plha
from localpaw.manufacturers.petlibro.service import DeviceState, Service

POLAR = "AF05ABC1234BD0001"
GRANARY = "AF01ABC1234BD0001"


def _body(raw: bytes) -> dict:
    return json.loads(raw)


async def _svc(serial=POLAR, model="PLAF109", readings=None, settings=None):
    sent = []
    svc = Service(timezone.utc, clock=lambda: 1000.0)

    async def publish(topic, payload):
        sent.append(json.loads(payload))
    svc.attach_publisher(publish)
    svc.settings_of = lambda s: settings or {}
    svc.devices[serial] = DeviceState(serial, model, online=True, last_seen=1000.0, readings=dict(readings or {}))
    return svc, sent


def test_serving_a_plate_is_the_manual_feed_now_plan():
    msg = _body(polar.serve(2, "m1", {"_tz": timezone.utc}))
    assert msg["cmd"] == "WET_GRAIN_FEEDING_PLAN_SERVICE" and msg["msgId"] == "m1"
    (plan,) = msg["plans"]
    assert plan["planId"] == 666666666 and plan["plate"] == 2 and plan["feedNowState"] is True
    assert len(plan["executionTime"]) == 5 and len(plan["executionDay"]) == 10


@pytest.mark.parametrize("bad", [0, 4, -1, 1.0, "1", True, None])
def test_a_plate_outside_one_to_three_is_never_sent(bad):
    """0 makes the plate motor run on and on (a Polar owner's report)."""
    for build in (polar.serve, polar.move_plate):
        with pytest.raises(protocol.Refused):
            build(bad, "m", {})
    if not isinstance(bad, str):  # a Home Assistant payload is text: "1" is a plate there, the builder wants the int
        assert polar.parse_plate(str(bad)) is None


def test_the_duration_is_the_harmless_test_value_until_a_unit_is_chosen():
    plan = lambda settings: _body(polar.serve(1, "m", {"_settings": settings}))["plans"][0]["feedingDuration"]  # noqa: E731
    assert plan({}) == 1
    assert plan({"polar_serve_duration": 240}) == 1, "a length with no unit is not trusted"
    assert plan({"polar_duration_unit": "seconds"}) == 240
    assert plan({"polar_duration_unit": "minutes"}) == 30
    assert plan({"polar_duration_unit": "minutes", "polar_serve_duration": 5}) == 5
    with pytest.raises(protocol.Refused):
        polar.serve(1, "m", {"_settings": {"polar_duration_unit": "minutes", "polar_serve_duration": 999}})


def test_stop_and_lid_messages():
    assert _body(polar.stop(True, "m", {}))["cmd"] == "WET_FOOD_FEED_STOP_SERVICE"
    assert _body(polar.stop(True, "m", {}))["planId"] == 666666666
    assert _body(polar.door("open", "m", {}))["barnDoorState"] is True
    assert _body(polar.door("close", "m", {}))["barnDoorState"] is False
    assert _body(polar.move_plate(3, "m", {}))["platePosition"] == 3
    with pytest.raises(protocol.Refused):
        polar.door("ajar", "m", {})


def test_nothing_but_stop_is_sent_while_a_feed_may_be_running():
    running = {"polar_busy_until": 10**12}
    for build, value in ((polar.serve, 1), (polar.door, "open"), (polar.move_plate, 2)):
        with pytest.raises(protocol.Refused):
            build(value, "m", running)
    assert polar.stop(True, "m", running)
    assert not polar.busy({"polar_busy_until": 0}) and not polar.busy({}) and not polar.busy({"polar_busy_until": True})


def test_plate_moves_are_spaced_out():
    import time
    with pytest.raises(protocol.Refused):
        polar.move_plate(2, "m", {"polar_plate_moved_at": time.time()})
    assert polar.move_plate(2, "m", {"polar_plate_moved_at": time.time() - 60})


def test_a_feed_report_raises_the_guard_and_its_end_clears_it():
    running = feeder.decode_wet_grain_output({"execStep": "OPEN_DOOR", "plate": 1})
    assert polar.busy(running)
    done = feeder.decode_wet_grain_output({"execStep": "GRAIN_END", "finished": True})
    assert done["polar_busy_until"] == 0 and not polar.busy(done)


def test_the_settings_are_checked_and_cleared():
    assert polar.check_settings({"polar_duration_unit": "minutes", "polar_serve_duration": 30}) == {
        "polar_duration_unit": "minutes", "polar_serve_duration": 30}
    assert polar.check_settings({"polar_duration_unit": None}) == {"polar_duration_unit": None}
    for bad in ({"polar_duration_unit": "hours"}, {"polar_serve_duration": 0},
                {"polar_serve_duration": 9999}, {"polar_serve_duration": True}):
        with pytest.raises(protocol.Refused):
            polar.check_settings(bad)


def test_device_settings_keep_the_polar_fields(tmp_path):
    store = device_settings.DeviceSettings(tmp_path / "d.json")
    store.update(POLAR, {"polar_duration_unit": "minutes"})
    assert store.update(POLAR, {"polar_serve_duration": 45})["polar_serve_duration"] == 45
    with pytest.raises(device_settings.SettingsError):
        store.update(POLAR, {"polar_serve_duration": 500})  # minutes top out at 240
    assert device_settings.DeviceSettings(tmp_path / "d.json").get(POLAR)["polar_duration_unit"] == "minutes"
    assert store.update(POLAR, {"polar_duration_unit": None}).get("polar_duration_unit") is None


async def test_the_service_sends_a_polar_its_commands_and_nobody_else():
    svc, sent = await _svc()
    assert (await svc.command(POLAR, "polar_serve", 3)).state.value == "sent"
    assert sent[-1]["plans"][0]["plate"] == 3
    # the feed just asked for keeps the guard up: a second serve, a lid and a plate move are refused, Stop is not
    assert (await svc.command(POLAR, "polar_serve", 1)).state.value == "rejected"
    assert (await svc.command(POLAR, "polar_door", "open")).state.value == "rejected"
    assert (await svc.command(POLAR, "polar_plate", 2)).state.value == "rejected"
    assert (await svc.command(POLAR, "polar_stop", True)).state.value == "sent"
    other, sent2 = await _svc(GRANARY, "PLAF103")
    assert (await other.command(GRANARY, "polar_serve", 1)).state.value == "rejected" and not sent2


async def test_a_plate_move_is_remembered_as_the_last_position_sent():
    svc, sent = await _svc()
    assert (await svc.command(POLAR, "polar_plate", 2)).state.value == "sent"
    assert svc.devices[POLAR].readings["polar_plate"] == 2
    assert (await svc.command(POLAR, "polar_plate", 3)).state.value == "rejected", "too soon after the last move"


def _dev(model="PLAF109", **settings):
    return {"serial": POLAR, "model": model, "readings": {"feed_step": "finished"}, "online": True, "rssi": None,
            "software": "", "hardware": "", "settings": settings}


def test_only_a_polar_has_the_plate_and_lid_entities():
    ours = plha.entities_for("PLAF109")
    for key in ("polar_serve_1", "polar_serve_2", "polar_serve_3", "polar_stop", "polar_open", "polar_close",
                "polar_plate", "polar_unit", "polar_duration"):
        assert key in ours, key
        assert all(key not in plha.entities_for(m) for m in ("PLAF103", "PLAF301", "PLAF108", "PLWF106"))
    # the Polar still gets no portions: nothing there feeds it by number
    assert "feed_now" not in plha.state_document(_dev())


def test_the_polar_document_says_what_is_known_and_is_honest_about_the_rest():
    doc = plha.state_document(_dev())
    assert doc["polar_serve_1"] == "ready" and doc["polar_plate"] == "unknown" and doc["polar_unit"] == "not set"
    assert doc["polar_duration"] is None
    doc = plha.state_document(_dev(polar_duration_unit="minutes", polar_serve_duration=30))
    assert doc["polar_unit"] == "minutes" and doc["polar_duration"] == 30


def test_home_assistant_buttons_are_parsed_and_a_plate_is_too():
    for name in polar.ALIASES:
        assert plha.parse_control(name, "PRESS") is True
        assert plha.parse_control(name, "nonsense") is None
    assert plha.parse_control("polar_plate", "2") == 2 and plha.parse_control("polar_plate", "0") is None
    assert plha.parse_control("polar_unit", "minutes") == "minutes" and plha.parse_control("polar_unit", "days") is None
    assert plha.parse_control("polar_duration", "30") == 30 and plha.parse_control("polar_duration", "0") is None
    assert plha.control_for("polar_open") == "polar_open" and plha.control_for("polar_plate") == "polar_plate"
