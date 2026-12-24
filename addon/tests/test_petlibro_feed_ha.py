"""Feed now, the portions to feed and the plan button, from Home Assistant (LPW-104)."""

from localpaw.ha.publisher import HAPublisher
from localpaw.manufacturers.petlibro import ha as plha
from localpaw.manufacturers.petlibro.runtime import PetlibroRuntime
from localpaw.manufacturers.petlibro.service import DeviceState

RFID = "AF06ABC1234BD0001"      # PLAF301, up to 5 portions
FOUNTAIN = "WF01ABC1234BD0001"


def runtime(tmp_path):
    rt = PetlibroRuntime(str(tmp_path), 0, True, "UTC")
    for serial in (RFID, FOUNTAIN):
        rt.policy.open_enrolment(serial)
        rt.policy.authenticate(serial, "u", "p")
    return rt


class Ha:
    def __init__(self):
        self.calls = []

    async def command(self, serial, control, value):
        self.calls.append((serial, control, value))
        return {"state": "sent", "detail": ""}


async def press(payload, control):
    got = Ha()
    await plha.PetlibroHA(object()).handle_command(f"localpaw/petlibro/{RFID}/cmd/{control}", payload, got.command)
    return got.calls


async def test_only_a_press_feeds_and_only_a_whole_portion_count_is_kept():
    assert await press(b"PRESS", "feed_press") == [(RFID, "feed_press", True)]
    for junk in (b"ON", b"press ", b"", b"1"):
        assert await press(junk, "feed_press") == []
    assert await press(b"3", "feed_portions") == [(RFID, "feed_portions", 3)]
    for junk in (b"0", b"2.5", b"-1", b"many"):
        assert await press(junk, "feed_portions") == []
    assert await press(b"PRESS", "send_plan_press") == [(RFID, "send_plan_press", True)]


async def test_the_old_actuator_topic_is_still_not_a_way_to_feed():
    assert await press(b"2", "feed_now") == []


async def test_a_feeder_announces_the_feeding_entities_and_a_fountain_does_not(tmp_path):
    rt = runtime(tmp_path)
    rt.service.devices[RFID] = DeviceState(RFID, "PLAF301", online=True, last_seen=1.0, readings={"volume": 40})
    [dev] = [d for d in rt.devices() if d["serial"] == RFID]
    doc = plha.state_document(dev)
    assert doc["feed_portions"] == 1 and doc["feed_now"] == "ready" and doc["send_plan"] == "ready"
    sent = {payload["unique_id"]: payload for _, payload in
            plha.discovery(dev, [k for k in plha.entities_for("PLAF301") if k in doc], "homeassistant")}
    assert sent[f"petlibro_{RFID}_feed_portions"]["max"] == 12
    assert sent[f"petlibro_{RFID}_feed_now"]["command_topic"] == f"localpaw/petlibro/{RFID}/cmd/feed_press"
    assert sent[f"petlibro_{RFID}_feed_now"]["payload_press"] == "PRESS"
    assert "feed_now" not in plha.state_document({"serial": FOUNTAIN, "model": "PLWF106", "readings": {"pump_on": True}})


async def test_feed_now_dispenses_the_chosen_portions_once_through_the_command_path(tmp_path):
    rt = runtime(tmp_path)
    seen = []

    async def fake(serial, control, value):
        seen.append((serial, control, value))

        class R:
            def to_dict(self):
                return {"state": "sent", "detail": ""}
        return R()
    rt.service.command = fake
    assert (await rt.command(RFID, "feed_portions", 3))["state"] == "applied" and seen == []
    assert (await rt.command(RFID, "feed_press", True))["state"] == "sent"
    assert seen == [(RFID, "feed_now", 3)]
    assert (await rt.command(RFID, "feed_portions", 13))["state"] == "rejected"   # above this model's 12
    assert (await rt.command(RFID, "feed_press", True))["state"] == "sent" and seen[-1] == (RFID, "feed_now", 3)
    assert (await rt.command(FOUNTAIN, "feed_press", True))["state"] == "rejected" and len(seen) == 2


async def test_the_plan_button_is_refused_with_a_reason_when_there_is_no_plan(tmp_path):
    rt = runtime(tmp_path)
    answer = await rt.command(RFID, "send_plan_press", True)
    assert answer["state"] == "rejected" and "no plan" in answer["detail"]


async def test_a_retained_command_is_never_obeyed():
    got = []

    class Msg:
        def __init__(self, retain):
            self.topic, self.payload, self.retain = f"localpaw/petlibro/{RFID}/cmd/feed_press", b"PRESS", retain

    async def stream():
        yield Msg(True)
        yield Msg(False)

    async def handler(topic, payload):
        got.append(topic)
    pub = HAPublisher.__new__(HAPublisher)
    pub._routes = [("localpaw/petlibro/", "x", handler)]
    assert [m async for m in pub._routed(stream())] == [] and len(got) == 1


async def test_a_polar_gets_no_feeding_entities_and_cannot_be_fed_or_given_a_plan(tmp_path):
    polar = "AF05ABC1234BD0001"
    rt = runtime(tmp_path)
    rt.policy.open_enrolment(polar)
    rt.policy.authenticate(polar, "u", "p")
    doc = plha.state_document({"serial": polar, "model": "PLAF109", "online": True, "rssi": None, "software": "",
                               "hardware": "", "readings": {"feed_step": "OPEN_DOOR"}})
    assert not {"feed_now", "send_plan", "feed_portions"} & set(doc)
    for control in ("feed_portions", "feed_press", "send_plan_press"):
        answer = await rt.command(polar, control, 1 if control == "feed_portions" else True)
        assert answer["state"] == "rejected" and "portion range" in answer["detail"], control
