"""The Luma litter box (PLLB001), status only (LPW-219). Synthetic: written from Petlibro Local's port and the captures in
its issue #20; no Luma has been seen here."""
import json
from datetime import timezone

import pytest

from localpaw.manufacturers.petlibro import history, luma, protocol
from localpaw.manufacturers.petlibro import ha as petlibro_ha
from localpaw.manufacturers.petlibro.policy import Policy
from localpaw.manufacturers.petlibro.service import Service, guarded

SERIAL = "LB77TEST0000000001"
MODEL = "PLLB001"


@pytest.fixture(autouse=True)
def picked():
    protocol.register_model(SERIAL, MODEL)
    yield
    protocol.forget_model(SERIAL)


def t(channel, direction="post"):
    return protocol.topic(MODEL, SERIAL, channel, direction)


def body(**kw):
    return json.dumps(kw).encode()


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


def test_a_serial_the_prefix_cannot_name_is_a_luma_only_once_picked():
    protocol.forget_model(SERIAL)
    assert protocol.model_for_serial(SERIAL) is None
    protocol.register_model(SERIAL, MODEL)
    assert protocol.model_for_serial(SERIAL) == MODEL


def test_only_a_pickable_model_can_be_claimed_for_a_serial():
    with pytest.raises(ValueError):
        protocol.register_model("WF01XYZ", "PLWF116")
    assert protocol.model_for_serial("WF01XYZ") == "PLWF106"  # the prefix's own answer, never a claim


def test_enrolment_needs_the_owner_to_name_the_luma_and_forgets_it_when_the_window_lapses():
    protocol.forget_model(SERIAL)
    clock = Clock()
    policy = Policy(None, clock)
    with pytest.raises(ValueError):
        policy.open_enrolment(SERIAL)
    with pytest.raises(ValueError):
        policy.open_enrolment(SERIAL, model="PLWF106")
    policy.open_enrolment(SERIAL, 30, model=MODEL)
    assert protocol.model_for_serial(SERIAL) == MODEL
    clock.t += 60
    assert not policy.enrolment()["open"]
    assert protocol.model_for_serial(SERIAL) is None


def test_only_the_state_request_the_time_answer_and_the_start_ack_may_be_sent():
    assert luma.allowed_outgoing("service", "ATTR_GET_SERVICE")
    assert luma.allowed_outgoing("ntp", "NTP")
    assert luma.allowed_outgoing("event", "DEVICE_START_EVENT")
    for cmd in ("CLEAN_SERVICE", "DEVICE_EXECUTE_SERVICE", "EMPTY_SERVICE", "ATTR_SET_SERVICE", "OTA_SERVICE", None):
        assert not luma.allowed_outgoing("service", cmd)
    assert not luma.allowed_outgoing("event", "ATTR_GET_SERVICE")


async def test_the_publisher_drops_a_command_to_a_luma_whatever_asked_for_it():
    sent = []

    async def publish(topic, payload):
        sent.append(topic)
    send = guarded(publish)
    await send(t("service", "sub"), body(cmd="CLEAN_SERVICE", msgId="1"))
    await send(t("service", "sub"), b"not json")
    assert sent == []
    await send(t("service", "sub"), body(cmd="ATTR_GET_SERVICE", msgId="2"))
    await send(protocol.topic("PLWF106", "WF01ABC", "service", "sub"), body(cmd="PUMP_SERVICE"))
    assert len(sent) == 2


async def test_a_luma_start_is_acked_and_asked_for_its_state_and_a_time_request_answered():
    svc = Service(timezone.utc)
    out = await svc.handle(t("event"), body(cmd="DEVICE_START_EVENT", msgId="s1", pid=MODEL))
    assert [json.loads(p)["cmd"] for _, p in out] == ["DEVICE_START_EVENT", "ATTR_GET_SERVICE"]
    out = await svc.handle(t("ntp"), body(cmd="NTP", msgId="n1", ts=1))
    assert json.loads(out[0][1])["cmd"] == "NTP"


async def test_secrets_in_a_luma_message_never_reach_a_reading():
    svc = Service(timezone.utc)
    await svc.handle(t("service"), body(
        cmd="ATTR_PUSH_EVENT", msgId="1", ts=1000, deviceExecState="NORMAL", rubbishInplaceState=True,
        rubbishFullState=False, accessKeyId="SECRET", secretAccessKey="SECRET", sessionToken="SECRET",
        wifiSsid="home"))
    st = svc.devices[SERIAL]
    assert st.readings["activity"] == "idle" and st.readings["waste_bin_full"] is False
    assert "SECRET" not in json.dumps(st.readings) and "home" not in json.dumps(st.readings)


def test_state_reads_what_it_says_and_leaves_out_what_it_does_not():
    assert luma.readings({}) == {}
    r = luma.readings({"deviceExecState": "EXEC", "deviceAction": "CLEAN", "rubbishInplaceState": False,
                       "rubbishFullState": True, "weightSensorError": 0, "doorMotorStuck": 1})
    assert r["activity"] == "cleaning"
    assert r["waste_bin_missing"] is True and r["waste_bin_full"] is False  # a pulled bin reads full; it is missing
    assert r["fault"] is True


def test_the_filter_counts_days_and_warns_three_days_out():
    now = 1_000_000.0
    soon = luma.readings({"filterNextReplacementTimestamp": int((now + 2 * 86400) * 1000)}, now)
    far = luma.readings({"filterNextReplacementTimestamp": int((now + 30 * 86400) * 1000)}, now)
    assert soon["filter_days"] == 2 and soon["filter_due_soon"] is True
    assert far["filter_days"] == 30 and far["filter_due_soon"] is False


def _visit(tr, start=100_000, secs=20):
    tr.feed("ATTR_PUSH_EVENT", {"weightPottyPetState": True, "ts": start})
    tr.feed("ATTR_PUSH_EVENT", {"weightPottyPetState": False, "ts": start + secs * 1000})
    return tr.feed("ATTR_PUSH_EVENT", {"petCloseState": False, "ts": start + secs * 1000 + luma.SETTLE_MS + 1})


def test_a_visit_is_reported_once_after_it_settles_with_its_weight_and_findings():
    tr = luma.Tracker({"deviceExecState": "NORMAL"})
    tr.feed("DEVICE_WEIGHT_EVENT", {"execTime": 100_000, "tareValue": 1000, "ts": 118_000,
                                    "content": [{"weight": 5000}, {"weight": 5200}, {"weight": 5100}]})
    tr.feed("AI_DETECTION_EVENTS", {"ts": 110_000, "results": [{"type": "urination"}]})
    done = _visit(tr)
    visits = [e for e in done if e["type"] == "litter_visit"]
    assert len(visits) == 1
    v = visits[0]
    assert v["duration_secs"] == 20 and v["weight_grams"] and v["findings"] == ["urination"]
    assert _visit(tr) == []  # the same visit is never reported twice


def test_a_flicker_shorter_than_five_seconds_is_not_a_visit():
    assert _visit(luma.Tracker({"deviceExecState": "NORMAL"}), secs=2) == []


def test_a_cleaning_counts_and_a_stop_from_the_app_does_not():
    tr = luma.Tracker({"deviceExecState": "EXEC", "deviceAction": "CLEAN"})
    tr.feed("DEVICE_EXECUTE_EVENT", {"execStep": "EXECUTE_END", "deviceAction": "CLEAN", "ts": 50_000})
    done = tr.feed("ATTR_PUSH_EVENT", {"x": 1, "ts": 50_000 + luma.STOP_WINDOW_MS})
    assert [e["type"] for e in done] == ["litter_clean"]

    tr = luma.Tracker({"deviceExecState": "EXEC", "deviceAction": "CLEAN"})
    tr.feed("DEVICE_EXECUTE_EVENT", {"execStep": "EXECUTE_END", "deviceAction": "CLEAN", "ts": 50_000})
    tr.feed("DEVICE_EXECUTE_EVENT", {"execStep": "EXECUTE_END", "action": "STOP_CLEAN", "ts": 50_500})
    assert tr.feed("ATTR_PUSH_EVENT", {"x": 1, "ts": 60_000}) == []


def test_visits_are_summed_per_local_day_and_survive_a_restart(tmp_path):
    path = tmp_path / "v.json"
    log = luma.VisitLog(path)
    now = 1_700_000_000.0
    log.record(SERIAL, now - 2 * 86400)
    log.record(SERIAL, now - 10)
    log.record(SERIAL, now - 5)
    assert luma.VisitLog(path).figures(SERIAL, timezone.utc, now)["visits_today"] == 2


def test_a_visit_and_a_cleaning_are_filed_as_the_devices_own_report_and_other_things_are_not():
    row = history.litter_event({"type": "litter_visit", "ts": 123, "duration_secs": 20, "weight_grams": 4200,
                                "findings": ["urination"], "luma_pet_id": 9}, 5.0)
    assert row["uid"] == "litter_visit:123" and row["content"]["weight_grams"] == 4200
    assert "luma_pet_id" not in row["content"] and row["content"]["grade"] == history.GRADE
    assert history.litter_event({"type": "litter_clean", "ts": 7}, 5.0)["event_type"] == "litter_clean"
    assert history.litter_event({"type": "other"}, 5.0) is None


def test_the_luma_publishes_status_entities_and_no_control():
    dev = {"serial": SERIAL, "model": MODEL, "online": True, "readings": {
        "activity": "idle", "cat_inside": False, "waste_bin_full": False, "visits_today": 2,
        "last_visit_at": 1_700_000_000.0, "last_clean_at": 1_700_000_100.0}}
    keys = {e["key"] for e in petlibro_ha.panel_entities(dev)}
    assert {"activity", "cat_inside", "waste_bin_full", "visits_today", "last_visit", "last_clean"} <= keys
    assert {e["component"] for e in petlibro_ha.panel_entities(dev)} <= {"sensor", "binary_sensor"}
    assert not any(e["writable"] for e in petlibro_ha.panel_entities(dev))
