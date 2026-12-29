"""The cloud's part, played locally, against a simulated Dockstream 2 (synthetic: written from the reference
notes in docs/protocols/petlibro.md; no real device has been seen here)."""
import asyncio
import json
import socket
from datetime import timezone

import pytest

from localpaw.manufacturers.petlibro import broker as petlibro_broker
from localpaw.manufacturers.petlibro import protocol
from localpaw.manufacturers.petlibro.policy import Policy
from localpaw.manufacturers.petlibro.service import Service, run

SERIAL = "WF01ABC1234BD0001"
MODEL = "PLWF106"


def t(channel, direction="post", serial=SERIAL, model=MODEL):
    return protocol.topic(model, serial, channel, direction)


def body(**kw):
    return json.dumps(kw).encode()


async def test_a_start_event_is_acknowledged_and_the_device_is_asked_for_its_state():
    seen = []

    async def on_update(st):
        seen.append(st.software)
    svc = Service(timezone.utc, on_update)
    out = await svc.handle(t("event"), body(cmd="DEVICE_START_EVENT", msgId="s1", pid=MODEL,
                                            softwareVersion="0.0.34", hardwareVersion="1.0.0"))
    topics = [topic for topic, _ in out]
    assert topics == [t("event", "sub"), t("service", "sub")]
    ack = json.loads(out[0][1])
    assert ack["cmd"] == "DEVICE_START_EVENT" and ack["msgId"] == "s1" and ack["code"] == 0
    assert json.loads(out[1][1])["cmd"] == "ATTR_GET_SERVICE"
    assert seen == ["0.0.34"] and svc.devices[SERIAL].hardware == "1.0.0" and svc.devices[SERIAL].online


async def test_a_time_request_gets_the_time_answer_on_the_ntp_channel():
    svc = Service(timezone.utc)
    out = await svc.handle(t("ntp"), body(cmd="NTP", msgId="n1", ts=1))
    assert [topic for topic, _ in out] == [t("ntp", "sub")]
    got = json.loads(out[0][1])
    assert got["cmd"] == "NTP" and got["msgId"] == "n1" and got["code"] == 0 and got["timezone"] == 0


async def test_a_heartbeat_marks_it_online_and_keeps_the_signal_strength():
    updates = []

    async def on_update(st):
        updates.append(st.rssi)
    svc = Service(timezone.utc, on_update, clock=lambda: 42.0)
    assert await svc.handle(t("heart"), body(cmd="HEARTBEAT", count=3, rssi=-48, ts=1)) == []
    assert updates == [-48] and svc.devices[SERIAL].last_seen == 42.0
    await svc.handle(t("heart"), body(cmd="HEARTBEAT", rssi="loud"))
    assert svc.devices[SERIAL].rssi == -48, "a bad value does not replace a good one"


async def test_attributes_are_merged_never_reset_by_a_partial_report():
    svc = Service(timezone.utc)
    await svc.handle(t("event"), body(cmd="ATTR_PUSH_EVENT", currentWeight=1800, waterStopSwitch=0,
                                      lightSwitch=1))
    await svc.handle(t("event"), body(cmd="ATTR_PUSH_EVENT", lightSwitch=0))
    r = svc.devices[SERIAL].readings
    assert r == {"water_grams": 1800.0, "pump_on": True, "light_on": False}


async def test_the_reply_to_a_state_request_is_read_at_the_top_level_or_under_data():
    svc = Service(timezone.utc)
    await svc.handle(t("service"), body(cmd="ATTR_GET_SERVICE", code=0, currentWeight=1700))
    await svc.handle(t("service"), body(cmd="ATTR_GET_SERVICE", code=0, data={"lightSwitch": 1}))
    assert svc.devices[SERIAL].readings == {"water_grams": 1700.0, "light_on": True}


async def test_a_water_cap_burst_updates_the_scale():
    svc = Service(timezone.utc)
    await svc.handle(t("event"), body(cmd="WATER_CAP_EVENT", content=[{"ts": 2, "weight": 2200,
                                                                    "weightPercent": 88}]))
    assert svc.devices[SERIAL].readings == {"water_grams": 2200.0, "water_percent": 88}


async def test_anything_with_a_link_id_is_never_answered_or_recorded():
    svc = Service(timezone.utc)
    assert await svc.handle(t("event"), body(cmd="DEVICE_START_EVENT", linkId="x", msgId="s")) == []
    assert SERIAL not in svc.devices


@pytest.mark.parametrize("topic,payload", [
    ("garbage", b"{}"), (t("event", "sub"), b'{"cmd":"X"}'), (t("event"), b"nope"), (t("event"), b"[1]"),
    (t("event", model="PLAF301"), b'{"cmd":"DEVICE_START_EVENT"}'), (t("event"), b"\xff\xfe"),
    (t("event"), body(cmd=["not", "a", "string"])), (t("service"), body(cmd="ATTR_GET_SERVICE", data=5)),
])
async def test_device_input_never_raises_and_gets_no_answer(topic, payload):
    assert await Service(timezone.utc).handle(topic, payload) == []


async def test_a_feeder_report_is_acknowledged_by_nothing_yet_and_decodes_no_fountain_fields():
    svc = Service(timezone.utc)
    out = await svc.handle(t("event", model="PLAF301", serial="AF06XYZ"),
                           body(cmd="ATTR_PUSH_EVENT", currentWeight=5))
    assert out == [] and svc.devices["AF06XYZ"].readings == {}


def test_request_state_is_addressed_to_a_known_device_only():
    svc = Service(timezone.utc)
    assert svc.request_state(SERIAL) is None


# ---- the whole thing through a real broker ------------------------------------------------------------

def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def _eventually(check, seconds=5.0):
    end = asyncio.get_running_loop().time() + seconds
    while asyncio.get_running_loop().time() < end:
        if check():
            return True
        await asyncio.sleep(0.05)
    return check()


@pytest.fixture
async def stack():
    policy = Policy()
    port = _free_port()
    broker = await petlibro_broker.start_broker(port, policy, bind="127.0.0.1")
    svc = Service(timezone.utc)
    task = asyncio.create_task(run(svc, "127.0.0.1", port, policy))
    await asyncio.sleep(0.3)
    yield policy, port, svc
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    await broker.shutdown()


async def test_a_simulated_dockstream_enrols_gets_the_cloud_part_and_reports_state(stack):
    aiomqtt = pytest.importorskip("aiomqtt")
    policy, port, svc = stack
    policy.open_enrolment(SERIAL)
    got = {}
    async with aiomqtt.Client("127.0.0.1", port, identifier=SERIAL, username="dev", password="pw") as dev:
        await dev.subscribe(f"dl/{MODEL}/{SERIAL}/device/+/sub")
        await dev.publish(t("event"), body(cmd="DEVICE_START_EVENT", msgId="s1", pid=MODEL,
                                           softwareVersion="0.0.34", hardwareVersion="1.0.0"))
        await dev.publish(t("ntp"), body(cmd="NTP", msgId="n1", ts=1))

        async def listen():
            async for m in dev.messages:
                got[str(m.topic)] = json.loads(m.payload)
                if len(got) == 3:
                    return
        await asyncio.wait_for(listen(), 5)
        assert got[t("event", "sub")]["cmd"] == "DEVICE_START_EVENT"
        assert got[t("service", "sub")]["cmd"] == "ATTR_GET_SERVICE"
        assert got[t("ntp", "sub")]["cmd"] == "NTP"
        await dev.publish(t("event"), body(cmd="ATTR_PUSH_EVENT", currentWeight=1900, waterStopSwitch=0))
        assert await _eventually(lambda: svc.devices[SERIAL].readings.get("water_grams") == 1900.0)
    assert svc.devices[SERIAL].software == "0.0.34"
    # it reconnects with the learned credentials, and not with others
    async with aiomqtt.Client("127.0.0.1", port, identifier=SERIAL, username="dev", password="pw"):
        pass
    with pytest.raises(aiomqtt.MqttError):
        async with aiomqtt.Client("127.0.0.1", port, identifier=SERIAL, username="dev", password="wrong"):
            pass


async def test_a_device_that_was_not_enrolled_cannot_connect(stack, caplog):
    aiomqtt = pytest.importorskip("aiomqtt")
    _, port, _ = stack
    with caplog.at_level("INFO"), pytest.raises(aiomqtt.MqttError):
        async with aiomqtt.Client("127.0.0.1", port, identifier=SERIAL, username="dev", password="s3cretpw"):
            pass
    assert "a connection from" in caplog.text and SERIAL in caplog.text, "reaching the port is logged"
    assert "not enrolled" in caplog.text
    assert "s3cretpw" not in caplog.text, "no credential in the log"


async def test_one_device_cannot_read_another_devices_commands_or_publish_as_it(stack):
    aiomqtt = pytest.importorskip("aiomqtt")
    policy, port, svc = stack
    other = "WF03XYZ9999BA0002"
    policy.open_enrolment(SERIAL)
    async with aiomqtt.Client("127.0.0.1", port, identifier=SERIAL, username="a", password="a"):
        pass
    policy.open_enrolment(other)
    async with aiomqtt.Client("127.0.0.1", port, identifier=other, username="b", password="b") as evil:
        # publishing as the first device is dropped by the broker; the service never sees it
        await evil.publish(t("event"), body(cmd="ATTR_PUSH_EVENT", currentWeight=1))
        await asyncio.sleep(0.5)
        assert SERIAL not in svc.devices


async def test_the_petlibro_broker_runs_beside_the_petkit_one_and_stops_alone():
    """Two amqtt instances in one process (ADR-0013): each answers its own clients, the Petlibro one refuses
    the PetKit bridge's id, stopping it leaves the PetKit broker serving, and cycling both leaks no task."""
    aiomqtt = pytest.importorskip("aiomqtt")
    from localpaw.mqtt.broker import start_broker as start_petkit

    async def cycle():
        pk_port, pl_port = _free_port(), _free_port()
        policy = Policy()
        pk = await start_petkit(port=pk_port)
        pl = await petlibro_broker.start_broker(pl_port, policy, bind="127.0.0.1")
        async with aiomqtt.Client("127.0.0.1", pk_port, identifier="localpaw-bridge") as c:
            await c.publish("x/y", b"1")
        async with aiomqtt.Client("127.0.0.1", pl_port, identifier="localpaw-petlibro-service",
                                  username="localpaw", password=policy.internal_password) as c:
            await c.publish("dl/x/y", b"1")
        with pytest.raises(aiomqtt.MqttError):
            async with aiomqtt.Client("127.0.0.1", pl_port, identifier="localpaw-bridge"):
                pass
        await pl.shutdown()
        async with aiomqtt.Client("127.0.0.1", pk_port, identifier="localpaw-bridge") as c:
            await c.publish("x/y", b"2")
        await pk.shutdown()

    await cycle()
    await asyncio.sleep(0.3)
    before = len(asyncio.all_tasks())
    for _ in range(5):
        await cycle()
    await asyncio.sleep(0.5)
    assert len(asyncio.all_tasks()) <= before


async def test_without_a_policy_the_broker_refuses_everyone():
    plugin = petlibro_broker.PetlibroPlugin.__new__(petlibro_broker.PetlibroPlugin)
    plugin._policy = None

    class S:
        client_id, username, password = "x", "u", "p"
    assert await plugin.authenticate(session=S()) is False
    assert await plugin.topic_filtering(session=S(), topic="dl/a/b/device/c/post", action="publish") is False


async def test_one_failing_message_does_not_end_the_service_while_the_broker_stays_up():
    aiomqtt = pytest.importorskip("aiomqtt")
    policy = Policy()
    port = _free_port()
    broker = await petlibro_broker.start_broker(port, policy, bind="127.0.0.1")
    calls = []

    async def flaky(st):
        calls.append(st.readings.copy())
        if len(calls) == 1:
            raise RuntimeError("a callback that blew up")
    svc = Service(timezone.utc, flaky)
    task = asyncio.create_task(run(svc, "127.0.0.1", port, policy))
    await asyncio.sleep(0.3)
    try:
        policy.open_enrolment(SERIAL)
        async with aiomqtt.Client("127.0.0.1", port, identifier=SERIAL, username="d", password="p") as dev:
            await dev.publish(t("event"), body(cmd="ATTR_PUSH_EVENT", currentWeight=1))
            await dev.publish(t("event"), body(cmd="ATTR_PUSH_EVENT", currentWeight=2))
            assert await _eventually(lambda: SERIAL in svc.devices and svc.devices[SERIAL].readings.get("water_grams") == 2.0)
        assert not task.done(), "the service must outlive a failing callback"
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await broker.shutdown()


async def test_each_numeric_field_a_device_sends_is_logged_once_and_strings_never(caplog):
    svc = Service(timezone.utc)
    msg = body(cmd="ATTR_PUSH_EVENT", lowWater=1, currentWeight=2748, ssid="MyHomeWifi")
    with caplog.at_level("INFO"):
        await svc.handle(t("event"), msg)
        await svc.handle(t("event"), msg)
    lines = [r.getMessage() for r in caplog.records if "sent event/ATTR_PUSH_EVENT" in r.getMessage()]
    assert len(lines) == 1 and "lowWater=1" in lines[0] and "currentWeight=2748" in lines[0]
    assert "MyHomeWifi" not in caplog.text


async def test_the_state_reply_on_the_event_channel_and_the_level_in_grams_give_no_false_low_water():
    """What a real Dockstream 2 Cordless sent on 2026-12-07 (values as logged)."""
    svc = Service(timezone.utc)
    reply = body(cmd="ATTR_GET_SERVICE", code=0, electricQuantity=100, lightSwitch=True, lowWater=750,
                 waterStopSwitch=0, filterNextReplacementTimestamp=1798664225717)
    await svc.handle(t("event"), reply)
    await svc.handle(t("event"), body(cmd="WATER_CAP_EVENT", content=[{"weight": 2746, "weightPercent": 80,
                                                                     "radarDetected": False, "ts": 1}]))
    r = svc.devices[SERIAL].readings
    assert r["low_water_below_g"] == 750 and r["pump_on"] is True and r["battery_percent"] == 100
    assert r.get("water_grams") == 2746 and r["low_water"] is False
    await svc.handle(t("event"), body(cmd="WATER_CAP_EVENT", content=[{"weight": 600, "weightPercent": 20, "ts": 2}]))
    assert svc.devices[SERIAL].readings["low_water"] is True


# ---- controls: a command is sent, answered, then shown by the device's own report ----------------------------

class _Log:
    def __init__(self):
        self.items = []

    def record(self, receipt):
        self.items.append(receipt)


async def _online_service():
    clock = [1000.0]
    svc = Service(timezone.utc, clock=lambda: clock[0])
    svc.command_log = _Log()
    await svc.handle(t("heart"), body(cmd="HEARTBEAT", rssi=-50))
    sent = []

    async def publish(topic, payload):
        sent.append((topic, json.loads(payload)))
    svc.attach_publisher(publish)
    return svc, sent, clock


async def test_a_pump_command_is_sent_inverted_then_acknowledged_then_confirmed_by_the_report():
    svc, sent, _ = await _online_service()
    receipt = await svc.command(SERIAL, "pump", True)
    assert receipt.state.value == "sent" and len(sent) == 1
    topic, msg = sent[0]
    assert topic == t("service", "sub") and msg["cmd"] == "ATTR_SET_SERVICE" and msg["waterStopSwitch"] == 0
    assert svc.command_log.items == [receipt]
    replies = await svc.handle(t("service"), body(cmd="ATTR_SET_SERVICE", msgId=msg["msgId"], code=0))
    assert receipt.state.value == "acknowledged"
    assert any("ATTR_GET_SERVICE" in json.loads(b)["cmd"] for _, b in replies), "asks for the state to confirm"
    await svc.handle(t("event"), body(cmd="ATTR_PUSH_EVENT", waterStopSwitch=0))
    assert receipt.state.value == "confirmed"


async def test_a_light_command_and_the_device_refusing_it():
    svc, sent, _ = await _online_service()
    receipt = await svc.command(SERIAL, "light", False)
    assert sent[0][1]["lightSwitch"] == 0
    await svc.handle(t("service"), body(cmd="ATTR_SET_SERVICE", msgId=sent[0][1]["msgId"], code=3001))
    assert receipt.state.value == "failed" and "3001" in receipt.detail


async def test_a_heartbeat_or_a_report_without_the_attribute_is_not_confirmation():
    svc, sent, _ = await _online_service()
    await svc.handle(t("event"), body(cmd="ATTR_PUSH_EVENT", waterStopSwitch=0))  # already on before we ask
    receipt = await svc.command(SERIAL, "pump", True)
    await svc.handle(t("heart"), body(cmd="HEARTBEAT", rssi=-51))
    await svc.handle(t("event"), body(cmd="ATTR_PUSH_EVENT", electricQuantity=90))
    assert receipt.state.value == "sent", "an old matching reading is not evidence"
    await svc.handle(t("event"), body(cmd="ATTR_PUSH_EVENT", waterStopSwitch=0))
    assert receipt.state.value == "confirmed"


async def test_no_evidence_becomes_unknown_and_nothing_is_ever_resent():
    svc, sent, clock = await _online_service()
    receipt = await svc.command(SERIAL, "pump", False)
    clock[0] += 100
    svc.expire_pending()
    assert receipt.state.value == "unknown" and len(sent) == 1
    await svc.handle(t("event"), body(cmd="ATTR_PUSH_EVENT", waterStopSwitch=1))
    assert receipt.state.value == "confirmed", "late evidence still counts"
    assert len(sent) == 1


async def test_a_command_is_refused_before_sending_when_it_cannot_be_trusted_to_arrive():
    svc = Service(timezone.utc)
    svc.command_log = _Log()
    assert (await svc.command(SERIAL, "pump", True)).state.value == "rejected", "unknown device"
    svc, sent, clock = await _online_service()
    assert (await svc.command(SERIAL, "nonsense", True)).state.value == "rejected"
    clock[0] += 400
    assert (await svc.command(SERIAL, "pump", True)).state.value == "rejected", "silent for over five minutes"
    svc.attach_publisher(None)
    clock[0] = 1000.0
    assert (await svc.command(SERIAL, "pump", True)).state.value == "rejected", "no broker link"
    assert sent == []


async def test_a_publish_that_raises_is_a_failed_receipt_not_a_crash():
    svc, sent, _ = await _online_service()

    async def boom(topic, payload):
        raise ConnectionError("gone")
    svc.attach_publisher(boom)
    receipt = await svc.command(SERIAL, "light", True)
    assert receipt.state.value == "failed"


async def test_every_receipt_transition_is_logged_with_its_reason(caplog):
    svc, sent, _ = await _online_service()
    with caplog.at_level("INFO"):
        receipt = await svc.command(SERIAL, "light", False)
        await svc.handle(t("service"), body(cmd="ATTR_SET_SERVICE", msgId=sent[0][1]["msgId"], code=0))
        await svc.handle(t("event"), body(cmd="ATTR_PUSH_EVENT", lightSwitch=0))
    lines = [r.getMessage() for r in caplog.records if "Petlibro command" in r.getMessage()]
    joined = "\n".join(lines)
    assert "requested -> sent" in joined and "sent -> acknowledged" in joined and "acknowledged -> confirmed" in joined
    assert receipt.request_id[:8] in joined and SERIAL in joined


async def test_raw_traffic_is_logged_at_debug_both_ways_with_private_values_hidden(caplog):
    svc, sent, _ = await _online_service()
    with caplog.at_level("DEBUG", logger="localpaw.manufacturers.petlibro.service"):
        await svc.handle(t("event"), body(cmd="ATTR_PUSH_EVENT", lightSwitch=1, wifiSsid="MyHomeWifi", macAddr="aa"))
        await svc.command(SERIAL, "pump", True)
    text = caplog.text
    assert "Petlibro <- " in text and "lightSwitch" in text, "inbound"
    assert "Petlibro -> " in text and "waterStopSwitch" in text, "outbound"
    assert "MyHomeWifi" not in text and '"macAddr":"***"' in text and '"wifiSsid":"***"' in text


def test_redact_walks_nested_values_and_leaves_plain_ones():
    got = protocol.redact({"a": 1, "data": {"ssid": "x", "list": [{"token": "t", "n": 2}]}, "firmwareUrl": "http://x"})
    assert got == {"a": 1, "data": {"ssid": "***", "list": [{"token": "***", "n": 2}]}, "firmwareUrl": "***"}


# ---- LPW-110: the device's clock against ours ----------------------------------------------------------------

FEEDER = "AF06ABC1234BD0001"
FEEDER_MODEL = "PLAF301"
NOW = 1_800_000_000.0  # seconds; a real-looking epoch


def beat(offset, serial=SERIAL, model=MODEL):
    return t("heart", serial=serial, model=model), body(cmd="HEARTBEAT", rssi=-50, ts=int((NOW + offset) * 1000))


async def test_a_heartbeat_gives_the_clock_offset_for_any_model_and_sends_nothing_to_a_fountain():
    svc = Service(timezone.utc, clock=lambda: NOW)
    out = await svc.handle(*beat(-400))
    assert out == [], "a fountain is never sent an unasked time answer"
    assert svc.devices[SERIAL].readings["clock_offset_s"] == -400
    assert "only observed" in svc.devices[SERIAL].clock_note


async def test_a_ts_that_is_not_a_time_is_not_an_offset():
    svc = Service(timezone.utc, clock=lambda: NOW)
    await svc.handle(t("heart"), body(cmd="HEARTBEAT", ts=1))
    await svc.handle(t("heart"), body(cmd="HEARTBEAT", ts="soon"))
    assert "clock_offset_s" not in svc.devices[SERIAL].readings


async def test_a_small_offset_is_left_alone_on_a_feeder():
    svc = Service(timezone.utc, clock=lambda: NOW)
    svc.feeds_between = lambda *a: False
    assert await svc.handle(*beat(12, FEEDER, FEEDER_MODEL)) == []
    assert svc.devices[FEEDER].clock_note == ""


async def test_a_feeder_with_no_known_schedule_is_measured_but_not_set():
    svc = Service(timezone.utc, clock=lambda: NOW)
    assert await svc.handle(*beat(-300, FEEDER, FEEDER_MODEL)) == []
    st = svc.devices[FEEDER]
    assert st.readings["clock_offset_s"] == -300 and "schedule is not known" in st.clock_note


async def test_a_feeder_is_held_when_a_meal_lies_between_its_clock_and_the_truth():
    asked = []

    def feeds(serial, a, b):
        asked.append((serial, a, b))
        return True
    svc = Service(timezone.utc, clock=lambda: NOW)
    svc.feeds_between = feeds
    assert await svc.handle(*beat(-300, FEEDER, FEEDER_MODEL)) == []
    assert "scheduled feed lies in between" in svc.devices[FEEDER].clock_note
    assert asked == [(FEEDER, NOW - 300 - 60, NOW + 60)], "asked about the stretch from its clock up to ours, with a margin"


async def test_the_stretch_a_jump_crosses_runs_between_the_device_clock_and_ours_with_a_margin():
    from localpaw.manufacturers.petlibro import clock
    assert clock.crossed_window(-300, NOW) == (NOW - 300 - 60, NOW + 60)
    assert clock.crossed_window(+300, NOW) == (NOW - 60, NOW + 300 + 60)


async def test_a_feeder_with_no_meal_between_is_set_once_then_left_for_ten_minutes():
    now = [NOW]
    svc = Service(timezone.utc, clock=lambda: now[0])
    svc.feeds_between = lambda *a: False
    out = await svc.handle(*beat(-300, FEEDER, FEEDER_MODEL))
    assert [topic for topic, _ in out] == [t("ntp", "sub", FEEDER, FEEDER_MODEL)]
    answer = json.loads(out[0][1])
    assert answer["cmd"] == "NTP" and answer["code"] == 0 and abs(answer["ts"] - NOW * 1000) < 5000
    now[0] = NOW + 120
    assert await svc.handle(*beat(-300, FEEDER, FEEDER_MODEL)) == [], "no second correction within ten minutes"
    now[0] = NOW + 700
    out = await svc.handle(*beat(-300, FEEDER, FEEDER_MODEL))
    assert len(out) == 1, "still wrong after ten minutes: try again"


def test_decide_is_ok_under_thirty_seconds_and_holds_when_it_cannot_prove_a_jump_safe():
    from localpaw.manufacturers.petlibro.clock import decide
    assert decide(29.9, None).action == "ok" and decide(-29.9, True).action == "ok"
    assert decide(31, False).action == "correct" and decide(-31, False).action == "correct"
    assert decide(31, True).action == "hold" and decide(31, None).action == "hold"
    assert decide(500, False, correctable=False).action == "hold"


async def test_a_nan_or_infinite_ts_is_not_a_time_and_never_raises():
    svc = Service(timezone.utc, clock=lambda: NOW)
    for raw in (b'{"cmd":"HEARTBEAT","ts":NaN}', b'{"cmd":"HEARTBEAT","ts":Infinity}', b'{"cmd":"HEARTBEAT","ts":-Infinity}'):
        assert await svc.handle(t("heart"), raw) == []
    assert "clock_offset_s" not in svc.devices[SERIAL].readings


async def test_the_hold_is_logged_when_its_reason_changes_not_each_time_the_seconds_do(caplog):
    import logging
    svc = Service(timezone.utc, clock=lambda: NOW)
    with caplog.at_level(logging.INFO):
        for off in (-300, -301, -303, -305):
            await svc.handle(*beat(off, FEEDER, FEEDER_MODEL))
    assert len([r for r in caplog.records if "schedule is not known" in r.getMessage()]) == 1


async def test_a_wall_clock_that_stepped_back_does_not_wedge_the_ten_minute_wait():
    now = [NOW]
    svc = Service(timezone.utc, clock=lambda: now[0])
    svc.feeds_between = lambda *a: False
    assert len(await svc.handle(*beat(-300, FEEDER, FEEDER_MODEL))) == 1
    now[0] = NOW - 3600  # this host's clock was stepped back an hour
    assert len(await svc.handle(*beat(-300, FEEDER, FEEDER_MODEL))) == 1


# ---- LPW-101: flow mode (reported, unverified on a device) ----------------------------------------------------

async def _report(svc, **attrs):
    await svc.handle(t("event"), body(cmd="ATTR_PUSH_EVENT", **attrs))


async def test_the_flow_mode_and_its_minutes_are_read_from_a_report():
    svc, _, _ = await _online_service()
    await _report(svc, useWaterType=0, lightAgingType=1)
    r = svc.devices[SERIAL].readings
    assert r["flow_mode"] == "continuous" and r["light_scheduled"] is False and "flow_on_min" not in r
    await _report(svc, useWaterType=1, useWaterDuration=15, useWaterInterval=30, lightAgingType=2)
    r = svc.devices[SERIAL].readings
    assert (r["flow_mode"], r["flow_on_min"], r["flow_off_min"], r["light_scheduled"]) == ("intermittent", 15, 30, True)
    await _report(svc, useWaterType=7)
    assert svc.devices[SERIAL].readings["flow_mode"] == "intermittent", "an unknown type is ignored, not guessed at"


async def test_continuous_flow_carries_the_minutes_too_and_is_confirmed_by_the_report():
    """A Dockstream 2 only applies a flow change when all three fields arrive together (Petlibro Local, issue #42)."""
    svc, sent, _ = await _online_service()
    await _report(svc, useWaterType=1, useWaterDuration=15, useWaterInterval=30)
    receipt = await svc.command(SERIAL, "flow_mode", "continuous")
    assert receipt.state.value == "sent"
    assert {k: sent[-1][1][k] for k in ("useWaterType", "useWaterDuration", "useWaterInterval")} == {
        "useWaterType": 0, "useWaterDuration": 15, "useWaterInterval": 30}
    msg_id = sent[-1][1]["msgId"]
    await svc.handle(t("service"), body(cmd="ATTR_SET_SERVICE", msgId=msg_id, code=0))
    assert receipt.state.value == "acknowledged"
    await _report(svc, useWaterType=0)
    assert receipt.state.value == "confirmed"


async def test_continuous_flow_for_a_fountain_that_never_reported_its_minutes_uses_the_apps_default():
    svc, sent, _ = await _online_service()
    await _report(svc, useWaterType=1)
    assert (await svc.command(SERIAL, "flow_mode", "continuous")).state.value == "sent"
    assert (sent[-1][1]["useWaterType"], sent[-1][1]["useWaterDuration"], sent[-1][1]["useWaterInterval"]) == (0, 15, 15)


async def test_intermittent_flow_carries_the_minutes_the_fountain_reported_and_is_refused_without_them():
    svc, sent, _ = await _online_service()
    await _report(svc, useWaterType=0)
    refused = await svc.command(SERIAL, "flow_mode", "intermittent")
    assert refused.state.value == "rejected" and "minutes first" in refused.detail and sent == []
    await _report(svc, useWaterDuration=10, useWaterInterval=20)
    receipt = await svc.command(SERIAL, "flow_mode", "intermittent")
    assert receipt.state.value == "sent"
    assert sent[-1][1]["useWaterType"] == 1 and sent[-1][1]["useWaterDuration"] == 10 \
        and sent[-1][1]["useWaterInterval"] == 20


async def test_minutes_are_whole_numbers_in_range_and_a_wrong_kind_of_report_does_not_confirm():
    svc, sent, _ = await _online_service()
    await _report(svc, useWaterType=1, useWaterDuration=10, useWaterInterval=20)
    for bad in (0, -5, 1441, 2.5, True, "10", None):
        assert (await svc.command(SERIAL, "flow_on_min", bad)).state.value == "rejected", bad
    assert sent == []
    receipt = await svc.command(SERIAL, "flow_on_min", 12)
    assert receipt.state.value == "sent"
    assert {k: sent[-1][1][k] for k in ("useWaterType", "useWaterDuration", "useWaterInterval")} == {
        "useWaterType": 1, "useWaterDuration": 12, "useWaterInterval": 20}, "the mode and the rest minutes travel with it"
    await _report(svc, useWaterDuration=13)
    assert receipt.state.value == "sent", "another value is not evidence"
    await _report(svc, useWaterDuration=12)
    assert receipt.state.value == "confirmed"
    off = await svc.command(SERIAL, "flow_off_min", 5)
    assert off.state.value == "sent"
    assert (sent[-1][1]["useWaterType"], sent[-1][1]["useWaterDuration"], sent[-1][1]["useWaterInterval"]) == (1, 12, 5)


async def test_a_minutes_write_needs_the_mode_and_never_invents_minutes_for_an_intermittent_fountain():
    svc, sent, _ = await _online_service()
    for control in ("flow_on_min", "flow_off_min"):
        refused = await svc.command(SERIAL, control, 12)
        assert refused.state.value == "rejected" and "flow mode" in refused.detail, control
    await _report(svc, useWaterType=1)  # running intermittent with minutes nobody reported: a count would be invented
    assert (await svc.command(SERIAL, "flow_on_min", 12)).state.value == "rejected"
    assert sent == []
    await _report(svc, useWaterType=0)  # continuous: the minutes mean nothing yet, so the app's 15 fills the other one
    assert (await svc.command(SERIAL, "flow_on_min", 12)).state.value == "sent"
    assert (sent[-1][1]["useWaterType"], sent[-1][1]["useWaterDuration"], sent[-1][1]["useWaterInterval"]) == (0, 12, 15)


async def test_a_mode_that_is_not_a_mode_is_refused():
    svc, sent, _ = await _online_service()
    assert (await svc.command(SERIAL, "flow_mode", "pulse")).state.value == "rejected"
    assert (await svc.command(SERIAL, "flow_mode", True)).state.value == "rejected" and sent == []


async def test_the_light_schedule_fields_are_logged_once_so_their_format_can_be_read(caplog):
    import logging
    svc, _, _ = await _online_service()
    with caplog.at_level(logging.INFO):
        await _report(svc, lightAgingType=2, lightingStartTime="19:30", lightingEndTime="06:00", lightingTimes=630)
        await _report(svc, lightingStartTime="19:30")
    lines = [r.getMessage() for r in caplog.records if "light schedule fields" in r.getMessage()]
    assert len(lines) == 1 and "'19:30'" in lines[0] and "lightingTimes=" in lines[0]


# ---- LPW-117: a device's family decides what it decodes, accepts and is allowed ----------------------------

async def test_a_feeder_is_recognised_but_decodes_nothing_and_accepts_no_fountain_command():
    svc = Service(timezone.utc, clock=lambda: NOW)
    svc.command_log = _Log()
    await svc.handle(*beat(0, FEEDER, FEEDER_MODEL))
    await svc.handle(t("event", serial=FEEDER, model=FEEDER_MODEL), body(cmd="ATTR_PUSH_EVENT", waterStopSwitch=0,
                                                                       currentWeight=5, lightSwitch=1))
    assert {k for k in svc.devices[FEEDER].readings} <= {"clock_offset_s", "indicator_on"}, "no fountain reading is invented for a feeder (a feeder's own light is its own reading)"

    async def publish(topic, payload):
        raise AssertionError("nothing may be sent to a feeder for a fountain control")
    svc.attach_publisher(publish)
    for control in ("pump", "light", "flow_mode"):
        receipt = await svc.command(FEEDER, control, True)
        assert receipt.state.value == "rejected" and "feeder has no" in receipt.detail, control
    assert "unknown control" in (await svc.command(FEEDER, "nonsense", True)).detail


def test_every_model_belongs_to_exactly_one_family_and_control_names_are_unique():
    from localpaw.manufacturers.petlibro import families
    for model in protocol.MODELS.values():
        assert sum(model in f.models for f in families.FAMILIES) == 1, model
    names = [name for f in families.FAMILIES for name in f.controls]
    assert len(names) == len(set(names)), "control_named() relies on it"
    assert families.family_of("PLWF116").name == "fountain" and families.family_of("PLAF109").name == "feeder"
    assert families.family_of("PLXX000") is None and families.family_of(None) is None


# ---- LPW-104 (first slice): a feeder's dispense event is acknowledged and recorded --------------------------

def feeder_event(**kw):
    return t("event", serial=FEEDER, model=FEEDER_MODEL), body(cmd="GRAIN_OUTPUT_EVENT", msgId="g1", execStep=3, **kw)


async def test_a_dispense_event_is_acknowledged_with_its_exec_step_and_recorded_as_a_meal():
    svc = Service(timezone.utc, clock=lambda: NOW)
    out = await svc.handle(*feeder_event(finished=True, actualGrainNum=4, type=1))
    assert [topic for topic, _ in out] == [t("event", "sub", FEEDER, FEEDER_MODEL)]
    ack = json.loads(out[0][1])
    assert ack["cmd"] == "GRAIN_OUTPUT_EVENT" and ack["msgId"] == "g1" and ack["code"] == 0 and ack["execStep"] == 3
    r = svc.devices[FEEDER].readings
    assert r["last_feed_result"] == "OK" and r["last_feed_portions"] == 4 and r["last_feed_source"] == "scheduled"
    assert r["last_fed_at"] == NOW, "our own clock, not the device's"
    assert "feed_completed" not in r


async def test_an_unfinished_or_empty_dispense_is_acknowledged_but_is_not_a_meal():
    svc = Service(timezone.utc, clock=lambda: NOW)
    for kw in ({"finished": False, "actualGrainNum": 2}, {"finished": True, "actualGrainNum": 0}, {"finished": True}):
        out = await svc.handle(*feeder_event(**kw))
        assert len(out) == 1, "still acknowledged, or the device repeats it"
        assert svc.devices[FEEDER].readings["last_feed_result"] == "Failed", kw
    assert "last_fed_at" not in svc.devices[FEEDER].readings


async def test_a_dispense_event_that_carries_a_link_id_is_never_answered():
    svc = Service(timezone.utc, clock=lambda: NOW)
    assert await svc.handle(*feeder_event(finished=True, actualGrainNum=1, linkId="x")) == []


async def test_a_fountain_is_not_acknowledged_for_a_feeders_event_and_junk_values_never_raise():
    svc = Service(timezone.utc, clock=lambda: NOW)
    assert await svc.handle(t("event"), body(cmd="GRAIN_OUTPUT_EVENT", msgId="g", execStep=1)) == []
    out = await svc.handle(*feeder_event(finished="yes", actualGrainNum="lots", type=[1]))
    assert len(out) == 1 and svc.devices[FEEDER].readings["last_feed_result"] == "Failed"


# ---- LPW-104 (third slice): Feed Now, sent once, never queued, never repeated ---------------------------------

async def _online_feeder(model=FEEDER_MODEL, serial=FEEDER):
    svc = Service(timezone.utc, clock=lambda: NOW)
    svc.command_log = _Log()
    await svc.handle(*beat(0, serial, model))
    sent = []

    async def publish(topic, payload):
        sent.append((topic, json.loads(payload)))
    svc.attach_publisher(publish)
    return svc, sent


async def test_feed_now_is_sent_once_with_the_portions_then_acknowledged_then_confirmed_by_the_dispense_event():
    svc, sent = await _online_feeder()
    receipt = await svc.command(FEEDER, "feed_now", 2)
    assert receipt.state.value == "sent" and len(sent) == 1
    topic, msg = sent[0]
    assert topic == t("service", "sub", FEEDER, FEEDER_MODEL)
    assert msg["cmd"] == "MANUAL_FEEDING_SERVICE" and msg["grainNum"] == 2 and "msgId" in msg
    await svc.handle(t("service", serial=FEEDER, model=FEEDER_MODEL),
                     body(cmd="MANUAL_FEEDING_SERVICE", msgId=msg["msgId"], code=0))
    assert receipt.state.value == "acknowledged", "the device took it; nothing has been dispensed yet"
    await svc.handle(*feeder_event(finished=True, actualGrainNum=2, type=2))
    assert receipt.state.value == "confirmed"
    assert svc.devices[FEEDER].readings["last_feed_source"] == "feed now"
    assert len(sent) == 1, "nothing was ever resent"


async def test_a_feed_now_that_did_not_finish_fails_and_a_scheduled_dispense_does_not_settle_it():
    svc, sent = await _online_feeder()
    receipt = await svc.command(FEEDER, "feed_now", 1)
    await svc.handle(*feeder_event(finished=True, actualGrainNum=1, type=1))      # the plan fed, not us
    assert receipt.state.value == "sent"
    await svc.handle(*feeder_event(finished=False, actualGrainNum=0, type=2))
    assert receipt.state.value == "failed" and "did not complete" in receipt.detail


async def test_a_second_feed_now_while_the_first_is_unanswered_is_refused_and_nothing_is_sent():
    svc, sent = await _online_feeder()
    await svc.command(FEEDER, "feed_now", 1)
    second = await svc.command(FEEDER, "feed_now", 1)
    assert second.state.value == "rejected" and "not been answered" in second.detail and len(sent) == 1
    await svc.handle(*feeder_event(finished=True, actualGrainNum=1, type=2))
    assert (await svc.command(FEEDER, "feed_now", 1)).state.value == "sent", "free again once it settled"


async def test_feed_now_refuses_anything_outside_the_models_range_before_sending(monkeypatch):
    svc, sent = await _online_feeder()
    for bad in (0, 13, -1, True, 2.0, "2", None, 10**9):
        receipt = await svc.command(FEEDER, "feed_now", bad)
        assert receipt.state.value == "rejected", bad
    assert sent == []
    granary, sent2 = await _online_feeder("PLAF103", "AF01ABC1234BD0002")
    over = await granary.command("AF01ABC1234BD0002", "feed_now", 13)
    assert over.state.value == "rejected" and "1 to 12" in over.detail
    assert (await granary.command("AF01ABC1234BD0002", "feed_now", 12)).state.value == "sent"
    air, sent4 = await _online_feeder("PLAF108", "AF04ABC1234BD0004")        # no figure of its own: 5
    assert (await air.command("AF04ABC1234BD0004", "feed_now", 6)).state.value == "rejected"
    assert (await air.command("AF04ABC1234BD0004", "feed_now", 5)).state.value == "sent"
    unknown, sent3 = await _online_feeder("PLAF109", "AF05ABC1234BD0003")   # the Polar: plates, no portion range
    receipt = await unknown.command("AF05ABC1234BD0003", "feed_now", 1)
    assert receipt.state.value == "rejected" and "range is not known" in receipt.detail and sent3 == []


async def test_feed_now_is_refused_for_a_silent_feeder_and_a_fountain_and_is_never_queued():
    svc, sent = await _online_feeder()
    svc._clock = lambda: NOW + 1000                        # nothing heard for 1000 s
    receipt = await svc.command(FEEDER, "feed_now", 1)
    assert receipt.state.value == "rejected" and "five minutes" in receipt.detail and sent == []
    svc2, sent2, _ = await _online_service()
    assert (await svc2.command(SERIAL, "feed_now", 1)).state.value == "rejected" and sent2 == []


async def test_a_feed_now_the_device_refuses_is_failed_and_frees_the_next_ask():
    svc, sent = await _online_feeder()
    receipt = await svc.command(FEEDER, "feed_now", 1)
    await svc.handle(t("service", serial=FEEDER, model=FEEDER_MODEL),
                     body(cmd="MANUAL_FEEDING_SERVICE", msgId=sent[0][1]["msgId"], code=3001))
    assert receipt.state.value == "failed"
    assert (await svc.command(FEEDER, "feed_now", 1)).state.value == "sent"


# ---- LPW-110: the plan a feeder holds, and a clock correction that relies on it -------------------------------

PLAN_ITEMS = [{"planId": 5_000_000, "executionTime": "12:00", "repeatDay": [1, 2, 3, 4, 5, 6, 7], "grainNum": 1}]


async def test_a_feeder_is_answered_its_plan_request_only_from_a_stored_plan():
    svc = Service(timezone.utc, clock=lambda: NOW)
    topic, body = t("event", "post", FEEDER, FEEDER_MODEL), json.dumps({"cmd": "GET_FEEDING_PLAN_EVENT", "msgId": "m1"})
    assert await svc.handle(topic, body) == [], "no stored plan: the feeder keeps the plan it holds"
    svc.plan_wire = lambda serial: PLAN_ITEMS
    (topic_out, payload), = await svc.handle(topic, body)
    answer = json.loads(payload)
    assert topic_out.endswith("/event/sub") or "/event/" in topic_out
    assert answer["cmd"] == "GET_FEEDING_PLAN_EVENT" and answer["code"] == 0 and answer["plans"] == PLAN_ITEMS
    assert answer["msgId"] == "m1"


async def test_a_plan_is_sent_and_counts_as_held_only_when_the_feeder_answers_code_0():
    sent, acked = [], []
    svc = Service(timezone.utc, clock=lambda: NOW)
    await svc.handle(*beat(0, FEEDER, FEEDER_MODEL))
    svc.on_plan_acked = acked.append

    async def publish(topic, body):
        sent.append((topic, json.loads(body)))
    svc.attach_publisher(publish)
    receipt = await svc.send_plan(FEEDER, PLAN_ITEMS)
    assert receipt.state.value == "sent" and sent[0][1]["cmd"] == "FEEDING_PLAN_SERVICE"
    assert sent[0][1]["plans"] == PLAN_ITEMS and acked == []
    msg_id = sent[0][1]["msgId"]
    await svc.handle(t("event", "post", FEEDER, FEEDER_MODEL), json.dumps({"cmd": "FEEDING_PLAN_SERVICE", "msgId": msg_id, "code": 0}))
    assert acked == [FEEDER] and receipt.state.value == "acknowledged"


async def test_an_empty_plan_or_a_silent_or_unknown_feeder_is_refused():
    svc = Service(timezone.utc, clock=lambda: NOW)
    assert (await svc.send_plan(FEEDER, PLAN_ITEMS)).state.value == "rejected"  # not connected
    await svc.handle(*beat(0, FEEDER, FEEDER_MODEL))

    async def publish(topic, body):
        pass
    svc.attach_publisher(publish)
    assert (await svc.send_plan(FEEDER, [])).state.value == "rejected"


async def test_a_slow_clock_is_set_when_the_meal_in_the_jump_was_already_fed():
    now = [NOW]
    svc = Service(timezone.utc, clock=lambda: now[0])
    meal_at = NOW - 120
    svc.planned_feeds = lambda serial, a, b: [(meal_at, 5_000_000)]
    await svc.handle(*beat(0, FEEDER, FEEDER_MODEL))
    svc.devices[FEEDER].fed.append((meal_at + 30, 5_000_000))  # the feeder dispensed that meal
    assert len(await svc.handle(*beat(-300, FEEDER, FEEDER_MODEL))) == 1, "holding would feed it a second time"


async def test_a_slow_clock_is_held_for_an_unfed_meal_then_set_after_an_hour():
    now = [NOW]
    svc = Service(timezone.utc, clock=lambda: now[0])
    svc.planned_feeds = lambda serial, a, b: [(NOW - 120, 5_000_000)]
    assert await svc.handle(*beat(-300, FEEDER, FEEDER_MODEL)) == []
    assert "scheduled feed lies in between" in svc.devices[FEEDER].clock_note
    now[0] = NOW + 3000
    assert await svc.handle(*beat(-300, FEEDER, FEEDER_MODEL)) == []
    now[0] = NOW + 3700
    assert len(await svc.handle(*beat(-300, FEEDER, FEEDER_MODEL))) == 1
    assert "skipped" in svc.devices[FEEDER].clock_note or "held for an hour" in svc.devices[FEEDER].clock_note


async def test_a_fast_clock_is_never_forced_back_over_a_meal():
    now = [NOW]
    svc = Service(timezone.utc, clock=lambda: now[0])
    svc.planned_feeds = lambda serial, a, b: [(NOW + 100, 5_000_000)]
    for later in (0, 4000, 9000):
        now[0] = NOW + later
        assert await svc.handle(*beat(300 + later, FEEDER, FEEDER_MODEL)) == []  # still 300 s ahead of us


async def test_three_corrections_that_do_not_take_leave_the_feeder_alone_for_an_hour():
    now = [NOW]
    svc = Service(timezone.utc, clock=lambda: now[0])
    svc.planned_feeds = lambda serial, a, b: []
    sent = 0
    for step in range(5):
        now[0] = NOW + step * 700
        sent += len(await svc.handle(*beat(-300, FEEDER, FEEDER_MODEL)))
    assert sent == 3
    now[0] = NOW + 5 * 700 + 4000
    assert len(await svc.handle(*beat(-300, FEEDER, FEEDER_MODEL))) == 1, "an hour later it is tried again"


async def test_a_plan_the_feeder_has_not_acknowledged_keeps_the_correction_held():
    svc = Service(timezone.utc, clock=lambda: NOW)
    svc.planned_feeds = lambda serial, a, b: None
    assert await svc.handle(*beat(-300, FEEDER, FEEDER_MODEL)) == []
    assert "schedule is not known" in svc.devices[FEEDER].clock_note


async def test_smart_flow_is_sent_to_the_cordless_with_the_bundle_and_refused_to_every_other_fountain():
    svc, sent, _ = await _online_service()  # the default test fountain is not a cordless
    await _report(svc, useWaterType=0)
    refused = await svc.command(SERIAL, "flow_mode", "smart")
    assert refused.state.value == "rejected" and "Cordless" in refused.detail and sent == []
    svc2, sent2, _ = await _online_service()
    await _report(svc2, useWaterType=0)
    svc2.devices[SERIAL].model = "PLWF116"
    assert (await svc2.command(SERIAL, "flow_mode", "smart")).state.value == "sent"
    assert (sent2[-1][1]["useWaterType"], sent2[-1][1]["useWaterDuration"], sent2[-1][1]["useWaterInterval"]) == (2, 15, 15)
    await _report(svc2, useWaterType=2)
    assert svc2.devices[SERIAL].readings["flow_mode"] == "smart"


# ---- LPW-224: the clock threshold is the owner's to set, per feeder ----------------------------------------------

async def test_a_feeder_28_seconds_slow_is_left_alone_by_default_and_set_once_the_owner_lowers_the_threshold():
    svc = Service(timezone.utc, clock=lambda: NOW)
    svc.feeds_between = lambda *a: False
    mine = {}
    svc.settings_of = lambda serial: mine
    assert await svc.handle(*beat(-28, FEEDER, FEEDER_MODEL)) == [], "under the default 30 s"
    mine["clock_threshold_secs"] = 10
    out = await svc.handle(*beat(-28, FEEDER, FEEDER_MODEL))
    assert [json.loads(p)["cmd"] for _, p in out] == ["NTP"], "over the owner's 10 s, so it is set"


async def test_a_higher_threshold_leaves_a_feeder_that_is_a_minute_off_alone():
    svc = Service(timezone.utc, clock=lambda: NOW)
    svc.feeds_between = lambda *a: False
    svc.settings_of = lambda serial: {"clock_threshold_secs": 120}
    assert await svc.handle(*beat(-90, FEEDER, FEEDER_MODEL)) == []
    assert svc.devices[FEEDER].readings["clock_offset_s"] == -90, "the offset is still shown"


def test_the_threshold_decision_takes_the_owners_figure_and_keeps_the_default():
    from localpaw.manufacturers.petlibro.clock import decide
    assert decide(40, False).action == "correct" and decide(40, False, threshold=60).action == "ok"
    assert decide(-4, False, threshold=5).action == "ok" and decide(-5, False, threshold=5).action == "correct"


# ---- Calibrate scale (LPW-227, early beta; the codes are inferred from one captured before-and-after pair) ----

async def test_zeroing_the_scale_sends_the_documented_message_and_a_press_is_not_repeated_while_open():
    svc, sent, _ = await _online_service()
    receipt = await svc.command(SERIAL, "calibrate_scale", True)
    assert receipt.state.value == "sent" and len(sent) == 1
    topic, msg = sent[0]
    assert topic == t("service", "sub") and msg["cmd"] == "WEIGHT_CLR_SERVICE" and msg["threshold"] == 550
    again = await svc.command(SERIAL, "calibrate_scale", True)
    assert again.state.value == "rejected", "one zeroing in flight at a time"


async def test_a_zeroing_is_confirmed_only_by_its_final_step_not_failed_by_the_working_one():
    svc, sent, _ = await _online_service()
    receipt = await svc.command(SERIAL, "calibrate_scale", True)
    mid = sent[0][1]["msgId"]
    await svc.handle(t("service"), body(cmd="WEIGHT_CLR_SERVICE", msgId=mid, code=0))
    assert receipt.state.value == "acknowledged"
    await svc.handle(t("service"), body(cmd="WEIGHT_CLR_SERVICE", msgId=mid, code=3001))
    assert receipt.state.value == "acknowledged" and svc.devices[SERIAL].readings["scale_calibration"] == "zeroing"
    await svc.handle(t("service"), body(cmd="WEIGHT_CLR_SERVICE", msgId=mid, code=3003, msg="zero_standar_bcd:12"))
    assert receipt.state.value == "confirmed" and svc.devices[SERIAL].readings["scale_calibration"] == "zeroed"
    assert "12" not in json.dumps(svc.devices[SERIAL].readings), "the baseline text is not kept"


async def test_a_zeroing_with_the_container_still_on_is_refused_and_says_so():
    svc, sent, _ = await _online_service()
    receipt = await svc.command(SERIAL, "calibrate_scale", True)
    await svc.handle(t("service"), body(cmd="WEIGHT_CLR_SERVICE", msgId=sent[0][1]["msgId"], code=3007))
    assert receipt.state.value == "failed" and "container" in receipt.detail
    assert svc.devices[SERIAL].readings["scale_calibration"] == "container on scale"
    assert (await svc.command(SERIAL, "calibrate_scale", True)).state.value == "sent", "free to try again"


async def test_a_feeder_has_no_scale_to_zero():
    svc, sent = await _online_feeder()
    assert (await svc.command(FEEDER, "calibrate_scale", True)).state.value == "rejected" and not sent
